"""桌面工作站基础层。

本包默认导出的任务管理、图层注册、栅格元数据与快视图预览都不依赖 Qt，
因此在纯命令行环境里可以直接导入。窗口与主题位于独立子模块，只有安装
``desktop`` extra 并实际启动桌面入口时才需要 PySide6。
"""

from rs_agent.desktop.preview import (
    Preview,
    PreviewError,
    build_preview,
    composition_options,
    describe_bands,
    write_preview_geotiff,
)
from rs_agent.desktop.raster_metadata import RasterMetadata, read_raster_metadata
from rs_agent.desktop.tasks import (
    Layer,
    Task,
    create_task,
    list_layers,
    open_task,
    register_layer,
)

__all__ = [
    "Layer",
    "Preview",
    "PreviewError",
    "RasterMetadata",
    "Task",
    "build_preview",
    "composition_options",
    "create_task",
    "describe_bands",
    "list_layers",
    "open_task",
    "read_raster_metadata",
    "register_layer",
    "write_preview_geotiff",
]
