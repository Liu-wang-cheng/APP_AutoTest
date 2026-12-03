# -*- coding: utf-8 -*-
"""Nuitka 发行版布局: 启动器把真实数据根通过 AUTOTEST_DATA_DIR 传给子进程."""
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_autotest_data_dir_override(tmp_path):
    code = (
        "import os, sys\n"
        "os.environ['AUTOTEST_DATA_DIR'] = sys.argv[1]\n"
        "sys.path.insert(0, sys.argv[2])\n"
        "import core.driver as d\n"
        "print(d.DATA_DIR)\n"
        "print(d.APP_DIR)\n"
    )
    out = subprocess.run(
        [sys.executable, "-c", code, str(tmp_path), ROOT],
        capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    lines = out.stdout.strip().splitlines()
    assert os.path.normcase(lines[0]) == os.path.normcase(str(tmp_path))
    assert os.path.normcase(lines[1]) == os.path.normcase(ROOT)


def test_launcher_root_uses_onefile_directory(tmp_path, monkeypatch):
    from tools import nuitka_launcher as launcher
    monkeypatch.setenv("NUITKA_ONEFILE_DIRECTORY", str(tmp_path))
    assert launcher._root_dir() == str(tmp_path)


def test_launcher_detaches_without_waiting(tmp_path, monkeypatch):
    """启动器拉起 _internal 后必须立即退出, 否则更新脚本无法改名外层 exe."""
    from tools import nuitka_launcher as launcher

    root = tmp_path / "app"
    monkeypatch.setattr(launcher, "_root_dir", lambda: str(root))
    monkeypatch.setattr(launcher.os.path, "isfile", lambda _p: True)
    monkeypatch.setenv("_PYI_APPLICATION_HOME_DIR", "old-app")
    calls = {}

    class _Proc:
        def wait(self):          # 调用 wait 就说明又变回阻塞启动器了
            raise AssertionError("启动器不应等待子进程")

    def _popen(args, **kwargs):
        calls["args"] = args
        calls["kwargs"] = kwargs
        return _Proc()

    monkeypatch.setattr(launcher.subprocess, "Popen", _popen)
    assert launcher.main() == 0
    kwargs = calls["kwargs"]
    assert kwargs["env"]["AUTOTEST_DATA_DIR"] == str(root)
    assert "_PYI_APPLICATION_HOME_DIR" not in kwargs["env"]
    assert kwargs["creationflags"] & getattr(
        launcher.subprocess, "DETACHED_PROCESS", 0x08)
    assert os.path.basename(calls["args"][0]) == "AutoTest.exe"
