# -*- coding: utf-8 -*-
"""测试运行期公共接口 (core.apos.test_runtime) 的单元测试。"""
import core.apos.test_runtime as rt


class _Stream:
    def __init__(self, running=True, values=None):
        self.running = running
        self._values = values or {}
        self.calls = []

    def values(self):
        return self._values

    def start(self, ip, paths=None, **kwargs):
        self.calls.append(("start", ip, list(paths or []), kwargs))
        self.running = True
        return True

    def stop(self):
        self.calls.append(("stop",))
        self.running = False

    def read(self, paths, timeout_ms=None):
        self.calls.append(("read", list(paths), timeout_ms))
        return True

    def last_event(self):
        return 0.0


def test_status_and_battery_reads():
    st = _Stream(values={
        "/CleanTask/CleanAppStatus": {"CleanAppStatus": "work_status_idle"},
        "/BatteryBattery/BatteryLevel": "87",
        "/BatteryBattery/BatteryVol": "22895",
    })
    assert rt.status(st) == "work_status_idle"
    assert rt.battery(st) == 87
    assert rt.battery_vol(st) == 22.89


def test_battery_reads_unknown():
    st = _Stream(values={})
    assert rt.status(st) == ""
    assert rt.battery(st) == -1
    assert rt.battery_vol(st) is None


def test_pick_shared_io_filters_dead_handles():
    live, dead = _Stream(True), _Stream(False)
    assert rt.pick_shared_io(live, live) == (live, live)
    assert rt.pick_shared_io(dead, dead) == (None, None)
    assert rt.pick_shared_io(None, None) == (None, None)


def test_merge_paths_keeps_shared_subscription():
    """测试重连不能把设备页的宽订阅挤成测试自己的几条。"""
    class _S:
        _paths = ["/A", "/B", "/MotorFan/Speed"]

    assert rt._merge_paths(["/A", "/C"], _S()) == \
        ["/A", "/C", "/B", "/MotorFan/Speed"]


def test_open_test_io_reuses_running_shared_handles():
    stream, mcu = _Stream(True), _Stream(True)
    st, got_mcu, own_stream, own_mcu = rt.open_test_io(
        "1.2.3.4", stream=stream, mcu=mcu, paths=["/A"])
    assert (st, got_mcu) == (stream, mcu)
    assert (own_stream, own_mcu) == (False, False)
    assert stream.calls == [] and mcu.calls == []


def test_open_test_io_starts_own_handles_and_closes_them():
    stream, mcu = _Stream(False), _Stream(False)
    st, got_mcu, own_stream, own_mcu = rt.open_test_io(
        "1.2.3.4", stream=stream, mcu=mcu, paths=["/A"], attempts=1,
        delay=0)
    assert st is stream and got_mcu is mcu
    assert own_stream is False and own_mcu is False
    rt.close_test_io(st, got_mcu, own_stream, own_mcu)
    assert ("stop",) not in stream.calls
    assert ("stop",) not in mcu.calls


def test_open_test_io_creates_when_not_passed(monkeypatch):
    created = []

    def make(cls):
        def factory():
            obj = cls(False)
            created.append(obj)
            return obj
        return factory

    monkeypatch.setattr(rt, "UploadStream", make(_Stream))
    monkeypatch.setattr(rt, "McuStream", make(_Stream))
    st, mcu, own_stream, own_mcu = rt.open_test_io(
        "1.2.3.4", paths=["/A"], attempts=1, delay=0)
    assert own_stream is True and own_mcu is True
    assert st.running and mcu.running
    assert len(created) == 2
    rt.close_test_io(st, mcu, own_stream, own_mcu)
    assert not st.running and not mcu.running
