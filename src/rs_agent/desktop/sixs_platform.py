"""``sixs_availability`` 的兼容导入入口。

桌面层实际的平台判断逻辑在 :mod:`rs_agent.desktop.sixs_availability`；
保留本模块名，方便窗口、测试或外部集成按「6S 平台」语义导入。
"""

from __future__ import annotations

from rs_agent.desktop.sixs_availability import (
    SUPPORTED_MACHINES,
    SUPPORTED_SYSTEM,
    UNAVAILABLE_MESSAGE,
    UNAVAILABLE_PHRASE,
    SixsAvailability,
    SixsUnavailableError,
    check_sixs_availability,
    default_bundled_path,
    ensure_sixs_available,
    is_sixs_available,
    sixs_status_text,
)

__all__ = [
    "SUPPORTED_MACHINES",
    "SUPPORTED_SYSTEM",
    "UNAVAILABLE_MESSAGE",
    "UNAVAILABLE_PHRASE",
    "SixsAvailability",
    "SixsUnavailableError",
    "check_sixs_availability",
    "default_bundled_path",
    "ensure_sixs_available",
    "is_sixs_available",
    "sixs_status_text",
]
