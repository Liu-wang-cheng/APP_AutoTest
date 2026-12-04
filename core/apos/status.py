# -*- coding: utf-8 -*-
"""机器人工作状态: 公共常量与中文翻译(各测试页/报告共用).

把原先散落在 endurance / loop_clean / relocation / recharge_page / service
里的 work_status_* 集合收口到这里, 避免同一语义维护多份。
"""
import re

#: 正在清扫(含区域/定点/分段)
CLEAN_STATUSES = frozenset({
    "work_status_total_clean", "work_status_area_clean",
    "work_status_segment_clean", "work_status_curpoint_clean",
    "work_status_clean",
})

#: 真正在充电(回充成功后的充电态; 不含回充途中)
CHARGING_STATUSES = frozenset({
    "work_status_charging", "work_status_full_charging",
})

#: 空闲/可开始下一状态
IDLE_STATUSES = frozenset({
    "work_status_idle", "work_status_charging", "work_status_full_charging",
    "work_status_dormant", "work_status_base_station",
})

#: 回充成功: 充电/充满/集尘/烘干/洗拖布; base_station 是过渡态, 不算成功
SUCCESS_STATUSES = CHARGING_STATUSES | frozenset({
    "work_status_collect_dust", "work_status_dry_mop",
    "work_status_wash_mop",
})

STATUS_LABELS = {
    "work_status_charging": "充电中",
    "work_status_full_charging": "充满",
    "work_status_back_charge": "回充中",
    "work_status_go_charge": "回充中",
    "work_status_idle": "待机",
    "work_status_dormant": "休眠",
    "work_status_error": "故障",
    "work_status_pause": "暂停",
    "work_status_base_station": "对桩中",
    "work_status_base_station_pause": "对桩暂停",
    "work_status_collect_dust": "集尘中",
    "work_status_dry_mop": "烘干中",
    "work_status_wash_mop": "洗拖布",
    "work_status_wash_mop_pause": "洗拖布暂停",
    "work_status_back_wash": "回洗拖布",
    "work_status_back_wash_pause": "回洗暂停",
    "work_status_explore_map": "建图中",
    "work_status_remote": "遥控中",
    "work_status_shutdown": "关机",
}

_STATUS_TOKEN_RE = re.compile(r"work_status_[a-z0-9_]+")


def is_clean(status):
    return str(status or "") in CLEAN_STATUSES


def is_charging(status):
    return str(status or "") in CHARGING_STATUSES


def is_idle(status):
    return str(status or "") in IDLE_STATUSES


def is_success(status):
    return str(status or "") in SUCCESS_STATUSES


def status_label(status):
    """work_status_* → 可读中文(清扫类统一显示「清扫中」)."""
    status = str(status or "")
    if status in CLEAN_STATUSES:
        return "清扫中"
    if status in STATUS_LABELS:
        return STATUS_LABELS[status]
    return status.replace("work_status_", "") or "运行中"


def translate_status_text(text):
    """把任意文本里的 work_status_xxx 换成中文."""
    return _STATUS_TOKEN_RE.sub(lambda m: status_label(m.group(0)),
                                str(text or ""))
