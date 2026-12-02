# -*- coding: utf-8 -*-
"""MCU 反馈（组件挡位/控制量）：机器人 7809 调试流解码。

* 通道：ZeroMQ SUB，`tcp://<ip>:7809`（AutopackDebugger 同款调试流）；
  机器人不是一直推流 —— 连接后必须向 `tcp://<ip>:7813` 发控制帧（心跳，
  `[u16 0xF1][u16 0][u32 0]`）唤醒，并每 3 秒续一帧保活（2026-11-10 实测）；
* 帧格式：`[u16 类型][u16 子类型][8B 头部][u64 时间戳][负载]`，
  文本日志负载从第 20 字节开始（2026-11-11 原始帧确认）；数据帧按下面
  的字节偏移解析；
* 已确认的字段（与 AutopackDebugger「MCU 反馈」面板逐值对照过）：

    类型 1111 / 长度 82 —— 控制量（挡位）
        off 55  风机控制量   (u8, 0~255)
        off 64  边刷控制量   (u8, 实测 160~196)
        off 65  中扫控制量   (u8, 实测 2)

    类型 1009 / 长度 134 —— 反馈值
        off 36/38/40/42/44/46/48  超声波通道0~6 (u16)
        off 57  地检触发     (u8 位图，ch0+ch3=9；厂商「跌落传感器」)
        off 65  碰撞传感器   (u8, 实测 0)
        off 66  墙距离       (u8, 实测 255；在碰撞传感器后一位)
        off 82  充电状态     (u8, 在桩 1 / 离桩 0；与厂商面板一致)
        off 91  风机值
        off 92  中刷值
        off 93  侧刷值
        off 131 左后红外/Data (u8, CDB 位图；与 APOS BackLeft 逐帧比对)
        off 132 右后红外/Data (u8, CDB 位图；与 APOS BackRight 逐帧比对)

    类型 1008 / 长度 94 —— 底盘位姿/其他传感器
        off 40  偏航角度     (u32, 实测 553571)
        off 44  左主动轮里程计 (u32, 单位 mm, 实测 1147149)
        off 48  右主动轮里程计 (u32, 单位 mm, 实测 1265990)
        off 78  光流x轴偏移量 (i16, 实测 -8649)

这些值不在 APOS 属性接口里，只能从这条调试流拿。LED/传感器开关/蜂鸣等
32 位位图字段暂未解码，先不采集。
"""
import collections
import queue
import re
import struct
import threading
import time

from core.logger import get_logger

log = get_logger()

#: 属性路径 → 显示名（与厂商面板一致）
FIELDS = {
    "/Mcu/FanControl": "风机控制量",
    "/Mcu/SideBrushControl": "边刷控制量",
    "/Mcu/MidBrushControl": "中扫控制量",
    "/Mcu/FanValue": "风机值",
    "/Mcu/SideBrushValue": "侧刷值",
    "/Mcu/MidBrushValue": "中刷值",
    "/Mcu/ChargeStatus": "充电状态",
    "/Mcu/CliffTrigger": "地检触发",
    "/Mcu/WallDistance": "墙距离",
    "/Mcu/OpticalFlowX": "光流x轴偏移量",
    "/Mcu/YawAngle": "偏航角度",
    "/Mcu/PitchAngle": "俯仰角",
    "/Mcu/RollAngle": "横滚角",
    "/Mcu/LeftOdometer": "左主动轮里程计",
    "/Mcu/RightOdometer": "右主动轮里程计",
    "/Mcu/Ultrasonic0": "超声波通道0",
    "/Mcu/Ultrasonic1": "超声波通道1",
    "/Mcu/Ultrasonic2": "超声波通道2",
    "/Mcu/Ultrasonic3": "超声波通道3",
    "/Mcu/Ultrasonic4": "超声波通道4",
    "/Mcu/Ultrasonic5": "超声波通道5",
    "/Mcu/Ultrasonic6": "超声波通道6",
    # 后回充对桩红外: 1009 帧最后 8 字节里 off 131/132 分别对应
    # APOS 的 BackLeft/BackRight(2026-12-02 下桩回充逐帧比对确认)。
    # APOS 推送偶尔只推一路, 这里作为兜底; 值本身是 8 位 CDB 信号位图。
    "/IrRecvBackLeft/Data": "左后红外",
    "/IrRecvBackRight/Data": "右后红外",
}

#: 调试流端口（AutopackDebugger 同款）
PORT = 7809

#: 控制端口：7809 的发布器不是常开的，要先往这里发控制帧（厂商工具连上后
#: 持续发心跳）机器人才开始推流。实测只订阅 7809 一台都收不到。
CTRL_PORT = 7813

