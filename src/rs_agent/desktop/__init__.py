"""桌面工作站基础层。

本包默认导出的任务管理、图层注册、栅格元数据与快视图预览都不依赖 Qt，
因此在纯命令行环境里可以直接导入。窗口与主题位于独立子模块，只有安装
``desktop`` extra 并实际启动桌面入口时才需要 PySide6。
"""

from rs_agent.desktop.alignment import (
    ALIGN_NIR_TO_RED,
    ALIGN_RED_TO_NIR,
    AlignmentRequest,
    AlignmentResult,
    align_raster,
    unique_path,
)
from rs_agent.desktop.conversations import (
    Conversation,
    ConversationMessage,
    ConversationSummary,
    append_message,
    create_conversation,
    list_conversations,
    load_conversation,
)
from rs_agent.desktop.grid_preflight import (
    GridDifference,
    GridPreflight,
    compare_grids,
)
from rs_agent.desktop.ndvi_workflow import (
    BandSelection,
    CalibrationRequiredError,
    GridMismatchError,
    InferredNdviSelection,
    NdviInputInspection,
    NdviJob,
    NdviRunResult,
    NdviWorkflowError,
    execute_ndvi_job,
    infer_ndvi_selection,
    inspect_ndvi_inputs,
)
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
    update_layer_role,
)

__all__ = [
    "ALIGN_NIR_TO_RED",
    "ALIGN_RED_TO_NIR",
    "AlignmentRequest",
    "AlignmentResult",
    "BandSelection",
    "CalibrationRequiredError",
    "Conversation",
    "ConversationMessage",
    "ConversationSummary",
    "GridDifference",
    "GridMismatchError",
    "GridPreflight",
    "InferredNdviSelection",
    "Layer",
    "NdviInputInspection",
    "NdviJob",
    "NdviRunResult",
    "NdviWorkflowError",
    "Preview",
    "PreviewError",
    "RasterMetadata",
    "Task",
    "align_raster",
    "append_message",
    "build_preview",
    "compare_grids",
    "composition_options",
    "create_conversation",
    "create_task",
    "describe_bands",
    "execute_ndvi_job",
    "infer_ndvi_selection",
    "inspect_ndvi_inputs",
    "list_conversations",
    "list_layers",
    "load_conversation",
    "open_task",
    "read_raster_metadata",
    "register_layer",
    "unique_path",
    "update_layer_role",
    "write_preview_geotiff",
]
