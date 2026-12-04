"""可复用的服务层。

服务层把文件 I/O、元数据解析和算法内核组合成稳定的入口；它不导入
``pydantic_ai`` 或 ``rs_agent.agent``，因此可以独立测试和调用。
"""

from rs_agent.services.indices import (
    BandInput,
    IndexResult,
    IndexService,
    NeedsInput,
    NeedsInputError,
    SceneMetadata,
)

__all__ = [
    "BandInput",
    "IndexResult",
    "IndexService",
    "NeedsInput",
    "NeedsInputError",
    "SceneMetadata",
]
