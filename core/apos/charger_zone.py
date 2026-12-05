# -*- coding: utf-8 -*-
"""充电桩禁区(公共): 位置、几何多边形、闪电标志.

用户 2026-12-04:
  · 充电桩禁区不在机器人 area_info 里, 由配置参数决定:
      global_config.json      — rectangle_back/trapezoid_back/trapezoid_front/
                                rectangle_front/charger_handle_radius_offset
      motion_wall_follow_base.json — avoid_charger_radius(避让半径)
  · 形状与 AP 显示一致(2026-12-04 对照截图): 矩形底座;
  · 所有用到地图的页面/报告统一走这里, 充电桩图标用闪电标志.
"""
import json
import math
import time

from core.apos.file_data import unwrap_file_data

CFG_FILES = ("/oem/bin/app/config/global_config.json",
             "/oem/bin/app/config/motion_wall_follow_base.json")
CFG_KEYS = ("trapezoid_front", "trapezoid_back",
            "rectangle_front", "rectangle_back",
            "charger_handle_radius_offset", "avoid_charger_radius")

#: 闪电标志(归一化坐标, x 向右, y 向下, 半径 1)
BOLT_POINTS = ((0.15, -0.78), (-0.38, 0.10), (-0.06, 0.10),
               (-0.16, 0.78), (0.38, -0.10), (0.06, -0.10))

_CACHE = {"ip": "", "at": 0.0, "params": {}}


def charger_mm(charger_pose):
    """充电桩坐标 -> 毫米; 支持 [x, y](米) / {x, y}(米)."""
    try:
        if isinstance(charger_pose, (list, tuple)) and len(charger_pose) >= 2:
            return float(charger_pose[0]) * 1000.0, \
                float(charger_pose[1]) * 1000.0
        if isinstance(charger_pose, dict):
            x = charger_pose.get("x", charger_pose.get("X"))
            y = charger_pose.get("y", charger_pose.get("Y"))
            if x is not None and y is not None:
                return float(x) * 1000.0, float(y) * 1000.0
    except (TypeError, ValueError):
        pass
    return None


def _read_text(st, ip, path):
    if st is not None:
        try:
            if getattr(st, "running", False):
                # read_file 返回 {"/System/FileStrOp": {...}} 信封, 必须解出
                # FileData, 否则下面 json.loads 永远拿不到 property_set。
                text = unwrap_file_data(st.read_file(path, timeout_ms=3000))
                if text:
                    return text
        except Exception:
            pass
    if ip:
        try:
            from core.apos.map_data import _connect
            c, _err = _connect(ip, 8)
            if c is not None:
                try:
                    _i, out, _e = c.exec_command("cat %s" % path, timeout=10)
                    return out.read().decode("utf-8", "replace")
                finally:
                    c.close()
        except Exception:
            pass
    return ""


def charger_zone_params(st=None, ip="", ttl=300.0):
    """读充电桩禁区几何参数(带 5 分钟缓存); 读不到返回空 dict."""
    ip = str(ip or getattr(st, "_ip", "") or "")
    now = time.time()
    if (ip and _CACHE.get("ip") == ip
            and now - _CACHE.get("at", 0.0) <= ttl):
        return dict(_CACHE["params"])
    cfg = {}
    for path in CFG_FILES:
        raw = _read_text(st, ip, path)
        if not raw:
            continue
        try:
            obj = json.loads(raw)
        except Exception:
            continue
        ps = obj.get("property_set") or obj or {}
        if not isinstance(ps, dict):
            continue
        for key in CFG_KEYS:
            if key in ps and key not in cfg:
                cfg[key] = ps[key]
    if ip and cfg:
        # 读空不缓存: 否则 5 分钟内所有地图读取都会带着空参数, 禁区不显示
        _CACHE.update(ip=ip, at=now, params=dict(cfg))
    return cfg


def charger_zone_polygon(charger_pose, charger_phi, params=None):
    """充电桩禁区多边形(毫米): AP 显示为矩形底座.

    用户 2026-12-04 对照 AP 截图: 禁区是矩形, 长度从 rectangle_back(-0.2)
    到 trapezoid_front(0.25) = 0.45m(与 leave_charger_distance=450mm 一致),
    半宽 charger_handle_radius_offset=0.28; 在充电桩坐标系(x 向前, y 向左)
    生成 [x0,-w] [x1,-w] [x1,w] [x0,w], 再按 charger_phi 旋转、按 pose 平移。
    """
    xy = charger_mm(charger_pose)
    if not xy or not params:
        return []
    try:
        x0 = float(params.get("rectangle_back", -0.2))
        x1 = float(params.get("trapezoid_front",
                              params.get("rectangle_front", 0.25)))
        w = abs(float(params.get("charger_handle_radius_offset", 0.28)))
    except (TypeError, ValueError):
        return []
    if w <= 0 or not (x0 <= x1):
        return []
    try:
        phi = float(charger_phi or 0.0)
    except (TypeError, ValueError):
        phi = 0.0
    cos_p, sin_p = math.cos(phi), math.sin(phi)
    cx, cy = xy
    local = ((x0, -w), (x1, -w), (x1, w), (x0, w))
    out = []
    for lx, ly in local:
        mx, my = lx * 1000.0, ly * 1000.0
        out.append([round(cx + mx * cos_p - my * sin_p, 1),
                    round(cy + mx * sin_p + my * cos_p, 1)])
    return out


def attach_charger_zone(map_data, st=None, ip=""):
    """给 map_data 补上 charger_zone(已有则不动); 返回 map_data."""
    if not isinstance(map_data, dict) or map_data.get("charger_zone"):
        return map_data
    params = charger_zone_params(st, ip)
    zone = charger_zone_polygon(map_data.get("charger_pose"),
                                map_data.get("charger_phi"), params)
    if zone:
        map_data["charger_zone"] = zone
    return map_data


def bolt_polygon(cx, cy, r):
    """闪电标志多边形(PIL/Qt 通用), 按半径 r 缩放."""
    return [(cx + px * r, cy + py * r) for px, py in BOLT_POINTS]
