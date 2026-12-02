# -*- coding: utf-8 -*-
"""回充测试: 地图生命周期 + 30 点位执行器。

用户流程(2026-12-01/02 真机确认):
  · 点位 = 5 个方向角 × 2 个距离 × 3 个机器人朝向(左/前/右), 共 30 个;
  · 每个点位: 恢复测试图 → 下桩/转空闲 → move_target 导航到点
    (必要时先到点前 0.6m 的预置点, 让车头朝向满足该用例) → start_find_charger
    → 等待进入充电/集尘/烘干/洗拖布等成功状态, 超时 180s 记「回充超时」;
  · 全程记录红外 8 路、前撞 4 路触发方向/次数、用时;
  · 无论上一点成功/失败, 下一点导航前都恢复测试开始时那张地图;
  · 测试结束生成 result.json + Excel 报告。

这里只依赖 APOS 推送 + 7809 调试流; 导航用已验证的 move_target 事件。
"""
import json
import math
import os
import time
from datetime import datetime

from core.apos.map_data import active_map_id, invalidate_shared_map, maps_info_path
from core.apos.service import ParamService
from core.apos.status import is_success, status_label
from core.apos.test_runtime import close_test_io, open_test_io
from core.driver import BASE_DIR, REPORT_SUBDIRS, unique_path
from core.relocation import (_load_map, _save_current_map, _stop_clean_idle,
                             _sweeper_pid, _wait_idle)

ANGLES = (0, 45, 90, 135, 180)
DISTS = (1.0, 2.0)
#: (名称, 相对"前=背对基站"的偏航角)
ORIENTS = (("左", 90.0), ("前", 0.0), ("右", -90.0))
TIMEOUT_REASON = "回充超时"

IR_DATA_PATHS = (
    "/IrRecvLeft/Data",
    "/IrRecvFrontLeft/Data",
    "/IrRecvFrontRight/Data",
    "/IrRecvRight/Data",
    "/IrRecvBackLeft/Data",
    "/IrRecvBackRight/Data",
    "/IrRecvLeftTwo/Data",
    "/IrRecvRightTwo/Data",
)
COLLI_PATHS = (
    ("左", "/KeyColliLeft/WorkState"),
    ("右", "/KeyColliRight/WorkState"),
    ("左前", "/KeyColliFrontLeft/WorkState"),
    ("右前", "/KeyColliFrontRight/WorkState"),
)

#: 导航到点容差(m)
NAV_TOL_M = 0.25
#: 导航单次等待上限(s)
NAV_TIMEOUT_S = 120.0


# ── 地图生命周期 ────────────────────────────────────────────────
def saved_map_path(st, mapid):
    """地图在 maps_info 里注册的 bkmap 路径; 未保存返回 ""。"""
    if not mapid:
        return ""
    try:
        return maps_info_path(st, mapid) or ""
    except Exception:
        return ""


def ensure_map_saved(st, mcu, mapid, log, last_ts=None):
    """建图完成后: 未保存则手动保存, 保存后复查 maps_info。

    返回 bkmap 路径; 仍未保存成功返回 ""。
    """
    mapid = str(mapid or active_map_id(st) or "")
    if not mapid:
        log("[地图] 读不到当前地图 ID, 无法检查保存状态")
        return ""
    path = saved_map_path(st, mapid)
    if path:
        log("[地图] 地图 %s 已保存: %s" % (mapid, path))
        return path
    log("[地图] 地图 %s 未保存, 手动保存…" % mapid)
    save_path, _ts = _save_current_map(
        st, mcu, mapid, time.time() if last_ts is None else last_ts, log)
    path = saved_map_path(st, mapid)
    if path:
        invalidate_shared_map()
        log("[地图] 保存完成: %s" % path)
        return path
    log("[地图] 保存后 maps_info 仍没有地图 %s(保存包 %s)" % (mapid, save_path))
    return ""


def restore_test_map(st, svc, mapid, bkmap, log, stopped=None, timeout=20.0):
    """把活动地图恢复成测试开始时那张图。

    已一致直接返回 True; 不一致时先停任务/终止回充, 再 upload_bkmap 加载,
    并校验 GetMapInfo.mapID 回到测试图。
    """
    cur = str(active_map_id(st) or "")
    if cur == str(mapid):
        return True
    path = bkmap or saved_map_path(st, mapid)
    if not path:
        log("[地图] 找不到测试图 %s 的 bkmap, 无法恢复" % (mapid or "?"))
        return False
    log("[地图] 当前地图 %s ≠ 测试图 %s, 重新加载测试图…"
        % (cur or "?", mapid))
    _stop_clean_idle(st, svc, timeout, stopped)
    if not _load_map(st, path, mapid, log):
        log("[地图] 加载测试图失败: %s" % path)
        return False
    invalidate_shared_map()
    _wait_idle(st, 10.0, stopped)
    return True


