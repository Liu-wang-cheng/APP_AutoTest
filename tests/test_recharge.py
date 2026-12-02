# -*- coding: utf-8 -*-
"""回充测试地图生命周期(不连真机)。

用户 2026-12-01:
  · 建图完成后检查地图是否保存, 未保存则手动保存;
  · 回充成功后把活动地图恢复成测试开始时那张图。
"""
import json

import core.recharge as recharge


class FakeStream:
    def __init__(self, mapid="100", saved=None):
        self.current = str(mapid)
        self.maps = list(saved or [])     # [{"mapId": ..., "bkmapPath": ...}]
        self.events = []

    def read_file_bytes(self, path, timeout_ms=5000, max_bytes=262144):
        return json.dumps({"maps": self.maps}).encode("utf-8")

    def call_service(self, path, payload=None, timeout_ms=8000):
        if path == "/MapData/GetMapInfo":
            return {"data": {"Mapinfo": {"mapID": self.current}}}
        return {}

    def post_event(self, topic, event, payload=None):
        self.events.append((topic, event, payload or {}))
        if event == "app_sweeper_multi_map_save_map":
            self.maps.append({
                "mapId": self.current,
                "bkmapPath": ("/userdata/store/maps/%s/map/%s.bkmap"
                              % (self.current, self.current)),
            })
        return 0


def test_saved_map_path_finds_registered_map():
    st = FakeStream(saved=[{"mapId": "7", "bkmapPath": "/m/7.bkmap"}])
    assert recharge.saved_map_path(st, "7") == "/m/7.bkmap"
    assert recharge.saved_map_path(st, "8") == ""


def test_ensure_map_saved_skips_save_when_already_registered():
    st = FakeStream(mapid="7",
                    saved=[{"mapId": "7", "bkmapPath": "/m/7.bkmap"}])
    logs = []
    assert recharge.ensure_map_saved(st, None, "7", logs.append) \
        == "/m/7.bkmap"
    assert st.events == []
    assert any("已保存" in line for line in logs)


def test_ensure_map_saved_manually_saves_unsaved_map(monkeypatch):
    st = FakeStream(mapid="9")
    calls = []

    def fake_save(st_, mcu, mapid, last_ts, log):
        calls.append(mapid)
        st_.post_event("/event/task_manager",
                       "app_sweeper_multi_map_save_map", {})
        return "/userdata/store/maps/9/map/9.bkmap", last_ts

    monkeypatch.setattr(recharge, "_save_current_map", fake_save)
    logs = []
    path = recharge.ensure_map_saved(st, None, "9", logs.append)
    assert calls == ["9"]
    assert path == "/userdata/store/maps/9/map/9.bkmap"
    assert any("手动保存" in line for line in logs)


def test_ensure_map_saved_reports_failure_when_still_missing(monkeypatch):
    st = FakeStream(mapid="9")

    def fake_save(st_, mcu, mapid, last_ts, log):
        return "/userdata/store/maps/9/map/9.bkmap", last_ts

    monkeypatch.setattr(recharge, "_save_current_map", fake_save)
    logs = []
    assert recharge.ensure_map_saved(st, None, "9", logs.append) == ""
    assert any("仍没有地图" in line for line in logs)


def test_restore_test_map_noop_when_same_map(monkeypatch):
    st = FakeStream(mapid="5",
                    saved=[{"mapId": "5", "bkmapPath": "/m/5.bkmap"}])

    def boom(*a, **k):
        raise AssertionError("同图时不应停止任务/加载地图")

    monkeypatch.setattr(recharge, "_stop_clean_idle", boom)
    monkeypatch.setattr(recharge, "_load_map", boom)
    assert recharge.restore_test_map(st, None, "5", "/m/5.bkmap",
                                     lambda _m: None)


def test_restore_test_map_reloads_after_map_switched(monkeypatch):
    st = FakeStream(mapid="1",
                    saved=[{"mapId": "5", "bkmapPath": "/m/5.bkmap"}])
    calls = {}

    def fake_stop(st_, svc, timeout=20.0, stopped=None):
        calls["stopped"] = True

    def fake_load(st_, path, mapid, log):
        calls["load"] = (path, mapid)
        st_.current = str(mapid)
        return True

    monkeypatch.setattr(recharge, "_stop_clean_idle", fake_stop)
    monkeypatch.setattr(recharge, "_load_map", fake_load)
    monkeypatch.setattr(recharge, "_wait_idle", lambda *a, **k: True)
    logs = []
    assert recharge.restore_test_map(st, object(), "5", "/m/5.bkmap",
                                     logs.append)
    assert calls["stopped"] is True
    assert calls["load"] == ("/m/5.bkmap", "5")
    assert any("重新加载测试图" in line for line in logs)


def test_prepare_navigation_restores_map_before_nav(monkeypatch):
    """回充失败后下一轮导航前同样先恢复测试图(用户 2026-12-01)。"""
    seen = {}

    def fake_restore(st_, svc, mapid, bkmap, log, stopped=None):
        seen["args"] = (mapid, bkmap, stopped)
        return True

    monkeypatch.setattr(recharge, "restore_test_map", fake_restore)
    stop = lambda: False
    assert recharge.prepare_navigation(object(), object(), "5",
                                       "/m/5.bkmap", lambda _m: None, stop)
    assert seen["args"] == ("5", "/m/5.bkmap", stop)


def test_restore_test_map_fails_without_bkmap():
    st = FakeStream(mapid="1")
    logs = []
    assert not recharge.restore_test_map(st, None, "5", "", logs.append)
    assert any("找不到测试图" in line for line in logs)
