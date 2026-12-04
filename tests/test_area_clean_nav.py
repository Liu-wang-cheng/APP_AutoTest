# -*- coding: utf-8 -*-
"""公共小区域划区清扫导航的到达事件测试."""
from core.area_clean_nav import navigate_area_clean


class FakeSt:
    def __init__(self, status="work_status_area_clean"):
        self._v = {"/CleanTask/CleanAppStatus":
                   {"CleanAppStatus": status}}
        self.events = []

    def values(self):
        return self._v

    def read(self, paths, timeout_ms=0):
        return {}

    def call_service(self, *a, **k):
        return {}

    def post_event(self, path, event, payload=None):
        self.events.append(event)


class FakeSvc:
    def __init__(self):
        self.cleared = 0
        self.stopped = 0

    def set_area_info(self, entries):
        return True

    def start_area_clean(self, ids):
        return True

    def clear_area_info(self):
        self.cleared += 1

    def stop_clean(self):
        self.stopped += 1


class FakeMcu:
    def __init__(self, lines):
        self.lines = list(lines)
        self.sent = False

    def log_since(self, ts):
        if self.sent:
            return []
        self.sent = True
        return [(0.0, ln) for ln in self.lines]


def _run(lines, status="work_status_area_clean", timeout=5.0, side=150):
    svc = FakeSvc()
    st = FakeSt(status)
    res = navigate_area_clean(
        st, svc, (0.0, 0.0), lambda _m: None,
        timeout=timeout, mcu=FakeMcu(lines), step_gap_s=0,
        side_mm=side, clear_on_arrival=True)
    return res, svc, st


def test_arrive_target_area_event_is_primary():
    res, svc, st = _run([
        "11-28 2:46:2.887/NA D/move_clean_navigator.cpp:2063 "
        "EVENT_NAVIGATOR_ARRIVE_TARGET_AREA 到达清扫区域",
        "id:navigator_arrive_target_area len:16",
        '{"id" : 101}',
    ])
    assert res["arrived"] is True
    assert "navigator_arrive_target_area" in res["event"]
    # 到达后只暂停任务, 不碰任务管理器/不清区域
    assert "pause_clean_task" in st.events
    assert svc.stopped == 0 and svc.cleared == 0


def test_far_arrive_event_is_rejected():
    res, _svc, _st = _run([
        "cur_pose_ = (5.00, 0.00, 0.00) OpenPathByCircle",
        "id:navigator_arrive_target_area len:16",
    ], timeout=1.0)
    assert res["arrived"] is False


def test_other_node_done_after_move_area_is_not_arrival():
    res, _svc, _st = _run([
        '"node_name" : "move_area",',
        "id:navigator_node_done len:83",
        '"node_name" : "go_back_station",',
    ], timeout=1.0)
    assert res["arrived"] is False


def test_large_area_accepts_edge_arrival():
    res, _svc, _st = _run([
        "cur_pose_ = (0.70, 0.00, 0.00) OpenPathByCircle",
        "id:navigator_arrive_target_area len:16",
    ], side=1500)
    assert res["arrived"] is True


def test_far_move_area_done_is_rejected():
    res, _svc, _st = _run([
        "cur_pose_ = (5.00, 0.00, 0.00) OpenPathByCircle",
        "id:navigator_node_done len:83",
        '"node_name" : "move_area",',
    ], timeout=1.0)
    assert res["arrived"] is False


def test_move_area_node_done_is_also_arrival():
    res, _svc, _st = _run([
        "id:navigator_node_done len:83",
        '"node_name" : "move_area",',
    ])
    assert res["arrived"] is True
    assert "navigator_node_done" in res["event"]


def test_clean_path_entry_is_arrival_fallback():
    res, _svc, _st = _run([
        "area_clean_start",
        "enter zigzag path type",
    ])
    assert res["arrived"] is True
    assert "清扫路径" in res["event"]


def test_clean_finish_still_works_as_fallback():
    res, _svc, _st = _run(["id:clean_finish len:0"])
    assert res["arrived"] is True
    assert "兜底" in res["event"]


def test_zero_timeout_means_wait_until_arrival():
    """timeout=0 表示不限时, 收到到达事件仍然正常返回."""
    res, _svc, _st = _run([
        "cur_pose_ = (0.00, 0.00, 0.00) OpenPathByCircle",
        "id:navigator_arrive_target_area len:16",
    ], timeout=0)
    assert res["arrived"] is True