def prepare_navigation(st, svc, mapid, bkmap, log, stopped=None):
    """每个点位开始导航前调用 —— 无论上一点回充成功还是失败。"""
    return restore_test_map(st, svc, mapid, bkmap, log, stopped)


# ── 几何 ────────────────────────────────────────────────────────
def point_xy(base, angle_deg, dist_m):
    """点位世界坐标: angle 90 = 基站正前方, 0/180 = 沿墙左右。"""
    x0, y0, phi = float(base["X"]), float(base["Y"]), float(base.get("Phi") or 0)
    rad = math.radians(float(angle_deg) - 90.0)
    h = phi + rad
    return (x0 + float(dist_m) * math.cos(h),
            y0 + float(dist_m) * math.sin(h))


def orient_heading(base, angle_deg, orient_delta_deg):
    """该用例需要的车头朝向(弧度): 前=背离基站, 左/右=再转 ±90°。"""
    phi = float(base.get("Phi") or 0)
    return (phi + math.radians(float(angle_deg) - 90.0)
            + math.radians(float(orient_delta_deg)))


def pre_point(target, heading, back_m=0.6):
    """到点前的预置点: 让最后一段导航沿期望车头方向走。"""
    return (float(target[0]) - float(back_m) * math.cos(heading),
            float(target[1]) - float(back_m) * math.sin(heading))


def pose_distance_m(pose, xy):
    try:
        return math.hypot(float(pose.get("X")) - float(xy[0]),
                          float(pose.get("Y")) - float(xy[1]))
    except (TypeError, ValueError):
        return None


# ── 运行时辅助 ───────────────────────────────────────────────────
def _sleep(seconds, stopped):
    end = time.time() + max(0.0, float(seconds))
    while time.time() < end:
        if stopped is not None and stopped.is_set():
            return False
        time.sleep(min(0.2, end - time.time()))
    return True


def _read_pose(st):
    try:
        data = st.call_service("/MapData/GetSlamPose", {}, timeout_ms=5000) or {}
    except Exception:
        return {}
    pose = data.get("data") if isinstance(data, dict) else {}
    return pose if isinstance(pose, dict) and pose.get("Result") else {}


def _read_ir(st):
    vals = st.values()
    out = []
    for path in IR_DATA_PATHS:
        value = vals.get(path)
        if isinstance(value, dict):
            value = value.get("Data")
        try:
            out.append(int(value) if value is not None else None)
        except (TypeError, ValueError):
            out.append(None)
    return out


def _read_colli(st):
    vals = st.values()
    out = {}
    for name, path in COLLI_PATHS:
        value = vals.get(path)
        if isinstance(value, dict):
            value = value.get("WorkState")
        try:
            out[name] = int(value) if value is not None else 0
        except (TypeError, ValueError):
            out[name] = 0
    return out


def _status_text(st):
    value = st.values().get("/CleanTask/CleanAppStatus")
    if isinstance(value, dict):
        value = value.get("CleanAppStatus")
    return str(value or "")


def _undock_if_needed(st, svc, log, stopped):
    """在桩/任务中时下桩并转空闲, move_target 只能在空闲时发。"""
    s = _status_text(st)
    if s in ("work_status_charging", "work_status_full_charging",
             "work_status_base_station"):
        log("[导航] 机器人在桩上(%s), 先下桩" % (status_label(s) or s))
        try:
            svc.start_total_clean()
        except Exception:
            pass
        _sleep(5, stopped)
        st.post_event("/event/task_manager", "pause_clean_task", {})
        _sleep(1, stopped)
        try:
            svc.stop_clean()
        except Exception:
            pass
        _wait_idle(st, 30.0, stopped)
        return True
    if s and s not in ("work_status_idle", "work_status_dormant"):
        _stop_clean_idle(st, svc, 20.0, stopped)
    return False


