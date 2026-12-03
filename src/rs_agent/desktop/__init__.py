"""桌面工作站基础层。

本包只提供与界面无关的任务管理、图层注册和栅格元数据读取能力，
不包含窗口、对话界面或任何 GUI 框架依赖。
"""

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
    "RasterMetadata",
    "Task",
    "create_task",
    "list_layers",
    "open_task",
    "read_raster_metadata",
    "register_layer",
]
