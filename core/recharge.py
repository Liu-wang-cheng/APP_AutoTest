# -*- coding: utf-8 -*-
"""回充测试: 地图生命周期。

用户要求(2026-12-01):
  · 「测试前建图」完成后先检查当前地图是否已保存; 没有就由工具手动保存一次
    —— 回充测试导航到点位必须有可用地图;
  · 每个点位回充成功(上桩)后, 机器人可能切到建图临时图/重建图; 下一点导航前
    必须重新加载测试开始时那张图;
  · 回充失败同样可能让机器人切图/重建图 —— 导航到下一个目标点之前
    **无论上一点成功还是失败**, 都先恢复测试图, 再导航。

这里只做地图保存/恢复两件事, 建图触发与用例循环由回充执行流程调用。
保存/加载复用重定位测试已验证的 APOS 事件与校验逻辑, 避免两套实现分叉。
"""
import time

from core.apos.map_data import (active_map_id, invalidate_shared_map,
                                maps_info_path)
from core.relocation import (_load_map, _save_current_map, _stop_clean_idle,
                             _wait_idle)


def saved_map_path(st, mapid):
    """地图在 maps_info 里注册的 bkmap 路径; 未保存返回 ""。"""
    if not mapid:
        return ""
    try:
        return maps_info_path(st, mapid) or ""
    except Exception:
        return ""


def ensure_map_saved(st, mcu, mapid, log, last_ts=None):
    """建图完成后: 未保存则手动保存, 保存后复查 maps_info。

    返回 bkmap 路径; 仍未保存成功返回 ""。
    """
    mapid = str(mapid or active_map_id(st) or "")
    if not mapid:
        log("[地图] 读不到当前地图 ID, 无法检查保存状态")
        return ""
    path = saved_map_path(st, mapid)
    if path:
        log("[地图] 地图 %s 已保存: %s" % (mapid, path))
        return path
    log("[地图] 地图 %s 未保存, 手动保存…" % mapid)
    save_path, _ts = _save_current_map(
        st, mcu, mapid, time.time() if last_ts is None else last_ts, log)
    path = saved_map_path(st, mapid)
    if path:
        invalidate_shared_map()
        log("[地图] 保存完成: %s" % path)
        return path
    log("[地图] 保存后 maps_info 仍没有地图 %s(保存包 %s)" % (mapid, save_path))
    return ""


def restore_test_map(st, svc, mapid, bkmap, log, stopped=None, timeout=20.0):
    """把活动地图恢复成测试开始时那张图。

    已一致直接返回 True; 不一致时先停任务/终止回充, 再 upload_bkmap 加载,
    并校验 GetMapInfo.mapID 回到测试图。
    """
    cur = str(active_map_id(st) or "")
    if cur == str(mapid):
        return True
    path = bkmap or saved_map_path(st, mapid)
    if not path:
        log("[地图] 找不到测试图 %s 的 bkmap, 无法恢复" % (mapid or "?"))
        return False
    log("[地图] 当前地图 %s ≠ 测试图 %s, 重新加载测试图…"
        % (cur or "?", mapid))
    _stop_clean_idle(st, svc, timeout, stopped)
    if not _load_map(st, path, mapid, log):
        log("[地图] 加载测试图失败: %s" % path)
        return False
    invalidate_shared_map()
    _wait_idle(st, 10.0, stopped)
    return True


def prepare_navigation(st, svc, mapid, bkmap, log, stopped=None):
    """每个点位开始导航前调用 —— 无论上一点回充成功还是失败。

    回充失败时机器人可能已切到建图临时图/重建图; 先恢复测试开始时那张图,
    再导航到目标点位。地图未变(仍是测试图)则什么都不做, 不触发多余重定位。
    """
    return restore_test_map(st, svc, mapid, bkmap, log, stopped)