def _navigate(st, svc, ip, xy, log, stopped):
    """move_target 导航到单个世界坐标; 返回是否到达。"""
    if stopped is not None and stopped.is_set():
        return False
    try:
        svc.set_carrier_work_mode("CARRIER_WORK_NORMAL")
    except Exception:
        pass
    pid = _sweeper_pid(ip)
    if pid is None:
        log("[导航] 取不到 app_sweeper2 进程号")
        return False
    if not st.post_event(
            "/event/move_manager", "navigator_start_node",
            {"node_name": "move_target", "process_id": int(pid),
             "x": int(round(float(xy[0]) * 1000)),
             "y": int(round(float(xy[1]) * 1000))}):
        log("[导航] move_target 下发失败")
        return False
    t0 = time.time()
    try:
        while time.time() - t0 < NAV_TIMEOUT_S:
            if stopped is not None and stopped.is_set():
                return False
            time.sleep(0.5)
            pose = _read_pose(st)
            dev = pose_distance_m(pose, xy)
            if dev is not None and dev <= NAV_TOL_M:
                return True
            s = _status_text(st)
            if s in ("work_status_error", "work_status_back_charge",
                     "work_status_back_charge_pause"):
                log("[导航] 中断: %s" % (status_label(s) or s))
                return False
    finally:
        try:
            st.post_event("/event/move_manager", "navigator_stop",
                          {"node_name": "move_target"})
        except Exception:
            pass
    log("[导航] 超时未到达 (%.2f, %.2f)" % xy)
    return False


def _heading_error_deg(pose, heading):
    """当前位姿 Phi 与目标朝向的偏差(度, -180~180)。"""
    try:
        cur = float(pose.get("Phi") or 0.0)
    except (TypeError, ValueError):
        return None
    if not pose.get("Result"):
        return None
    err = math.degrees(float(heading) - cur)
    while err > 180.0:
        err -= 360.0
    while err < -180.0:
        err += 360.0
    return err


def _navigate_case(st, svc, ip, base, angle, dist, orient_delta,
                   retries, log, stopped):
    """导航到点位; 先到预置点保证车头朝向, 失败重试。

    返回 (是否到达, 实际朝向偏差角度或 None)。
    """
    target = point_xy(base, angle, dist)
    heading = orient_heading(base, angle, orient_delta)
    pre = pre_point(target, heading)

    def _arrived():
        pose = _read_pose(st)
        err = _heading_error_deg(pose, heading)
        return True, err

    for attempt in range(1, max(1, int(retries)) + 1):
        if stopped is not None and stopped.is_set():
            return False, None
        if _navigate(st, svc, ip, pre, log, stopped) \
                and _navigate(st, svc, ip, target, log, stopped):
            ok, err = _arrived()
            # 位姿朝向偏差较大时, 用同一预置点再走一遍修正
            if err is not None and abs(err) > 35.0:
                log("[导航] 朝向偏差较大, 重走预置点修正")
                if _navigate(st, svc, ip, pre, log, stopped) \
                        and _navigate(st, svc, ip, target, log, stopped):
                    _ok, err2 = _arrived()
                    if err2 is not None and abs(err2) < abs(err):
                        err = err2
            return ok, err
        # 预置点不可达时直接到目标点, 先保证测试能继续(朝向可能不满足)
        if _navigate(st, svc, ip, target, log, stopped):
            log("[导航] 预置点失败, 直接到点(朝向可能不满足)")
            return _arrived()
        log("[导航] 第 %d/%d 次到点失败, 重试" % (attempt, retries))
        _sleep(2, stopped)
    return False, None


