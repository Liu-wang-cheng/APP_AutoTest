# -*- coding: utf-8 -*-
"""回充测试页: 点位示意图 + 30 个用例(10 点位 x 前/左/右)。

点位图是固定 3x5m 环境示意图(不依赖机器人地图): 基站在 5m 墙中央,
每个点位 3 个机器人图标(左/前/右), 颜色按该朝向的回充结果更新。
"""
import math
import os
from collections import deque

from PySide6.QtCore import QPointF, QRectF, Qt, QUrl, Signal
from PySide6.QtGui import (QColor, QDesktopServices, QFont, QPainter,
                           QPalette, QPen, QPolygonF)
from PySide6.QtWidgets import (QCheckBox, QHBoxLayout, QHeaderView, QLabel,
                               QPlainTextEdit, QPushButton, QSpinBox,
                               QSplitter, QTableWidget, QTableWidgetItem,
                               QVBoxLayout, QWidget)

from core.driver import BASE_DIR, REPORT_SUBDIRS

ANGLES = (0, 45, 90, 135, 180)
DISTS = (1.0, 2.0)
#: 每个点位的三个朝向(相对"前=背对基站"的偏移角, 屏幕坐标)
ORIENTS = (("左", 90.0), ("前", 0.0), ("右", -90.0))
ROOM_W, ROOM_H = 5.0, 3.0              # m
PASS_COLOR = QColor("#22c55e")
FAIL_COLOR = QColor("#ef4444")
WAIT_COLOR = QColor("#cbd5e1")
RUN_COLOR = QColor("#2563eb")
ORANGE = QColor("#f59e0b")
TXT = QColor("#1e293b")
SUB = QColor("#64748b")
#: 单点位回充超时(工具判定时限, 默认 180s); 报告与界面的结果都写这个值
TIMEOUT_REASON = "回充超时"


def case_key(angle, dist, orient):
    return (float(angle), float(dist), str(orient))


