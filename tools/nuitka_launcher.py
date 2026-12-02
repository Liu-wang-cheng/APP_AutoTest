# -*- coding: utf-8 -*-
"""Nuitka 发行版的轻量启动器(仅转发启动, 不含业务逻辑).

目录布局:
    AutoTest.exe            <- 本启动器(PyInstaller 打包)
    _internal\\AutoTest.exe  <- Nuitka 编译的真实程序
用户数据仍在 AutoTest.exe 同级目录; 通过 AUTOTEST_DATA_DIR 告诉真实程序。
这样现有 OTA 的「AutoTest.exe + _internal\\」布局/替换脚本无需改动。
"""
import os
import subprocess
import sys


def _error(msg):
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, msg, "AutoTest", 0x10)
    except Exception:
        pass


def main():
    root = os.path.dirname(os.path.abspath(sys.executable))
    target = os.path.join(root, "_internal", "AutoTest.exe")
    if not os.path.isfile(target):
        _error("程序文件不完整:\n%s\n\n请重新解压/更新安装包。" % target)
        return 1
    env = os.environ.copy()
    env["AUTOTEST_DATA_DIR"] = root
    # ★ 启动后**不等待**子进程(用户 2026-12-02 的 OTA 兼容性):
    #   更新脚本要等"正在运行的 PID"退出后改名 AutoTest.exe；
    #   如果启动器一直等 Nuitka 子进程，它自己也占着 AutoTest.exe 文件，
    #   ren AutoTest.exe AutoTest.exe.bak 会失败。这里拉起后立即退出，
    #   真正运行的是 _internal\AutoTest.exe，更新时只剩它一个进程。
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
