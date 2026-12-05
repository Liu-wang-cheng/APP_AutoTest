# -*- coding: utf-8 -*-
"""推送看门狗重建会话时不能把 auto_restart 关掉。

2026-12-04 审查: keepalive 里 st.start(..., preserve=True) 没传
auto_restart, UploadStream._start 会把它重置成 False, 看门狗线程下一轮
就退出; 之后长时间等待(等充电)时机器人停推, 状态冻结在旧值。
"""
import time

import core.apos.test_runtime as tr


class FakeSt:
    def __init__(self, auto_restart=True):
        self.running = True
        self._auto_restart = auto_restart
        self.calls = []

    def read(self, paths, timeout_ms=1500):
        return {}

    def last_event(self):
        return 0.0

    def refresh_subscription(self):
        return False

    def start(self, ip, paths, preserve=False, auto_restart=False):
        self.calls.append({"ip": ip, "paths": list(paths),
                           "preserve": preserve,
                           "auto_restart": auto_restart})
        return True


def _stalled_state():
    return {"since": time.time() - 1000.0, "next_try": 0.0}


def test_keepalive_rebuild_preserves_auto_restart(monkeypatch):
    monkeypatch.setattr(tr, "autopack_running", lambda: False)
    st = FakeSt(auto_restart=True)
    ok = tr.keepalive(st, _stalled_state(), lambda _m: None,
                      "1.2.3.4", ["/P/A"])
    assert ok is True
    assert st.calls and st.calls[0]["preserve"] is True
    assert st.calls[0]["auto_restart"] is True


def test_keepalive_rebuild_keeps_watchdog_off_for_shared_stream(monkeypatch):
    """设备页管理的共享流本来不开看门狗, 重建时也不能擅自打开."""
    monkeypatch.setattr(tr, "autopack_running", lambda: False)
    st = FakeSt(auto_restart=False)
    ok = tr.keepalive(st, _stalled_state(), lambda _m: None,
                      "1.2.3.4", ["/P/A"])
    assert ok is True
    assert st.calls[0]["auto_restart"] is False


def test_start_preserve_forwards_auto_restart():
    st = FakeSt(auto_restart=True)
    assert tr.start_preserve(st, "1.2.3.4", ["/P/A"]) is True
    assert st.calls[0]["preserve"] is True
    assert st.calls[0]["auto_restart"] is True
