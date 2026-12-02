# -*- coding: utf-8 -*-
"""检测本机是否开着 AutopackDebugger（AP 上位机）。

AP 与工具同连一台机器人时会共享 APOS 推送和 7809 调试流的上行带宽；
检测到 AP 后测试/参数服务改用更长的退避，避免两边互相抢重连。
"""
import os
import subprocess
import time

_CACHE = {"at": 0.0, "value": False}
_CREATE_NO_WINDOW = 0x08000000


def autopack_running(ttl=10.0):
    """本机 AP 进程是否在运行（结果缓存 ttl 秒，避免每次轮询都起进程）。"""
    now = time.time()
    if now - _CACHE["at"] < ttl:
        return _CACHE["value"]
    value = False
    if os.name == "nt":
        try:
            out = subprocess.run(
                ["tasklist", "/FI", "IMAGENAME eq AutopackDebugger.exe",
                 "/NH"],
                capture_output=True, text=True, timeout=2,
                creationflags=_CREATE_NO_WINDOW)
            value = "AutopackDebugger" in (out.stdout or "")
        except Exception:
            value = False
    _CACHE.update(at=now, value=value)
    return value