class RechargeMapView(QWidget):
    """3x5m 环境点位示意图(每点 3 个朝向, 实时着色)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._status = {}          # key -> None/True/False/"run"
        self._current = None
        self.setMinimumSize(420, 300)

    def set_status(self, angle, dist, orient, status):
        self._status[case_key(angle, dist, orient)] = status
        self.update()

    def set_current(self, angle, dist, orient):
        self._current = case_key(angle, dist, orient)
        self.update()

    def clear(self):
        self._status = {}
        self._current = None
        self.update()

    def _point_xy(self, angle, dist, ox, oy, scale):
        rad = math.radians(angle)
        inward = 0.35 if angle in (0, 180) else 0.0
        return QPointF(ox + 2.5 * scale + math.cos(rad) * dist * scale,
                       oy + math.sin(rad) * dist * scale + inward * scale)

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()

        top_pad = 40
        bottom_pad = 10
        scale = min((w - 80) / ROOM_W, (h - top_pad - bottom_pad) / ROOM_H)
        scale = max(40.0, scale)
        room_w, room_h = ROOM_W * scale, ROOM_H * scale
        ox = (w - room_w) / 2
        # 宽高比受宽度限制时, 房间在卡片内垂直居中, 避免底部大片留白
        oy = top_pad + max(0.0, (h - top_pad - bottom_pad - room_h) / 2.0)
        dock = QPointF(ox + room_w / 2, oy)

        # 白底卡片只包住点位图(不再铺满整行): 宽窗口下两侧不再出现大片空白
        card_pad = 24
        p.setPen(QPen(QColor("#e2e8f0"), 1))
        p.setBrush(QColor("#ffffff"))
        p.drawRoundedRect(
            QRectF(ox - card_pad, 0.5, room_w + 2 * card_pad, h - 1), 8, 8)

        # 房间与 5m 墙
        p.setPen(QPen(QColor("#cbd5e1"), 1.5))
        p.setBrush(QColor("#ffffff"))
        p.drawRoundedRect(QRectF(ox, oy, room_w, room_h), 6, 6)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#e2e8f0"))
        p.drawRect(QRectF(ox, oy - 10, room_w, 10))
        f = QFont("Microsoft YaHei UI")
        f.setPixelSize(10)
        p.setFont(f)
        p.setPen(SUB)
        p.drawText(QRectF(ox, oy - 28, room_w, 18),
                   Qt.AlignLeft | Qt.AlignVCenter, "5 m 墙（基站居中）")

        # 图例: 通过/未通过/未测 放右上角(原来在底部, 占用了点位图高度)
        fm = p.fontMetrics()
        items = (("通过", PASS_COLOR), ("未通过", FAIL_COLOR),
                 ("未测", WAIT_COLOR))
        widths = [12 + fm.horizontalAdvance(txt) for txt, _ in items]
        gap = 12
        lx = ox + room_w - (sum(widths) + gap * (len(items) - 1))
        ly = oy - 20
        for (txt, col), iw in zip(items, widths):
            p.setBrush(col)
            p.setPen(Qt.NoPen)
            p.drawEllipse(QPointF(lx + 4, ly), 4, 4)
            p.setPen(SUB)
            p.drawText(QRectF(lx + 10, ly - 8, iw, 16),
                       Qt.AlignLeft | Qt.AlignVCenter, txt)
            lx += iw + gap

        # 基站
        dw, dh = 64, 20
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#334155"))
        p.drawRoundedRect(QRectF(dock.x() - dw / 2, dock.y() - dh / 2,
                                 dw, dh), 5, 5)
        p.setBrush(PASS_COLOR)
        p.drawEllipse(QPointF(dock.x() - 22, dock.y()), 3, 3)
        p.drawEllipse(QPointF(dock.x() + 22, dock.y()), 3, 3)
        p.setPen(QColor("#ffffff"))
        p.drawText(QRectF(dock.x() - dw / 2, dock.y() - dh / 2, dw, dh),
                   Qt.AlignCenter, "基站")

        r = max(7.0, min(13.0, scale * 0.065))
        compact = scale < 130
        ref = QPointF(dock.x(), dock.y() + r + 14)
        self._robot(p, WAIT_COLOR, None, ref, math.pi / 2, r)
        p.setPen(SUB)
        p.drawText(QRectF(ref.x() - 40, ref.y() + r + 2, 80, 14),
                   Qt.AlignHCenter, "在桩机器人")

        for angle in ANGLES:
            for dist in DISTS:
                pos = self._point_xy(angle, dist, ox, oy, scale)
                p.setPen(QPen(QColor(148, 163, 184, 150), 1, Qt.DashLine))
                p.drawLine(dock, pos)
                statuses = [self._status.get(case_key(angle, dist, o))
                            for o, _ in ORIENTS]
                tested = [s for s in statuses if s is not None]
                agg = sum(1 for s in tested if s is True)
                for i, (orient, delta) in enumerate(ORIENTS):
                    cx = pos.x() + (i - 1) * (r * 2 + 3)
                    self._robot(p, self._color(statuses[i]),
                                statuses[i], QPointF(cx, pos.y()),
                                math.pi / 2 + math.radians(delta), r)
                    if self._current == case_key(angle, dist, orient):
                        p.setBrush(Qt.NoBrush)
                        p.setPen(QPen(RUN_COLOR, 1.5))
                        p.drawEllipse(QPointF(cx, pos.y()), r + 4, r + 4)
                    if not compact:
                        p.setPen(SUB)
                        p.drawText(QRectF(cx - 10, pos.y() + r + 1, 20, 11),
                                   Qt.AlignHCenter, orient)
                label = "%d° %.0fm" % (angle, dist)
                ly = pos.y() + r + (3 if compact else 13)
                if tested:
                    color = (PASS_COLOR if agg == len(tested) == 3
                             else FAIL_COLOR if agg == 0 else ORANGE)
                    text = "%s · %d/3" % (label, agg)
                else:
                    color = SUB
                    text = label
                p.setPen(color)
                p.drawText(QRectF(pos.x() - 60, ly, 120, 14),
                           Qt.AlignHCenter, text)

        p.end()

    @staticmethod
    def _color(status):
        if status == "run":
            return RUN_COLOR
        return {True: PASS_COLOR, False: FAIL_COLOR}.get(status, WAIT_COLOR)

    @staticmethod
    def _robot(p, c, status, center, heading, r):
        tested = status not in (None,)
        body = QColor("#ffffff") if status is None else c
        edge = c if status is not None else QColor("#94a3b8")
        p.setBrush(body)
        p.setPen(QPen(edge, 1.2))
        p.drawEllipse(center, r, r)
        qt_deg = -math.degrees(heading)
        arc_r = max(1.0, r - 1.0)
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor("#ffffff") if tested else QColor("#334155"),
                      1.6, Qt.SolidLine, Qt.RoundCap))
        p.drawArc(QRectF(center.x() - arc_r, center.y() - arc_r,
                         2 * arc_r, 2 * arc_r),
                  int((qt_deg - 42) * 16), int(84 * 16))
        p.setBrush(QColor("#ffffff"))
        p.setPen(QPen(edge, 0.8))
        p.drawEllipse(center, max(2.0, r * 0.34), max(2.0, r * 0.34))
        ux, uy = math.cos(heading), math.sin(heading)
        px, py = -uy, ux
        tip = QPointF(center.x() + ux * (r + 2.6),
                      center.y() + uy * (r + 2.6))
        b1 = QPointF(center.x() + ux * r + px * 2.6,
                     center.y() + uy * r + py * 2.6)
        b2 = QPointF(center.x() + ux * r - px * 2.6,
                     center.y() + uy * r - py * 2.6)
        p.setBrush(QColor("#ffffff") if tested else QColor("#94a3b8"))
        p.setPen(QPen(edge, 0.6) if not tested else Qt.NoPen)
        p.drawPolygon(QPolygonF([tip, b1, b2]))


class SignalChart(QWidget):
    """小型双通道实时信号图(滚动窗口): 红外对桩 / 碰撞触发。

    执行流程每次读到信号就 add_sample(左, 右); 为空时显示等待提示。
    """

    MAXLEN = 180

    def __init__(self, title, y_max, colors, parent=None):
        super().__init__(parent)
        self.title = title
        self.y_max = float(y_max)
        self.colors = colors
        self.samples = deque(maxlen=self.MAXLEN)
        self.setMinimumSize(200, 110)

    def add_sample(self, left, right):
        try:
            self.samples.append((float(left), float(right)))
        except (TypeError, ValueError):
            return
        self.update()

    def clear(self):
        self.samples.clear()
        self.update()

    def _value_text(self, v):
        if self.y_max <= 1.0:
            return "触发" if v >= 0.5 else "未触发"
        return "%d" % round(v)

    def _xy(self, plot, idx, value):
        ratio = idx / float(self.MAXLEN - 1)
        v = min(max(float(value), 0.0), self.y_max)
        return (plot.left() + plot.width() * ratio,
                plot.bottom() - plot.height() * v / self.y_max)

    def paintEvent(self, ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        p.setPen(QPen(QColor("#e2e8f0"), 1))
        p.setBrush(QColor("#ffffff"))
        p.drawRoundedRect(QRectF(0.5, 0.5, w - 1, h - 1), 8, 8)

        f = QFont("Microsoft YaHei UI")
        f.setPixelSize(11)
        p.setFont(f)
        p.setPen(TXT)
        p.drawText(QRectF(12, 7, w - 24, 18),
                   Qt.AlignLeft | Qt.AlignVCenter, self.title)

        # 右上角: 图例 + 当前值
        lf = QFont("Microsoft YaHei UI")
        lf.setPixelSize(9)
        p.setFont(lf)
        fm = p.fontMetrics()
        names = ("左", "右")
        vals = self.samples[-1] if self.samples else (None, None)
        parts = []
        for i, name in enumerate(names):
            txt = name + (" %s" % self._value_text(vals[i])
                          if vals[i] is not None else "")
            parts.append((name, txt))
        widths = [8 + fm.horizontalAdvance(t) for _n, t in parts]
        x = w - 12 - (sum(widths) + 10)
        for i, (_n, txt) in enumerate(parts):
            p.setBrush(self.colors[i])
            p.setPen(Qt.NoPen)
            p.drawEllipse(QPointF(x + 3, 16), 3, 3)
            p.setPen(SUB)
            p.drawText(QRectF(x + 8, 8, widths[i], 16),
                       Qt.AlignLeft | Qt.AlignVCenter, txt)
            x += widths[i] + 10

        plot = QRectF(14, 30, w - 28, h - 42)
        if plot.width() <= 0 or plot.height() <= 0:
            p.end()
            return
        p.setPen(QPen(QColor(148, 163, 184, 70), 1, Qt.DashLine))
        for i in range(1, 4):
            y = plot.top() + plot.height() * i / 4.0
            p.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
        if self.y_max > 1.0:
            p.setPen(SUB)
            p.drawText(QRectF(plot.left(), plot.top() - 1, 30, 12),
                       Qt.AlignLeft, "%d" % int(self.y_max))
            p.drawText(QRectF(plot.left(), plot.bottom() - 12, 20, 12),
                       Qt.AlignLeft, "0")

        if not self.samples:
            p.setPen(SUB)
            p.drawText(plot, Qt.AlignCenter, "等待测试数据…")
            p.end()
            return

        for i, color in enumerate(self.colors):
            p.setPen(QPen(color, 1.6))
            last = None
            for idx, sample in enumerate(self.samples):
                x, y = self._xy(plot, idx, sample[i])
                if last is not None:
                    if self.y_max <= 1.0:
                        # 0/1 信号画成阶梯线, 触发时刻更直观
                        p.drawLine(QPointF(last[0], last[1]), QPointF(x, last[1]))
                        p.drawLine(QPointF(x, last[1]), QPointF(x, y))
                    else:
                        p.drawLine(QPointF(last[0], last[1]), QPointF(x, y))
                last = (x, y)
        p.end()


class RechargePage(QWidget):
    """回充测试页(点位图 + 30 个用例 + 日志)。"""

    runningChanged = Signal(bool)

    def __init__(self, device=None, parent=None):
        super().__init__(parent)
        self.device = device
        self._rows = {}
        self._build_ui()
        self._fill_table()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 8, 10, 8)
        root.setSpacing(6)

        head = QHBoxLayout()
        title = QLabel("回充测试")
        title.setStyleSheet("font-size:16px;font-weight:700;color:#1e293b;")
        head.addWidget(title)
        head.addSpacing(14)
        self.build_map_chk = QCheckBox("测试前建图")
        self.build_map_chk.setChecked(True)
        self.build_map_chk.setToolTip("测试前先让机器人建图，等回充进入充电状态再开始")
        head.addWidget(self.build_map_chk)
        head.addSpacing(12)
        head.addWidget(QLabel("导航重试"))
        self.retry_spin = QSpinBox()
        self.retry_spin.setRange(1, 5)
        self.retry_spin.setValue(3)
        self.retry_spin.setToolTip("单个目标导航失败后的最大尝试次数")
        head.addWidget(self.retry_spin)
        head.addSpacing(12)
        head.addWidget(QLabel("回充超时"))
        self.timeout_spin = QSpinBox()
        self.timeout_spin.setRange(60, 900)
        # 单个点位从「开始回充」到进入成功状态的时限, 超时判失败(原因记「回充超时」)。
        # 只是工具的判定时限, 不干预机器人自身的回充时长(机器人自带配置, 通常 20 分钟)。
        self.timeout_spin.setValue(180)
        self.timeout_spin.setSuffix(" 秒")
        self.timeout_spin.setToolTip(
            "单个点位回充判定时限，超时记「回充超时」；不影响机器人自身回充时长")
        head.addWidget(self.timeout_spin)
        head.addSpacing(10)
        self.start_btn = QPushButton("开始测试")
        self.start_btn.setObjectName("runBtn")
        self.stop_btn = QPushButton("停止")
        self.stop_btn.setObjectName("stopBtn")
        self.stop_btn.setEnabled(False)
        head.addWidget(self.start_btn)
        head.addWidget(self.stop_btn)
        self.open_report_btn = QPushButton("打开报告")
        self.open_report_btn.setObjectName("chipBtn")
        self.open_report_btn.setToolTip("打开回充测试报告目录")
        self.open_report_btn.clicked.connect(self._open_report)
        head.addSpacing(6)
        head.addWidget(self.open_report_btn)
        head.addStretch(1)
        root.addLayout(head)

        split = QSplitter(Qt.Vertical)
        # 左侧点位图 + 右侧红外/碰撞信号图(点位图靠左, 右侧利用空白)
        top = QWidget()
        hl = QHBoxLayout(top)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(6)
        self.map_view = RechargeMapView()
        hl.addWidget(self.map_view, 3)
        sig_box = QWidget()
        sl = QVBoxLayout(sig_box)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(6)
        self.ir_chart = SignalChart(
            "红外对桩信号", 255.0,
            (QColor("#2563eb"), QColor("#f59e0b")))
        self.colli_chart = SignalChart(
            "碰撞触发信号", 1.0,
            (QColor("#dc2626"), QColor("#7c3aed")))
        sl.addWidget(self.ir_chart, 1)
        sl.addWidget(self.colli_chart, 1)
        hl.addWidget(sig_box, 2)
        split.addWidget(top)

        bottom = QWidget()
        bl = QVBoxLayout(bottom)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.setSpacing(4)
        table_box = QWidget()
        tl = QVBoxLayout(table_box)
        tl.setContentsMargins(0, 0, 0, 0)
        tl.setSpacing(4)
        t_title = QLabel("测试点位（30）")
        t_title.setStyleSheet(
            "color:#2563eb;font-weight:bold;font-size:13px;")
        tl.addWidget(t_title)
        self.table = QTableWidget(0, 9)
        self.table.setHorizontalHeaderLabels(
            ["#", "点位", "朝向", "导航", "回充结果", "用时(s)",
             "碰撞方向", "碰撞次数", "失败原因"])
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(26)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        hdr = self.table.horizontalHeader()
        hdr.setHighlightSections(False)
        pal = self.table.palette()
        for group in (QPalette.Active, QPalette.Inactive, QPalette.Disabled):
            pal.setColor(group, QPalette.Highlight, QColor("#ffffff"))
            pal.setColor(group, QPalette.HighlightedText, QColor("#1e293b"))
        self.table.setPalette(pal)
        self.table.setStyleSheet(
            "QTableWidget{selection-background-color:#ffffff;outline:0;}"
            "QTableWidget::item:selected{background:#ffffff;color:#1e293b;}"
            "QTableWidget::item:focus{outline:none;border:none;}")
        hdr.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        hdr.setSectionResizeMode(3, QHeaderView.Stretch)
        hdr.setSectionResizeMode(4, QHeaderView.Stretch)
        hdr.setSectionResizeMode(5, QHeaderView.ResizeToContents)
        hdr.setSectionResizeMode(6, QHeaderView.ResizeToContents)
        hdr.setSectionResizeMode(7, QHeaderView.ResizeToContents)
        hdr.setSectionResizeMode(8, QHeaderView.ResizeToContents)
        self.table.setMinimumHeight(120)
        tl.addWidget(self.table, 1)
        bl.addWidget(table_box, 3)

        log_box = QWidget()
        ll = QVBoxLayout(log_box)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.setSpacing(4)
        l_title = QLabel("运行日志")
        l_title.setStyleSheet(
            "color:#2563eb;font-weight:bold;font-size:13px;")
        ll.addWidget(l_title)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(3000)
        self.log.setStyleSheet(
            "font-family:Consolas,'Microsoft YaHei';font-size:11px;")
        ll.addWidget(self.log, 1)
        bl.addWidget(log_box, 1)

        split.addWidget(bottom)
        split.setStretchFactor(0, 7)
        split.setStretchFactor(1, 2)
        split.setSizes([520, 200])
        root.addWidget(split, 1)

        self.start_btn.clicked.connect(self._on_start)
        self.stop_btn.clicked.connect(self._on_stop)

    def _open_report(self):
        path = os.path.join(BASE_DIR, "reports",
                            REPORT_SUBDIRS.get("recharge", "回充测试报告"))
        try:
            os.makedirs(path, exist_ok=True)
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))
        except Exception as e:
            self._append("[错误] 打开报告目录失败: %s" % e)

    def _fill_table(self):
        self.table.setRowCount(0)
        self._rows = {}
        row = 0
        for angle in ANGLES:
            for dist in DISTS:
                for orient, _ in ORIENTS:
                    self.table.insertRow(row)
                    vals = [str(row + 1), "%d° %.0fm" % (angle, dist),
                            orient, "—", "—", "—", "—", "0", ""]
                    for col, text in enumerate(vals):
                        item = QTableWidgetItem(text)
                        item.setTextAlignment(Qt.AlignCenter)
                        self.table.setItem(row, col, item)
                    self._rows[case_key(angle, dist, orient)] = row
                    row += 1

    def _on_start(self):
        self._append("[提示] 回充测试执行流程正在接入；当前版本先展示点位图与用例表。")
        self._append("[提示] 已具备: 建图/导航重试/原地转向/删图回充/红外对桩/碰撞统计。")

    def _on_stop(self):
        self._append("[停止] 当前没有运行中的回充测试。")

    def _set_row(self, row, ok, seconds, colli_dir, colli_cnt, reason=""):
        nav = QTableWidgetItem("通过" if ok else "失败")
        # 超时不是导航失败, 结果列要直接显示「回充超时」(用户 2026-12-01)
        res_text = "通过" if ok else (TIMEOUT_REASON if reason == TIMEOUT_REASON
                                      else "失败")
        res = QTableWidgetItem(res_text)
        res.setForeground(PASS_COLOR if ok else FAIL_COLOR)
        for col, item in ((3, nav), (4, res),
                          (5, QTableWidgetItem("%.1f" % seconds)),
                          (6, QTableWidgetItem(colli_dir)),
                          (7, QTableWidgetItem(str(colli_cnt))),
                          (8, QTableWidgetItem(reason))):
            item.setTextAlignment(Qt.AlignCenter)
            self.table.setItem(row, col, item)

    def update_ir_signal(self, left, right):
        """执行流程读到红外对桩信号时调用(左/右)。"""
        self.ir_chart.add_sample(left, right)

    def update_collision_signal(self, left, right):
        """执行流程读到碰撞触发信号时调用(左/右, 0/1)。"""
        self.colli_chart.add_sample(left, right)

    def clear_signals(self):
        """每个点位开始时清空上一轮的信号曲线。"""
        self.ir_chart.clear()
        self.colli_chart.clear()

    def _append(self, text):
        self.log.appendPlainText(text)
