"""列出已经抽出的遥感算法。"""

from __future__ import annotations

from rs_algorithms import describe


def list_algorithms() -> list[dict[str, str]]:
    """列出算法名称、状态和说明。

    status 为 ready 的项可以调用。status 为 external 的项仍依赖桌面程序里的
    整景读写、GDAL 正射或 OpenCV 匹配，不能从清单里直接运行。

    Returns:
        每项包含 name、status、source、summary。
    """
    return describe()
