# -*- coding: utf-8 -*-
"""GUI 日志桥: 更新退出前必须能摘干净所有 handler。"""
import logging

from gui.log_bridge import GuiLogHandler, detach_gui_handlers


def test_detach_gui_handlers_removes_all_instances():
    logger = logging.getLogger("vacuum_test_detach_probe")
    logger.handlers.clear()
    seen = []
    h1 = GuiLogHandler(seen.append)
    h2 = GuiLogHandler(seen.append)
    logger.addHandler(h1)
    logger.addHandler(h2)
    assert detach_gui_handlers("vacuum_test_detach_probe") == 2
    assert not [h for h in logger.handlers
                if isinstance(h, GuiLogHandler)]
    logger.warning("after detach")
    assert seen == []
