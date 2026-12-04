# -*- coding: utf-8 -*-
"""测试前后电量守卫: 开测前等充电, 中途低电回充后等电继续.

用户 2026-12-04 确认:
  · 开测前只在「充电/充满/烘干」状态检查电量, 电量不足 50% 先等充电;
    其他状态(待机/清扫/回充中…)不看电量, 直接开始;
  · 测试中途设备因低电触发回充, 等回到充电并到 50% 再继续/重测当前点;
  · 重定位测试与回充测试共用本模块.

纯逻辑, 不 import GUI; st/svc 由调用方传入, 便于单测。
"""
import time

from core.apos.status import CHARGING_STATUSES, status_label
from core.apos.test_runtime import battery, status

#: 开测前需要检查电量的状态(用户原话: 充电或烘干)
PRE_TEST_STATUSES = frozenset(CHARGING_STATUSES | {"work_status_dry_mop"})

#: 回充途中状态(设备自己发起的回充)
BACK_CHARGE_STATUSES = frozenset({
    "work_status_back_charge", "work_status_back_charge_pause",
    "work_status_go_charge",
})

#: 电量低于该值且正处于回充/充电 = 低电回充
LOW_BATTERY_PCT = 20.0

#: 视为"在桩上/正在回桩"的状态; 其他状态且电量不足 = 已下桩
ON_DOCK_STATUSES = (CHARGING_STATUSES | BACK_CHARGE_STATUSES | frozenset({
    "work_status_dry_mop", "work_status_base_station",
    "work_status_base_station_pause", "work_status_collect_dust",
    "work_status_wash_mop", "work_status_wash_mop_pause",
}))

#: 等待充电期间下桩多久后自动重新发起回充(用户 2026-12-04)
OFF_DOCK_GRACE_S = 120.0


def battery_pct(st):
    """当前电量百分比; 读不到返回 None."""
    try:
        pct = battery(st)
    except Exception:
        return None
    try:
        pct = float(pct)
    except (TypeError, ValueError):
        return None
    return pct if pct >= 0 else None


def current_status(st):
    """当前 CleanAppStatus 字符串; 读不到返回空串."""
    try:
        return status(st)
    except Exception:
        return ""


def is_low_battery_recharge(st, low_pct=LOW_BATTERY_PCT):
    """是否「电量不足触发的回充/充电中」.

    仅当处于回充途中或充电中、且电量 <= low_pct 才算, 避免普通上桩
    充电(电量充足)被误判。
    """
    pct = battery_pct(st)
    if pct is None or pct > float(low_pct):
        return False
    return current_status(st) in (BACK_CHARGE_STATUSES | CHARGING_STATUSES)


def _is_stopped(stopped):
    """stopped 支持 callable 或 threading.Event."""
    if stopped is None:
        return False
    try:
        if callable(stopped):
            return bool(stopped())
        return bool(stopped.is_set())
    except Exception:
        return False


def _log(log, msg):
    if log is None:
        return
    try:
        log(msg)
    except Exception:
        pass


