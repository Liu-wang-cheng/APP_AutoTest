# -*- coding: utf-8 -*-
"""Nuitka 发行版的轻量启动器(仅转发启动, 不含业务逻辑).

目录布局:
    AutoTest.exe            <- 本启动器(Nuitka onefile)
    _internal\\AutoTest.exe  <- Nuitka 编译的真实程序
用户数据仍在 AutoTest.exe 同级目录; 通过 AUTOTEST_DATA_DIR 告诉真实程序。
这样现有 OTA 的「AutoTest.exe + _internal\\」布局/替换脚本无需改动。

★ 不能用 PyInstaller 做启动器(用户 2026-12-03): 从旧版更新时 bat 的环境里
  可能带着 `_PYI_APPLICATION_HOME_DIR`, PyInstaller onefile 会误判为子进程并
  报 `_PYI_APPLICATION_HOME_DIR environment variable is not defined!`。
  Nuitka onefile 不依赖这个变量, 启动后立即退出也不占用外层 exe。
"""
import os
import subprocess
import sys


def _root_dir():
    # Nuitka onefile 下 sys.executable 指向临时 python.exe, 原始 exe 在 argv[0];
    # NUITKA_ONEFILE_DIRECTORY 也是原始 exe 所在目录, 优先用它。
    env_dir = os.environ.get("NUITKA_ONEFILE_DIRECTORY", "").strip()
    if env_dir and os.path.isdir(env_dir):
        return os.path.abspath(env_dir)
    argv0 = os.path.abspath(sys.argv[0]) if sys.argv else ""
    if argv0 and os.path.isfile(argv0):
        return os.path.dirname(argv0)
    return os.path.dirname(os.path.abspath(sys.executable))


def _error(msg):
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, msg, "AP自动化测试平台", 0x10)
    except Exception:
        pass


def main():
    root = _root_dir()
    target = os.path.join(root, "_internal", "AutoTest.exe")
    if not os.path.isfile(target):
        _error("程序文件不完整:\n%s\n\n请重新解压/更新安装包。" % target)
        return 1
    env = os.environ.copy()
    # 旧版 PyInstaller 启动器/旧程序可能把下列变量带进更新 bat/新进程,
    # 清理掉, 避免干扰新程序的运行环境。
    for key in list(env):
        if (key.startswith("_PYI_") or key.startswith("NUITKA_ONEFILE_")
                or key in ("_MEIPASS", "_MEIPASS2")):
            env.pop(key, None)
    env["AUTOTEST_DATA_DIR"] = root
    # ★ 启动后**不等待**子进程: 更新脚本要等"正在运行的 PID"退出后改名
    #   AutoTest.exe; 启动器若常驻会占着外层 exe 导致更新改名失败。
    flags = (getattr(subprocess, "CREATE_NO_WINDOW", 0)
             | getattr(subprocess, "DETACHED_PROCESS", 0x00000008))
    try:
        subprocess.Popen([target] + sys.argv[1:], cwd=root, env=env,
                         creationflags=flags, close_fds=True)
    except OSError as e:
        _error("启动失败:\n%s" % e)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