#: 心跳间隔（秒）：厂商工具持续发，停太久机器人会再次停推
HEARTBEAT_SECONDS = 3.0

#: 超过这么久没帧就判定调试流掉了并重连；5 秒可减少日志缺口
RECONNECT_IDLE_SECONDS = 5.0

#: 设备日志行的开头："11-11 7:14:37.944/SW D/..."，用来识别一帧开头是不是残行
_LOG_LINE_START = re.compile(r"^\d{1,2}-\d{1,2}\s+\d{1,2}:\d{1,2}:\d{1,2}")

#: 厂商控制码 Cmd_ClearStatus（清除当前状态/故障提示）
CMD_CLEAR_STATUS = 0x0BC9

#: 7809 上只订阅我们解析的 (type, subtype) 前缀。ZMQ PUB/SUB 在发布端
#: 按前缀过滤，不订阅地图/点云/大调试帧；实测 5 秒流量 100KB -> 6KB (-94%)，
#: 与 AP 上位机同时连接时能明显减少抢带宽（用户 2026-12-02）。
SUB_PREFIXES = (
    b"\xf1\x03\xd1\x07",   # type 1009 / subtype 2001 反馈值
    b"\xf0\x03\xd1\x07",   # type 1008 / subtype 2001 位姿/传感器
    b"\x57\x04\xd1\x07",   # type 1111 / subtype 2001 控制量
    b"\xe9\x03\x00\x00",   # type 1001 / subtype 0   文本日志
)


def control_frame(func=0xF1, start=0, payload=b""):
    """7813 控制帧：`[u16 功能码][u16 起始地址][u32 长度][负载]`。

    与厂商 SDK 的 SdkHeader 内存布局一致（short/ushort/uint，共 8 字节）。
    空负载就是心跳；发一帧心跳即可唤醒 7809 推流（实测）。
    """
    return struct.pack("<HHI", int(func), int(start), len(payload)) + payload


