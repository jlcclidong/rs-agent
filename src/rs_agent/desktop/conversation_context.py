"""把当前任务的已挂图层和可用工具整理成对话上下文。

上下文只包含路径、显示名、角色和基础元数据，不包含任何界面状态、请求参数或密钥。
主窗口在发送用户请求时调用本模块，把结果作为本轮消息前缀；历史文件中仍只保存用户
原始输入和助手可见回复。
"""

from __future__ import annotations

import functools
from collections.abc import Mapping, Sequence
from pathlib import Path

from rs_agent.desktop.raster_metadata import RasterMetadata, read_raster_metadata
from rs_agent.desktop.tasks import Layer, Task


@functools.lru_cache(maxsize=1)
def registered_tool_names() -> tuple[str, ...]:
    """列出智能体已注册的工具名；不发起任何模型请求。"""
    from rs_agent.agent import create_agent, tool_names

    return tuple(tool_names(create_agent()))


def _metadata_for(
    layer: Layer,
    metadata_by_path: Mapping[str, RasterMetadata | None] | None,
) -> RasterMetadata | None:
    if metadata_by_path is not None:
        for key in (layer.path, str(Path(layer.path))):
            if key in metadata_by_path:
                return metadata_by_path[key]
    try:
        return read_raster_metadata(layer.path)
    except ValueError:
        return None


def _projection_text(metadata: RasterMetadata) -> str:
    epsg = metadata.crs_epsg
    if epsg is not None:
        return f"EPSG:{epsg}"
    return "未定义" if metadata.crs is None else "已定义（无 EPSG）"


def _metadata_text(metadata: RasterMetadata | None) -> str:
    if metadata is None:
        return "元数据不可读（文件缺失或不是栅格）"
    dtype = metadata.dtype
    if dtype == "mixed":
        dtype = " / ".join(dict.fromkeys(metadata.band_dtypes))
    nodata = "未设置" if metadata.nodata is None else f"{metadata.nodata:g}"
    return (
        f"{metadata.width} × {metadata.height} 像元 · "
        f"波段 {metadata.band_count} · {dtype} · "
        f"投影 {_projection_text(metadata)} · NoData {nodata}"
    )


def _tool_names(tool_names: Sequence[str] | None) -> tuple[str, ...]:
    if tool_names is not None:
        return tuple(str(name) for name in tool_names)
    return registered_tool_names()


def build_agent_context(
    task: Task,
    layers: Sequence[Layer],
    *,
    metadata_by_path: Mapping[str, RasterMetadata | None] | None = None,
    tool_names: Sequence[str] | None = None,
) -> str:
    """生成注入给智能体的任务、图层与工具目录文本。"""
    names = _tool_names(tool_names)
    lines = [
        "以下是 rs-agent 桌面工作站提供的当前上下文，请以它为可用文件清单。",
        f"当前任务：{task.name}",
        f"任务目录：{task.root}",
        "",
        "已挂上的文件：",
    ]
    if not layers:
        lines.append("- 暂无。请先请用户在桌面中打开 GeoTIFF 或登记文件。")
    else:
        for layer in layers:
            metadata = _metadata_for(layer, metadata_by_path)
            lines.append(f"- {layer.display_name}（角色：{layer.role}）")
            lines.append(f"  路径：{layer.path}")
            lines.append(f"  元数据：{_metadata_text(metadata)}")
    lines.extend(
        [
            "",
            "可以对这些文件做什么：",
            "桌面 NDVI 主路径：为已挂图层指定红光/近红外角色，或在一个多波段文件里选择红光与近红外波段；",
            "先按文件头预检网格，不一致时由用户确认重采样方向或先检查文件；",
            "整数影像先引导辐射定标，再计算 NDVI 并另存到任务 results/ 下的新图层。",
            "也可以按文件路径调用下列已注册工具，读取或写出 GeoTIFF：",
            "  " + "、".join(names),
            "涉及 NDVI、NDWI、EVI、SAVI 时，整数影像必须先确认辐射定标；",
            "缺少输入文件、波段号、输出路径或定标参数时，先向用户询问，不要猜测。",
            "工具失败时如实说明原因并给出下一步建议，不要编造栅格结果。",
        ]
    )
    return "\n".join(lines).strip()


def capability_text(
    layers: Sequence[Layer],
    *,
    tool_names: Sequence[str] | None = None,
) -> str:
    """生成右侧面板的简短能力说明，突出桌面 NDVI 主路径。"""
    names = _tool_names(tool_names)
    if layers:
        prefix = f"当前任务已挂上 {len(layers)} 个文件。"
    else:
        prefix = "当前任务还没有挂上文件。"
    preview_names = "、".join(names[:6])
    if len(names) > 6:
        preview_names += " 等"
    return (
        f"{prefix}NDVI 主路径：为已挂图层指定红光与近红外角色，"
        "或在一个多波段文件里选择红光/近红外波段；先做网格预检，"
        "不一致时由你确认重采样方向或先检查文件；整数影像先辐射定标，"
        "再计算 NDVI 并另存为任务 results/ 下的新图层。"
        f"对话中另有 {len(names)} 个已注册工具可调用（{preview_names}）。"
    )
