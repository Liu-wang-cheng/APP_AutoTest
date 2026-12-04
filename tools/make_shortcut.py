# -*- coding: utf-8 -*-
"""创建/更新“AP自动化测试平台”桌面快捷方式(不改 exe 文件名).

用户 2026-12-04: 程序文件仍叫 AutoTest.exe(老版本 OTA 兼容), 只把
快捷方式显示名改成 AP自动化测试平台。

用法:
  python tools/make_shortcut.py [--app-dir DIR] [--link-dir DIR]
默认 app_dir: 打包运行时 = exe 所在目录; 源码仓库 = dist/AutoTest
默认 link_dir: 当前用户桌面
"""
import argparse
import os
import subprocess
import sys

from core.console import force_utf8_stdout

APP_NAME = "AP自动化测试平台"
EXE_NAME = "AutoTest.exe"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _desktop_dir():
    home = os.environ.get("USERPROFILE") or os.path.expanduser("~")
    for name in ("Desktop", "桌面"):
        path = os.path.join(home, name)
        if os.path.isdir(path):
            return path
    return os.path.join(home, "Desktop")


def _default_app_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.argv[0]))
    return os.path.join(ROOT, "dist", "AutoTest")


def shortcut_spec(app_dir, link_dir=None, name=APP_NAME):
    """返回 (exe 路径, 快捷方式路径); exe 不存在时抛 FileNotFoundError."""
    exe = os.path.join(os.path.abspath(app_dir), EXE_NAME)
    if not os.path.isfile(exe):
        raise FileNotFoundError(exe)
    link = os.path.join(link_dir or _desktop_dir(), name + ".lnk")
    return exe, link


def _ps_quote(text):
    return "'" + str(text).replace("'", "''") + "'"


def create_shortcut(exe, link, name=APP_NAME):
    """用 Windows COM(WScript.Shell)创建快捷方式."""
    app_dir = os.path.dirname(exe)
    script = (
        "$ws = New-Object -ComObject WScript.Shell; "
        "$s = $ws.CreateShortcut(%s); "
        "$s.TargetPath = %s; "
        "$s.WorkingDirectory = %s; "
        "$s.IconLocation = %s; "
        "$s.Description = %s; "
        "$s.Save()"
        % (_ps_quote(link), _ps_quote(exe), _ps_quote(app_dir),
           _ps_quote(exe + ",0"), _ps_quote(name)))
    subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
        check=True)
    return link


def main(argv=None):
    force_utf8_stdout()
    ap = argparse.ArgumentParser()
    ap.add_argument("--app-dir", default=_default_app_dir())
    ap.add_argument("--link-dir", default="")
    ap.add_argument("--name", default=APP_NAME)
    args = ap.parse_args(argv)
    try:
        exe, link = shortcut_spec(args.app_dir, args.link_dir or None,
                                  args.name)
    except FileNotFoundError as e:
        print("找不到程序文件: %s" % e)
        return 1
    create_shortcut(exe, link, args.name)
    print("快捷方式已创建: %s -> %s" % (link, exe))
    return 0


if __name__ == "__main__":
    sys.exit(main())
