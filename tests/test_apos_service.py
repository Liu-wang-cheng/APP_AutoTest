# -*- coding: utf-8 -*-
"""ParamService 连接状态: 测试借用推流时也要反映真实链路状态。"""
import time

from core.apos.service import ParamService


class _Stream:
    def __init__(self, running=True, last=None):
        self.running = running
        self._last = last if last is not None else time.time()

    def last_event(self):
        return self._last


def _svc(stream):
    svc = object.__new__(ParamService)
    svc._stream_paused = True
    svc._connected = True
    svc.stream = stream
    return svc


def test_paused_service_checks_borrowed_stream_running():
    svc = _svc(_Stream(running=True))
    assert svc.is_connected() is True
    svc.stream.running = False
    assert svc.is_connected() is False


def test_paused_service_detects_stale_stream():
    svc = _svc(_Stream(running=True, last=time.time() - 300))
    assert svc.is_connected() is False


def test_start_explore_map_matches_app_after_explore_param():
    """APP「重新建图」抓包: afterExplore=RECHARGE_AFTER_EXPLORE_MAP."""
    class _S:
        running = True

        def __init__(self):
            self.events = []

        def post_event(self, topic, event, payload=None):
            self.events.append((topic, event, payload))
            return 0

    stream = _S()
    svc = object.__new__(ParamService)
    svc.stream = stream
    assert svc.start_explore_map() is True
    assert stream.events == [
        ("/event/task_manager", "app_sweeper_start_explore_map",
         {"afterExplore": "RECHARGE_AFTER_EXPLORE_MAP"})]
