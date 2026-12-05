# -*- coding: utf-8 -*-
"""充电桩禁区参数读取(不连真机)。

2026-12-04 实测: UploadStream.read_file 返回的是
`{"/System/FileStrOp":{"FileData":"..."}}` 信封, 不能直接 json.loads。
"""
import json

import core.apos.charger_zone as cz


class _St:
    """假推流: read_file 返回 FileStrOp 信封."""

    def __init__(self, texts=None):
        self.running = True
        self._texts = dict(texts or {})

    def read_file(self, path, timeout_ms=3000):
        return self._texts.get(path, "{}")


def _envelope(payload):
    return json.dumps({"/System/FileStrOp": {
        "FilePath": "/x",
        "FileData": json.dumps(payload)}})


def _reset_cache():
    cz._CACHE.update(ip="", at=0.0, params={})


def test_params_unwrap_file_envelope():
    """信封里的 FileData 要解出来, 否则禁区参数永远为空."""
    _reset_cache()
    st = _St({
        cz.CFG_FILES[0]: _envelope({"property_set": {
            "rectangle_back": -0.2,
            "trapezoid_front": 0.25,
            "charger_handle_radius_offset": 0.28}}),
        cz.CFG_FILES[1]: _envelope({"property_set": {
            "avoid_charger_radius": 0.3}}),
    })
    p = cz.charger_zone_params(st, ip="10.0.0.1")
    assert p["rectangle_back"] == -0.2
    assert p["trapezoid_front"] == 0.25
    assert p["avoid_charger_radius"] == 0.3


def test_empty_read_is_not_cached():
    """读空(文件不存在/信封解析失败)不能缓存 5 分钟, 否则后续永远读不到."""
    _reset_cache()

    class Flaky(_St):
        def __init__(self):
            super().__init__()
            self.good = False

        def read_file(self, path, timeout_ms=3000):
            if not self.good:
                return "{}"
            return _envelope({"property_set": {"rectangle_back": -0.2}})

    st = Flaky()
    assert cz.charger_zone_params(st, ip="10.0.0.2") == {}
    st.good = True
    assert cz.charger_zone_params(st, ip="10.0.0.2")["rectangle_back"] == -0.2
