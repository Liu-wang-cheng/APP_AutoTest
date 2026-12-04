# -*- coding: utf-8 -*-
"""core.charge_guard 单测: 用假 st/svc 覆盖开测前与中途低电回充场景."""
import threading

from core.charge_guard import (battery_pct, is_low_battery_recharge,
                               wait_charge_to, wait_ready_before_test)


class FakeSt:
    """按顺序返回状态快照; 用完后重复最后一个."""

    def __init__(self, snapshots):
        self._snapshots = list(snapshots)
        self._i = 0

    def values(self):
        if not self._snapshots:
            return {}
        snap = self._snapshots[min(self._i, len(self._snapshots) - 1)]
        self._i += 1
        return {
            "/CleanTask/CleanAppStatus": {"CleanAppStatus": snap[0]},
            "/BatteryBattery/BatteryLevel": snap[1],
        }


class FakeSvc:
    def __init__(self):
        self.find_charger_calls = 0

    def start_find_charger(self):
        self.find_charger_calls += 1
        return True


def test_battery_pct_none_when_missing():
    class _Empty:
        def values(self):
            return {}

    assert battery_pct(_Empty()) is None


def test_battery_pct_rejects_negative():
    assert battery_pct(FakeSt([("work_status_charging", -1)])) is None


def test_pre_test_skips_battery_check_when_idle():
    logs = []
    st = FakeSt([("work_status_idle", 10)])
    assert wait_ready_before_test(st, log=logs.append, poll_s=0.01) is True
    assert any("不检查电量" in m for m in logs)


def test_pre_test_returns_immediately_when_charged():
    logs = []
    st = FakeSt([("work_status_charging", 88)])
    assert wait_ready_before_test(st, log=logs.append, poll_s=0.01) is True
    assert any("直接开始" in m for m in logs)


def test_pre_test_waits_until_50_when_charging():
    logs = []
    st = FakeSt([("work_status_charging", 45),
                 ("work_status_charging", 45),
                 ("work_status_charging", 50),
                 ("work_status_charging", 50)])
    assert wait_ready_before_test(st, log=logs.append, poll_s=0.01) is True
    assert any("等待充到 50%" in m for m in logs)
    assert any("已到 50%" in m for m in logs)


def test_pre_test_waits_until_50_when_drying():
    logs = []
    st = FakeSt([("work_status_dry_mop", 40),
                 ("work_status_dry_mop", 40),
                 ("work_status_dry_mop", 50),
                 ("work_status_dry_mop", 50)])
    assert wait_ready_before_test(st, log=logs.append, poll_s=0.01) is True
    assert any("烘干" in m for m in logs)


def test_pre_test_skips_when_battery_unreadable():
    logs = []
    st = FakeSt([("work_status_charging", None)])
    assert wait_ready_before_test(st, log=logs.append, poll_s=0.01) is True
    assert any("读取失败" in m for m in logs)


def test_pre_test_stops_on_user_stop():
    stop = threading.Event()
    stop.set()
    st = FakeSt([("work_status_charging", 40)])
    assert wait_ready_before_test(st, stopped=stop, poll_s=0.01) is False


def test_pre_test_stops_on_callable_stop():
    st = FakeSt([("work_status_charging", 40)])
    assert wait_ready_before_test(st, stopped=lambda: True,
                                  poll_s=0.01) is False


def test_is_low_battery_recharge():
    assert is_low_battery_recharge(
        FakeSt([("work_status_back_charge", 15)]))
    assert is_low_battery_recharge(FakeSt([("work_status_charging", 18)]))
    assert not is_low_battery_recharge(
        FakeSt([("work_status_back_charge", 60)]))
    assert not is_low_battery_recharge(FakeSt([("work_status_idle", 10)]))


def test_wait_charge_to_retriggers_when_idle_and_low():
    svc = FakeSvc()
    st = FakeSt([("work_status_idle", 15)] * 4
                + [("work_status_charging", 50)] * 2)
    assert wait_charge_to(st, svc=svc, min_pct=50, poll_s=0.01) is True
    assert svc.find_charger_calls >= 1


def test_wait_charge_to_logs_only_when_pct_changes():
    logs = []
    st = FakeSt([("work_status_charging", 45)] * 10
                + [("work_status_charging", 46)] * 4
                + [("work_status_charging", 50)] * 2)
    assert wait_charge_to(st, min_pct=50, log=logs.append,
                          poll_s=0.01) is True
    assert sum(1 for m in logs if "当前 45%" in m) == 1
    assert sum(1 for m in logs if "当前 46%" in m) == 1


def test_wait_charge_to_skips_already_logged_initial_state():
    logs = []
    st = FakeSt([("work_status_charging", 45)] * 4
                + [("work_status_charging", 50)] * 2)
    assert wait_charge_to(st, min_pct=50, log=logs.append, poll_s=0.01,
                          logged_pct=45,
                          logged_status="work_status_charging") is True
    assert not any("当前 45%" in m for m in logs)


def test_wait_charge_to_redocks_after_off_dock_grace():
    svc = FakeSvc()
    logs = []
    st = FakeSt([("work_status_idle", 44)] * 60
                + [("work_status_charging", 50)] * 2)
    assert wait_charge_to(st, svc=svc, min_pct=50, log=logs.append,
                          poll_s=0.01, off_dock_grace_s=0.05) is True
    assert svc.find_charger_calls >= 1
    assert any("已下桩" in m for m in logs)


def test_wait_charge_to_no_redock_while_on_dock():
    svc = FakeSvc()
    st = FakeSt([("work_status_charging", 44)])
    assert wait_charge_to(st, svc=svc, min_pct=50, poll_s=0.01,
                          timeout_s=0.05) is False
    assert svc.find_charger_calls == 0


def test_wait_charge_to_no_redock_when_status_unknown():
    svc = FakeSvc()
    st = FakeSt([("", 44)])
    assert wait_charge_to(st, svc=svc, min_pct=50, poll_s=0.01,
                          timeout_s=0.05) is False
    assert svc.find_charger_calls == 0


def test_wait_charge_to_timeout_returns_false():
    st = FakeSt([("work_status_charging", 30)])
    assert wait_charge_to(st, min_pct=50, poll_s=0.01,
                          timeout_s=0.05) is False
