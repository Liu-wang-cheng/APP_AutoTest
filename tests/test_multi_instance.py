# -*- coding: utf-8 -*-
"""多开支持: 按机器人 IP 的连接锁 / 测试锁(用户 2026-12-01)。"""


def test_device_lock_per_ip():
    import random
    from gui import device_lock
    # 随机测试网段: 避免与正在运行的真实 GUI 实例抢同一把 IP 锁
    ip1 = "10.%d.0.1" % random.randint(200, 254)
    ip2 = "10.%d.0.2" % random.randint(200, 254)
    device_lock.release_all()
    assert device_lock.acquire(ip1)
    assert device_lock.acquire(ip1)                 # 同进程 = 已持有
    assert device_lock.acquire(ip2)                 # 另一台设备互不影响
    assert set(device_lock.held_ips()) == {ip1, ip2}
    device_lock.release(ip1)
    assert device_lock.held_ips() == [ip2]
    device_lock.release_all()
    assert device_lock.held_ips() == []


def test_test_lock_path_per_ip():
    from core.endurance import _lock_path
    a = _lock_path("192.168.10.21")
    b = _lock_path("192.168.10.71")
    assert a != b
    assert a.endswith(".lock") and b.endswith(".lock")
    # 不传 IP 退回旧的全局锁(命令行脚本兼容)
    assert _lock_path("") != a


def test_unique_path_avoids_report_collision(tmp_path):
    """两个实例同一秒生成报告: 目录名自动加 _2/_3, 不互相覆盖。"""
    from core.driver import unique_path
    base = tmp_path / "reloc_20261201_140505"
    assert unique_path(str(base)) == str(base)
    base.mkdir()
    second = str(tmp_path / "reloc_20261201_140505_2")
    assert unique_path(str(base)) == second
    (tmp_path / "reloc_20261201_140505_2").mkdir()
    assert unique_path(str(base)) == str(tmp_path / "reloc_20261201_140505_3")