# ── 执行器 ──────────────────────────────────────────────────────
def run_recharge_test(ip, nav_retries=3, timeout=180.0, out_dir=None,
                      log_fn=None, stop_event=None, on_state=None,
                      stream=None, mcu=None, build_map=False,
                      angles=ANGLES, dists=DISTS, orients=ORIENTS):
    """执行回充测试, 返回 (result, base_dir, report_path)。"""
    def _log(msg):
        if log_fn is not None:
            log_fn(msg)

    def _emit(obj):
        if on_state is not None:
            try:
                on_state(obj)
            except Exception:
                pass

    paths = (["/CleanTask/CleanAppStatus", "/BatteryBattery/BatteryLevel"]
             + list(IR_DATA_PATHS) + [p for _n, p in COLLI_PATHS])
    st, mcu, own_stream, own_mcu = open_test_io(
        ip, stream=stream, mcu=mcu, paths=paths, attempts=3, delay=1.5)
    svc = ParamService(None, stream=st, mcu=mcu)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    base_dir = (_abs_out_dir(out_dir) if out_dir else
                unique_path(_abs_out_dir(os.path.join(
                    "reports", REPORT_SUBDIRS.get("recharge", "回充测试报告"),
                    "recharge_%s" % stamp))))
    os.makedirs(base_dir, exist_ok=True)
    result = {"kind": "recharge", "ip": ip,
              "start_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
              "completed": False, "cases": [],
              "nav_retries": int(nav_retries), "timeout_s": float(timeout)}
    try:
        pose = _read_pose(st)
        if not pose:
            raise RuntimeError("读不到机器人位姿, 请确认机器人已定位")
        base = {"X": float(pose.get("X") or 0),
                "Y": float(pose.get("Y") or 0),
                "Phi": float(pose.get("Phi") or 0)}
        result["base_pose"] = base
        _log("[准备] 基站位姿 (%.2f, %.2f, %.2f)" %
             (base["X"], base["Y"], base["Phi"]))
        if build_map:
            _log("[准备] 测试前建图: 等待机器人回到充电状态…")
            end = time.time() + 600
            while time.time() < end and not (stop_event and stop_event.is_set()):
                s = _status_text(st)
                if s in ("work_status_charging", "work_status_full_charging"):
                    break
                time.sleep(1)
        mapid = str(active_map_id(st) or "")
        if not mapid:
            raise RuntimeError("读不到当前地图 ID, 请先在 APP 完成建图")
        bkmap = ensure_map_saved(st, mcu, mapid, _log)
        result["mapid"] = mapid
        result["bkmap"] = bkmap
        if not bkmap:
            raise RuntimeError("测试地图无法保存, 不能开始回充测试")

        total = len(angles) * len(dists) * len(orients)
        idx = 0
        aborted = False
        for angle in angles:
            for dist in dists:
                for orient, delta in orients:
                    if aborted:
                        break
                    idx += 1
                    if stop_event is not None and stop_event.is_set():
                        result["end_reason"] = "用户停止"
                        aborted = True
                        break
                    row = {"index": idx, "angle": angle, "dist": dist,
                           "orient": orient, "result": "", "nav": "",
                           "seconds": None, "colli_dir": "", "colli_cnt": 0,
                           "reason": "", "ir": []}
                    _emit({"kind": "point", "index": idx - 1,
                           "phase": "run", "row": dict(row)})
                    _log("[点 %d/%d] %d° %.1fm %s: 开始" %
                         (idx, total, angle, dist, orient))
                    if not prepare_navigation(st, svc, mapid, bkmap, _log,
                                              stop_event):
                        row["result"] = "失败"
                        row["reason"] = "测试图恢复失败"
                    else:
                        _undock_if_needed(st, svc, _log, stop_event)
                        ok_nav, _ = _navigate_case(
                            st, svc, ip, base, angle, dist, delta,
                            nav_retries, _log, stop_event)
                        row["nav"] = "通过" if ok_nav else "失败"
                        if not ok_nav:
                            row["result"] = "失败"
                            if stop_event is not None and stop_event.is_set():
                                row["reason"] = "用户停止"
                                result["end_reason"] = "用户停止"
                                aborted = True
                            else:
                                row["reason"] = "导航失败"
                        else:
                            t0 = time.time()
                            colli_last = {n: 0 for n, _p in COLLI_PATHS}
                            colli_cnt = 0
                            colli_hits = {}
                            ok = False
                            reason = ""
                            try:
                                if not svc.start_find_charger():
                                    reason = "回充指令下发失败"
                            except Exception:
                                reason = "回充指令下发失败"
                            last_ir = None
                            last_colli = None
                            while not reason and time.time() - t0 < float(timeout):
                                if stop_event is not None \
                                        and stop_event.is_set():
                                    reason = "用户停止"
                                    break
                                s = _status_text(st)
                                if is_success(s):
                                    ok = True
                                    break
                                if s == "work_status_error":
                                    reason = "机器人故障(%s)" % (
                                        status_label(s) or s)
                                    break
                                ir = _read_ir(st)
                                if ir != last_ir:
                                    last_ir = ir
                                    row["ir"] = ir
                                    _emit({"kind": "ir", "values": ir})
                                colli = _read_colli(st)
                                for name, v in colli.items():
                                    if v and not colli_last.get(name):
                                        colli_cnt += 1
                                        colli_hits[name] = \
                                            colli_hits.get(name, 0) + 1
                                    colli_last[name] = v
                                if colli != last_colli:
                                    last_colli = colli
                                    _emit({"kind": "colli", "values": colli})
                                time.sleep(0.3)
                            if not ok and not reason:
                                reason = TIMEOUT_REASON
                            if reason == "用户停止":
                                result["end_reason"] = "用户停止"
                                aborted = True
                            row["seconds"] = round(time.time() - t0, 1)
                            row["colli_cnt"] = colli_cnt
                            row["colli_dir"] = "、".join(
                                "%s×%d" % (n, c)
                                for n, c in colli_hits.items())
                            row["result"] = "通过" if ok else (
                                TIMEOUT_REASON if reason == TIMEOUT_REASON
                                else "失败")
                            row["reason"] = reason
                    result["cases"].append(row)
                    _emit({"kind": "point", "index": idx - 1,
                           "phase": "done", "row": dict(row)})
                    _log("[点 %d/%d] %s %s %s" %
                         (idx, total, row["result"],
                          ("%.1fs" % row["seconds"])
                          if row["seconds"] is not None else "",
                          row["reason"]))
        result["completed"] = not result.get("end_reason")
    except Exception as e:
        result["end_reason"] = "启动失败: %s" % e
        _log("[失败] %s" % e)
    finally:
        result["end_time"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        try:
            st.post_event("/event/move_manager", "navigator_stop",
                          {"node_name": "move_target"})
        except Exception:
            pass
        close_test_io(st, mcu, own_stream, own_mcu)

    report = _write_recharge_report(result, base_dir, _log)
    result["report"] = report
    _emit({"kind": "finished", "result": result, "base": base_dir})
    return result, base_dir, report


def _abs_out_dir(path):
    return path if os.path.isabs(str(path)) else os.path.join(BASE_DIR, path)


def _write_recharge_report(result, base, log_fn):
    """写 result.json + 简单 Excel 报告(汇总 + 点位明细)。"""
    try:
        with open(os.path.join(base, "result.json"), "w",
                  encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=1)
    except Exception as e:
        log_fn("[报告] result.json 写入失败: %s" % e)
    path = os.path.join(base, "回充测试报告.xlsx")
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font, PatternFill
        from openpyxl.utils import get_column_letter

        wb = Workbook()
        ws = wb.active
        ws.title = "汇总"
        cases = result.get("cases") or []
        passed = sum(1 for c in cases if c.get("result") == "通过")
        failed = sum(1 for c in cases if c.get("result") == "失败")
        timeout = sum(1 for c in cases if c.get("result") == TIMEOUT_REASON)
        rows = [
            ("测试项目", "回充测试"),
            ("设备 IP", result.get("ip")),
            ("开始时间", result.get("start_time")),
            ("点位数", len(cases)),
            ("通过", passed), ("失败", failed), ("回充超时", timeout),
            ("通过率", ("%.1f%%" % (passed * 100.0 / len(cases)))
             if cases else "—"),
            ("结束原因", result.get("end_reason") or "完成"),
        ]
        for r, (k, v) in enumerate(rows, 1):
            ws.cell(r, 1, k).font = Font(bold=True)
            ws.cell(r, 2, v)
        ws.column_dimensions["A"].width = 16
        ws.column_dimensions["B"].width = 40

        ws2 = wb.create_sheet("点位明细")
        headers = ["#", "点位", "朝向", "导航", "回充结果", "用时(s)",
                   "碰撞方向", "碰撞次数", "失败原因"]
        for c, h in enumerate(headers, 1):
            cell = ws2.cell(1, c, h)
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", start_color="4472C4",
                                    end_color="4472C4")
            cell.alignment = Alignment(horizontal="center")
        for r, item in enumerate(cases, 2):
            vals = [item.get("index"),
                    "%s° %.1fm" % (item.get("angle"), item.get("dist")),
                    item.get("orient"), item.get("nav"), item.get("result"),
                    item.get("seconds"), item.get("colli_dir"),
                    item.get("colli_cnt"), item.get("reason")]
            for c, v in enumerate(vals, 1):
                ws2.cell(r, c, v)
        for idx in range(1, len(headers) + 1):
            ws2.column_dimensions[get_column_letter(idx)].width = 14
        wb.save(path)
        log_fn("[报告] %s" % path)
    except Exception as e:
        log_fn("[报告] Excel 写入失败: %s" % e)
        path = ""
    return path