def wait_charge_to(st, svc=None, min_pct=50.0, log=None, stopped=None,
                   poll_s=30.0, timeout_s=4 * 3600,
                   low_idle_pct=LOW_BATTERY_PCT,
                   logged_pct=None, logged_status=None,
                   off_dock_grace_s=OFF_DOCK_GRACE_S):
    """等电量到 min_pct; 用户停止/超时返回 False.

    低电且机器人已空闲(回充被中断)时重新下发回充, 沿用重定位原有逻辑。
    ★ 等待期间机器人下桩(不在桩上/不在回桩)超过 off_dock_grace_s 且
      电量仍不足时, 每 60 秒重新发起一次回充(用户 2026-12-04 确认),
      直到回桩充到 min_pct; 用户停止仍立即退出。
    ★ 电量/状态没变化就不重复打印; logged_pct/logged_status 是调用方
      已经打印过的初始状态, 传入可避免第一条重复。
    """
    min_pct = float(min_pct)
    end = time.time() + max(0.0, float(timeout_s))
    last_pct = logged_pct
    last_status = logged_status
    last_resend = 0.0
    last_resend_log = 0.0
    off_dock_since = None
    off_dock_logged = False
    while time.time() < end:
        if _is_stopped(stopped):
            return False
        pct = battery_pct(st)
        if pct is not None and pct >= min_pct:
            _log(log, "[电量] 已到 %.0f%%, 继续测试" % pct)
            return True
        s = current_status(st)
        now = time.time()
        reason = ""
        if svc is not None and pct is not None and pct < min_pct and s:
            if (pct < float(low_idle_pct)
                    and s in ("work_status_idle", "work_status_dormant")):
                # 低电却空闲: 回充被中断了, 立即重新发起(限频)
                reason = "当前 %.0f%% 且空闲" % pct
            elif s not in ON_DOCK_STATUSES:
                if off_dock_since is None:
                    off_dock_since = now
                    if not off_dock_logged:
                        off_dock_logged = True
                        _log(log, "[电量] 机器人已下桩(状态=%s, 电量 %.0f%%), "
                                  "%d 秒内未回桩将重新发起回充"
                             % (status_label(s) or s, pct,
                                int(off_dock_grace_s)))
                elif (now - off_dock_since >= float(off_dock_grace_s)
                        and now - last_resend >= 60.0):
                    reason = ("已下桩 %.0f 分钟"
                              % ((now - off_dock_since) / 60.0))
            else:
                off_dock_since = None
                off_dock_logged = False
        else:
            off_dock_since = None
            off_dock_logged = False
        if reason and now - last_resend >= 60.0:
            last_resend = now
            try:
                svc.start_find_charger()
            except Exception:
                pass
            if now - last_resend_log >= 300.0:
                last_resend_log = now
                _log(log, "[电量] %s, 已重新发起回充" % reason)
        # 只在电量或状态变化时打印, 不按时间重复
        if pct != last_pct or s != last_status:
            last_pct, last_status = pct, s
            _log(log, "[电量] 当前 %s%%, %s, 等待充到 %.0f%%…"
                 % (("%.0f" % pct) if pct is not None else "?",
                    status_label(s) or s or "?", min_pct))
        time.sleep(max(0.01, float(poll_s)))
    _log(log, "[电量] 等待充电超时(%d 秒), 按当前电量继续"
         % int(timeout_s))
    return False


def wait_ready_before_test(st, svc=None, min_pct=50.0, log=None,
                           stopped=None, poll_s=30.0, timeout_s=4 * 3600):
    """开测前电量守卫.

    仅当机器人处于充电/充满/烘干时才看电量: 不足 min_pct 就等;
    其他状态直接放行(用户 2026-12-04: 不在充电/烘干就不考虑电量)。
    返回 True=可以开始, False=等待被用户停止或超时。
    """
    s = current_status(st)
    if s not in PRE_TEST_STATUSES:
        _log(log, "[电量] 开测前状态=%s, 不在充电/烘干, 不检查电量"
             % (status_label(s) or s or "?"))
        return True
    pct = battery_pct(st)
    if pct is None:
        # 读不到电量无法判断, 不能阻塞测试(用户口径: 电量不足才等)
        _log(log, "[电量] 开测前在%s, 电量读取失败, 不阻塞, 直接开始"
             % (status_label(s) or s))
        return True
    if pct >= float(min_pct):
        _log(log, "[电量] 开测前在%s, 电量 %.0f%%, 直接开始"
             % (status_label(s) or s, pct))
        return True
    _log(log, "[电量] 开测前在%s, 电量 %.0f%%, 等待充到 %.0f%% 再开始"
         % (status_label(s) or s, pct, float(min_pct)))
    return wait_charge_to(st, svc=svc, min_pct=min_pct, log=log,
                          stopped=stopped, poll_s=poll_s,
                          timeout_s=timeout_s,
                          logged_pct=pct, logged_status=s)