class McuStream:
    """订阅 7809 调试流并解析 MCU 反馈。线程安全。"""

    def __init__(self):
        self._lock = threading.Lock()
        self._values = {}          # path -> (value, ts)
        self._last_event = 0.0
        self._stop = threading.Event()
        self._sub = None
        self._ctrl = None          # PUSH -> 7813：唤醒/保活调试流
        self._hb_at = 0.0
        #: 设备日志行(类型 1001 文本帧): [(ts, line)]，故障模拟验证语音/灯显用
        #: 机器人网络/状态切换时会瞬间刷大量日志, 队列太小会把事件行挤掉
        #: (表现为"设备播报了但工具未捕获", 用户 2026-11-17)。
        self._log_lines = collections.deque(maxlen=100000)
        self._last_rx = 0.0
        # 文本帧是按字节流切块的, 一帧往往从一行中间开始; 这里拼回完整行,
        # 否则界面上会出现 ":5:11.103/SW D/..." 这种缺了开头时间的日志
        self._log_pending = ""
        self._log_synced = False
        self._thread = None
        self._ip = ""
        #: 跨线程控制码队列: ZMQ 套接字只能由创建它的线程使用, 外部只能投递
        self._ctrl_q = queue.Queue()
        #: 接收线程套接字是否打开(供 start() 同步返回真实结果)
        self._ready = threading.Event()
        self._open_ok = False

    # ── 生命周期 ──
    @property
    def running(self):
        return self._thread is not None and self._thread.is_alive()

    def start(self, ip):
        self.stop()
        try:
            from importlib.util import find_spec
            if find_spec("zmq") is None:
                raise ImportError("未安装 pyzmq")
        except Exception as e:      # 没装 pyzmq 时静默降级
            log.info(f"[MCU] 不可用(缺少 pyzmq): {e}")
            return False
        self._ip = str(ip)
        # ★ 套接字在接收线程里创建/关闭(ZMQ 不允许跨线程使用, 用户 2026-12-01)
        self._stop.clear()
        self._ready.clear()
        self._open_ok = False
        self._thread = threading.Thread(target=self._loop, daemon=True,
                                        name="mcu-stream")
        self._thread.start()
        if not self._ready.wait(3.0) or not self._open_ok:
            self.stop()
            return False
        log.info(f"[MCU] 已订阅调试流: {self._ip}:{PORT}"
                 f"（已发送唤醒帧 {self._ip}:{CTRL_PORT}）")
        return True

    def _open_sockets(self):
        try:
            import zmq
            ctx = zmq.Context.instance()
            sub = ctx.socket(zmq.SUB)
            # 只要解析用的四类帧; 不订阅地图/点云等大帧, 减少与 AP 抢带宽
            for prefix in SUB_PREFIXES:
                sub.setsockopt(zmq.SUBSCRIBE, prefix)
            sub.setsockopt(zmq.RCVTIMEO, 500)
            # 日志突发时不能丢帧: SUB 默认 HWM 较小, 消费稍慢就会被丢弃,
            # 故障模拟会"实际播报了却解析不到"(用户 2026-11-17)。
            try:
                sub.setsockopt(zmq.RCVHWM, 200000)
            except Exception:
                pass
            sub.connect(f"tcp://{self._ip}:{PORT}")
            # ★ 关键：只订阅 7809 收不到任何帧 —— 机器人要收到 7813 的控制帧
            #   才开始推流（厂商工具连上后一直在发心跳）。先发一帧，之后在
            #   接收循环里每 HEARTBEAT_SECONDS 秒补一帧保活。
            ctrl = ctx.socket(zmq.PUSH)
            ctrl.setsockopt(zmq.LINGER, 0)
            ctrl.connect(f"tcp://{self._ip}:{CTRL_PORT}")
        except Exception as e:
            log.info(f"[MCU] 连接调试流失败: {e}")
            return False
        self._sub = sub
        self._ctrl = ctrl
        self._last_rx = time.time()
        self._send_heartbeat()
        return True

    def _close_sockets(self):
        sub, self._sub = self._sub, None
        if sub is not None:
            try:
                sub.close(0)
            except Exception:
                pass
        ctrl, self._ctrl = self._ctrl, None
        if ctrl is not None:
            try:
                ctrl.close(0)
            except Exception:
                pass

    def send_control_code(self, code):
        """发一条厂商控制码(7813): 如 CMD_CLEAR_STATUS 清除状态。

        ★ 只投递到队列, 由接收线程实际发送 —— ZMQ 套接字不能跨线程使用。
        流没在跑时返回 False(不会真的发出), 避免界面误报"已发送成功"。
        """
        if not self.running:
            return False
        self._ctrl_q.put(struct.pack("<ii", 2, int(code)))
        return True

    def _send_frame(self, payload=b""):
        ctrl = self._ctrl
        if ctrl is None:
            return False
        try:
            ctrl.send(control_frame(payload=payload))
            return True
        except Exception as e:
            log.debug(f"[MCU] 控制帧发送失败: {e}")
            return False

    def _send_heartbeat(self):
        if self._send_frame():
            self._hb_at = time.time()

    def stop(self):
        """停流: 只置停止标志, 套接字由接收线程自己关闭。

        ★ 以前在调用线程 close 套接字, 而接收线程可能正在 recv/send ——
          libzmq 套接字不允许跨线程操作, 会直接原生崩溃(2026-12-01 审查)。
        """
        self._stop.set()
        t = self._thread
        self._thread = None
        if t and t.is_alive():
            t.join(2.0)             # recv 有 500ms 超时, 正常很快退出
        with self._lock:
            self._values.clear()
            self._last_event = 0.0
            self._log_lines.clear()
            self._log_pending = ""
            self._log_synced = False

    # ── 数据 ──
    def values(self):
        with self._lock:
            return {p: v for p, (v, _ts) in self._values.items()}

    def values_with_ts(self):
        """path -> (value, ts)。调试流停了以后值不会变，上层要靠 ts 判断过期。"""
        with self._lock:
            return dict(self._values)

    def last_event(self):
        with self._lock:
            return self._last_event

    def log_since(self, ts):
        """返回 ts 之后的设备日志行 [(时间, 文本)]（故障模拟验证用）。"""
        with self._lock:
            return [(t, line) for t, line in self._log_lines if t >= ts]

    def _mark_log_gap(self):
        """调试流重连时留一条缺口标记, 避免日志看起来连续但实际丢了一段。"""
        now = time.time()
        with self._lock:
            if not self._log_lines:
                return
            if self._log_lines[-1][1].startswith("[调试流] 连接中断"):
                return
            self._log_lines.append(
                (now, "[调试流] 连接中断，日志可能有缺口"))
            self._log_pending = ""
            self._log_synced = False

    # ── 内部 ──
    def _loop(self):
        self._open_ok = self._open_sockets()
        self._ready.set()
        if not self._open_ok:
            return
        try:
            self._loop_body()
        finally:
            self._close_sockets()       # 只在本线程关套接字

    def _loop_body(self):
        while not self._stop.is_set():
            try:
                while True:
                    self._send_frame(self._ctrl_q.get_nowait())
            except queue.Empty:
                pass
            if time.time() - self._hb_at >= HEARTBEAT_SECONDS:
                self._send_heartbeat()          # 保活：否则机器人会停推
            sub = self._sub
            if sub is None:
                # ★ 重连失败后 _sub 为空: 继续在本线程里尝试重建, 不要退出,
                #   否则接收线程悄悄结束, 之后 log_since() 永远收不到新日志
                #   (重定位测试中途失效)。只有 _stop 置位才让外层循环退出。
                self._mark_log_gap()
                if self._open_sockets():
                    log.info("[MCU] 调试流已重连")
                else:
                    time.sleep(1)
                continue
            try:
                frame = sub.recv()
            except Exception:
                # 超过 5 秒没有新帧：调试流可能被机器人/代理断开，
                # 或者被其它订阅者挤掉 —— 重建 SUB 并重新发心跳。
                if (self._last_rx
                        and time.time() - self._last_rx
                        > RECONNECT_IDLE_SECONDS):
                    self._mark_log_gap()
                    self._close_sockets()
                    if self._open_sockets():
                        log.info("[MCU] 调试流无数据, 已重连")
                    else:
                        time.sleep(1)
                continue
            self._last_rx = time.time()
            try:
                self._decode(frame)
            except Exception:
                pass

    def _decode(self, frame):
        """解析一帧；只处理已确认的两种帧，其余忽略。"""
        if not frame or len(frame) < 4:
            return
        typ, subtype = struct.unpack_from("<HH", frame, 0)
        # 类型 1001 / 子类型 0 是机器人的文本日志(语音/灯显/故障处理都在里面)。
        # ★ 文本从第 20 字节开始（实测原始帧：4B 类型/子类型 + 8B 头部字段 +
        #   8B u64 时间戳）；以前按 28 取会把每行开头 "11-11 16" 这 8 个字符切掉。
        if typ == 1001 and subtype == 0 and len(frame) > 20:
            try:
                text = frame[20:].decode("utf-8", "replace")
            except Exception:
                text = ""
            now = time.time()
            with self._lock:
                data = self._log_pending + text
                parts = data.split("\n")
                # 最后一段没有换行, 可能还有后续字节, 留到下一帧
                self._log_pending = parts.pop()
                if len(self._log_pending) > 4096:
                    self._log_pending = self._log_pending[-4096:]
                if not self._log_synced and parts:
                    # 第一帧通常从某一行中间开始; 只有缺了行首时间戳的残行才丢
                    if not _LOG_LINE_START.match(parts[0]):
                        parts.pop(0)
                    self._log_synced = True
                for line in parts:
                    line = line.strip()
                    if line:
                        self._log_lines.append((now, line))
            return
        if subtype != 2001:          # 只有 0x07D1 子类型的帧是这两类数据帧
            return
        values = None
        if typ == 1111 and len(frame) == 82:
            values = {
                "/Mcu/FanControl": frame[55],
                "/Mcu/SideBrushControl": frame[64],
                "/Mcu/MidBrushControl": frame[65],
            }
        elif typ == 1009 and len(frame) == 134:
            u16 = lambda off: struct.unpack_from("<H", frame, off)[0]
            values = {
                "/Mcu/Ultrasonic0": u16(36),
                "/Mcu/Ultrasonic1": u16(38),
                "/Mcu/Ultrasonic2": u16(40),
                "/Mcu/Ultrasonic3": u16(42),
                "/Mcu/Ultrasonic4": u16(44),
                "/Mcu/Ultrasonic5": u16(46),
                "/Mcu/Ultrasonic6": u16(48),
                "/Mcu/CliffTrigger": frame[57],
                "/Mcu/WallDistance": frame[66],
                "/Mcu/ChargeStatus": frame[82],
                "/Mcu/FanValue": frame[91],
                "/Mcu/SideBrushValue": frame[93],
                "/Mcu/MidBrushValue": frame[92],
                # 对桩红外位图: 与 APOS BackLeft/BackRight 逐帧比对确认
                "/IrRecvBackLeft/Data": frame[131],
                "/IrRecvBackRight/Data": frame[132],
            }
        elif typ == 1008 and len(frame) == 94:
            u32 = lambda off: struct.unpack_from("<I", frame, off)[0]
            f32 = lambda off: struct.unpack_from("<f", frame, off)[0]
            # 俯仰/横滚在状态结构之后的两个 float, 单位毫弧度;
            # AutopackDebugger 同样按 ×0.001×180/π 转成角度(用户 2026-11-18)
            rad2deg = 0.001 * 57.2957795130823
            values = {
                "/Mcu/YawAngle": u32(40),
                "/Mcu/LeftOdometer": u32(44),
                "/Mcu/RightOdometer": u32(48),
                "/Mcu/OpticalFlowX": struct.unpack_from("<h", frame, 78)[0],
                "/Mcu/PitchAngle": round(f32(86) * rad2deg, 2),
                "/Mcu/RollAngle": round(f32(90) * rad2deg, 2),
            }
        if not values:
            return
        now = time.time()
        with self._lock:
            for path, value in values.items():
                self._values[path] = (value, now)
            self._last_event = now
