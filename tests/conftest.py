"""桌面测试公用设置：无显示器时统一使用 Qt 离屏平台。"""

from __future__ import annotations

import os

import pytest

# 必须在导入 PySide6 前设置，保证 CI 或 ssh 环境不会依赖真实显示器。
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


@pytest.fixture(scope="session")
def qapp():
    """创建进程内唯一的 QApplication；缺少 PySide6 时跳过 Qt 测试。"""
    pytest.importorskip("PySide6")
    from PySide6.QtWidgets import QApplication

    application = QApplication.instance()
    if application is None:
        application = QApplication(["rs-agent-tests"])
    yield application
