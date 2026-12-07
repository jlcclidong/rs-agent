"""把当前任务的已挂图层和可用工具整理成对话上下文。

上下文只包含路径、显示名、角色和基础元数据，不包含任何界面状态、请求参数或密钥。
主窗口在发送用户请求时调用本模块，把结果作为本轮消息前缀；历史文件中仍只保存用户
原始输入和助手可见回复。
"""

from __future__ import annotations

import functools
from collections.abc import Mapping, Sequence
from pathlib import Path

from rs_agent.desktop.algorithm_registry import (
    capability_text as _registry_capability_text,
    index_algorithms,
)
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
    selected_paths: Sequence[str] | None = None,
) -> str:
    """生成注入给智能体的任务、图层与工具目录文本。

    ``selected_paths`` 是用户本轮通过 ``@`` 明确选入的文件；它们会在上下文里
    单独列出，未选中的任务文件仍只作为可用文件目录出现。
    """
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

    if selected_paths:
        chosen = {str(Path(path).expanduser()) for path in selected_paths if str(path).strip()}
        selected_layers = [
            layer
            for layer in layers
            if str(Path(layer.path).expanduser()) in chosen
        ]
        lines.extend(["", "本轮 @ 选入的文件（请优先处理）："])
        if selected_layers:
            for layer in selected_layers:
                metadata = _metadata_for(layer, metadata_by_path)
                lines.append(f"- @{layer.display_name}（角色：{layer.role}）")
                lines.append(f"  路径：{layer.path}")
                lines.append(f"  元数据：{_metadata_text(metadata)}")
        else:
            for path in sorted(chosen):
                lines.append(f"- @{Path(path).name}")
                lines.append(f"  路径：{path}")
    lines.extend(
        [
            "",
            "可以对这些文件做什么：",
            "桌面指数主路径覆盖归一化植被指数（NDVI）、归一化水体指数（NDWI）、"
            "增强型植被指数（EVI）和土壤调节植被指数（SAVI）：为已挂图层指定红光、"
            "绿光、蓝光、近红外等角色，或在一个多波段文件里选择对应波段；",
            "先按文件头预检网格，不一致时由用户确认重采样方向或先检查文件；",
            "整数影像先引导辐射定标，再计算指数并另存到任务 results/ 下的新图层。",
        ]
    )
    scene_tools = {
        "orthorectify",
        "orthorectify_and_register",
        "match_reference_image",
        "refine_with_gcps",
        "atmospheric_correction_landsat8",
        "atmospheric_correction_sentinel2",
        "atmospheric_correction_gf",
        "apply_landsat8_atmosphere",
        "apply_reflectance_atmosphere",
        "atmospheric_landsat8_scene",
    }
    if scene_tools & set(names):
        lines.append("正射、配准与大气校正也通过桌面登记表启动，并在后台线程调用已有工具。")
    lines.append("也可以按文件路径调用下列已注册工具，读取或写出 GeoTIFF：")
    lines.append("  " + ("、".join(names) if names else "（本轮没有可调用的文件工具）"))
    lines.extend(
        [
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
    """生成右侧面板的中文能力说明。

    说明来自统一算法登记表，以用户能完成什么为主；工具名只作为末尾的
    可调用目录出现，不再让英文函数名占据侧栏主体。
    """
    return _registry_capability_text(
        layers,
        tool_names=None if tool_names is None else tuple(str(name) for name in tool_names),
    )


def index_algorithm_names() -> tuple[str, ...]:
    """返回侧栏与指数入口可选的指数算法中文名。"""
    return tuple(spec.name for spec in index_algorithms())
