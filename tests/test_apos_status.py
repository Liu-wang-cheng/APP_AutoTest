# -*- coding: utf-8 -*-
"""公共状态常量/翻译 (core.apos.status) 的单元测试。"""
from core.apos.status import (CHARGING_STATUSES, CLEAN_STATUSES,
                              IDLE_STATUSES, SUCCESS_STATUSES, is_charging,
                              is_clean, is_idle, is_success, status_label,
                              translate_status_text)


def test_status_sets_semantics():
    assert "work_status_total_clean" in CLEAN_STATUSES
    assert "work_status_charging" in CHARGING_STATUSES
    assert "work_status_idle" in IDLE_STATUSES
    # 回充成功不含对桩过渡态(用户 2026-12-01 确认)
    assert "work_status_base_station" not in SUCCESS_STATUSES
    assert {"work_status_collect_dust", "work_status_dry_mop",
            "work_status_wash_mop"} <= SUCCESS_STATUSES


def test_predicates():
    assert is_clean("work_status_segment_clean")
    assert not is_clean("work_status_charging")
    assert is_charging("work_status_full_charging")
    assert not is_charging("work_status_back_charge")
    assert is_idle("work_status_dormant")
    assert not is_idle("work_status_error")
    assert is_success("work_status_wash_mop")
    assert not is_success("work_status_base_station")
    assert not is_clean(None)
    assert not is_charging(None)


def test_status_label():
    assert status_label("work_status_area_clean") == "清扫中"
    assert status_label("work_status_charging") == "充电中"
    assert status_label("work_status_back_charge") == "回充中"
    assert status_label("work_status_unknown_thing") == "unknown_thing"
    assert status_label("") == "运行中"


def test_translate_status_text():
    text = "当前 work_status_charging，下一步 work_status_total_clean"
    assert translate_status_text(text) == "当前 充电中，下一步 清扫中"
    assert translate_status_text(None) == ""
