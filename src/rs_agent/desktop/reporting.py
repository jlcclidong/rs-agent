"""任务报告生成。

报告是纯 Python 逻辑，不依赖 Qt、不读取影像像元、不请求模型。窗口只负责
触发本模块并把返回的 Markdown 交给内嵌预览或本机默认应用。报告写入当前
任务的 ``reports/``，文件名唯一，不覆盖已有文件。
"""

from __future__ import annotations

import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from rs_agent.desktop.alignment import unique_path
from rs_agent.desktop.ndvi_workflow import ROLE_LABELS
from rs_agent.desktop.raster_metadata import RasterMetadata, read_raster_metadata
from rs_agent.desktop.tasks import Layer, Task


@dataclass(frozen=True)
class ReportResult:
    """一份已经写入任务 reports/ 的报告。"""

    path: str
    title: str
    text: str
    created_at: str

    @property
    def content(self) -> str:
        """报告正文的短别名。"""
        return self.text

    def to_dict(self) -> dict[str, Any]:
        """转换成便于测试和界面读取的普通字典。"""
        return {
            "path": self.path,
            "title": self.title,
            "text": self.text,
            "created_at": self.created_at,
        }


# 便于调用方使用的别名。
TaskReport = ReportResult


def _stamp() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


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
    except (OSError, ValueError):
        return None


def _projection_text(metadata: RasterMetadata | None) -> str:
    if metadata is None:
        return "元数据不可读"
    if metadata.crs_epsg is not None:
        return f"EPSG:{metadata.crs_epsg}"
    return "未定义" if metadata.crs is None else "已定义（无 EPSG）"


def _role_label(role: str) -> str:
    return ROLE_LABELS.get(role, role or "未指定")


def _cell(text: object) -> str:
    """把表格单元格里的竖线和换行转义，保持 Markdown 可读。"""
    return str(text).replace("|", "\\|").replace("\n", "<br/>")


def _run_attr(run: object, name: str) -> Any:
    if run is None:
        return None
    if isinstance(run, Mapping):
        return run.get(name)
    return getattr(run, name, None)


def _run_summary_lines(run: object) -> list[str]:
    lines = _run_attr(run, "summary_lines") or ()
    if isinstance(lines, str):
        return [lines]
    return [str(line) for line in lines]


def _run_inputs_rows(run: object) -> list[tuple[str, str, str]]:
    """把最近一次运行的输入角色整理成（角色、文件与波段、路径）。"""
    rows: list[tuple[str, str, str]] = []
    payload_inputs = _run_attr(run, "inputs")
    if isinstance(payload_inputs, Mapping):
        for role, payload in payload_inputs.items():
            if isinstance(payload, Mapping):
                path = str(payload.get("path", ""))
                band = payload.get("band")
                label = str(payload.get("display_name") or Path(path).name)
                band_text = f" · B{band}" if band else ""
                rows.append((_role_label(str(role)), f"{label}{band_text}", path))
            else:
                rows.append((_role_label(str(role)), str(payload), str(payload)))
    if rows:
        return rows

    # NDVI 运行结果使用固定的 red/nir 字段，这里显式读取以保留角色与波段。
    for role, prefix in (("red", "red"), ("nir", "nir")):
        original = _run_attr(run, f"{prefix}_original")
        if original is not None:
            rows.append(
                (
                    _role_label(role),
                    f"{original.name} · B{original.band}",
                    original.path,
                )
            )
    if rows:
        return rows

    for attr_name, role in (
        ("red_original", "red"),
        ("nir_original", "nir"),
        ("inputs_original", ""),
    ):
        payload = _run_attr(run, attr_name)
        if isinstance(payload, Mapping):
            for key, item in payload.items():
                if isinstance(item, Mapping):
                    path = str(item.get("path", ""))
                    band = item.get("band")
                    label = str(item.get("display_name") or Path(path).name)
                    band_text = f" · B{band}" if band else ""
                    rows.append((_role_label(role or str(key)), f"{label}{band_text}", path))
    return rows


def _run_grid_text(run: object) -> str:
    if run is None:
        return ""
    consistent = _run_attr(run, "grid_consistent")
    alignment = _run_attr(run, "alignment")
    if isinstance(alignment, (list, tuple)) and alignment:
        parts = []
        for item in alignment:
            describe = getattr(item, "describe", None)
            if callable(describe):
                parts.append(str(describe()))
            elif isinstance(item, Mapping):
                parts.append(str(item.get("direction_label") or item.get("direction") or item))
        return "不一致，已按用户确认对齐：" + "；".join(parts)
    if alignment is not None:
        describe = getattr(alignment, "describe", None)
        if callable(describe):
            return "不一致，已按用户确认对齐：" + str(describe())
        if isinstance(alignment, Mapping):
            return "不一致，已按用户确认对齐：" + str(
                alignment.get("direction_label") or alignment.get("direction")
            )
    description = _run_attr(run, "grid_description")
    if description and not bool(consistent):
        return str(description)
    if consistent is True:
        return "一致，未重采样。"
    if consistent is False:
        return "不一致；未记录对齐参数。"
    return "本次报告未记录最近一次运行的网格预检。"


def _run_calibration_text(run: object) -> str:
    if run is None:
        return ""
    payload = _run_attr(run, "payload")
    calibration = payload.get("calibration") if isinstance(payload, Mapping) else None
    if calibration is None and isinstance(run, Mapping):
        calibration = run.get("calibration")
    if isinstance(calibration, Mapping):
        mode = calibration.get("mode", "")
        gain = calibration.get("gain")
        offset = calibration.get("offset")
        calibrated = calibration.get("calibrated") or ()
        parts = [f"模式：{mode or '未记录'}"]
        if gain is not None:
            parts.append(f"gain={gain}")
        if offset is not None:
            parts.append(f"offset={offset}")
        if calibrated:
            parts.append("定标文件：" + "、".join(str(item) for item in calibrated))
        return "；".join(parts)
    mode = _run_attr(run, "calibration_mode")
    if mode is None:
        return "本次报告未记录最近一次运行的定标参数。"
    gain = _run_attr(run, "gain")
    offset = _run_attr(run, "offset")
    calibrated = _run_attr(run, "calibrated") or ()
    parts = [f"模式：{mode}"]
    if gain is not None:
        parts.append(f"gain={gain}")
    if offset is not None:
        parts.append(f"offset={offset}")
    if calibrated:
        parts.append("定标文件：" + "、".join(str(item) for item in calibrated))
    return "；".join(parts)


def _run_output_text(run: object) -> str:
    if run is None:
        return ""
    output_paths = _run_attr(run, "output_paths") or ()
    if output_paths:
        return "\n".join(f"- `{path}`" for path in output_paths)
    output_path = _run_attr(run, "output_path")
    if output_path:
        return f"- `{output_path}`"
    report_path = _run_attr(run, "report_path")
    if report_path:
        return f"- 结果记录：`{report_path}`"
    return "本次运行没有产生栅格输出。"


def build_report_markdown(
    task: Task,
    layers: Sequence[Layer],
    *,
    metadata_by_path: Mapping[str, RasterMetadata | None] | None = None,
    last_run: object | None = None,
    created_at: str | None = None,
) -> str:
    """生成任务报告的 Markdown 文本。"""
    stamp = created_at or datetime.now().astimezone().isoformat(timespec="seconds")
    lines: list[str] = [
        "# rs-agent 任务报告",
        "",
        f"- 任务名称：{task.name}",
        f"- 任务标识：{task.task_id}",
        f"- 任务目录：`{task.root}`",
        f"- 生成时间：{stamp}",
        "",
        "## 输入与角色",
        "",
    ]
    if layers:
        lines.extend(
            [
                "| 显示名 | 角色 | 路径 | 类型 / 分辨率 | 投影 |",
                "| --- | --- | --- | --- | --- |",
            ]
        )
        for layer in layers:
            metadata = _metadata_for(layer, metadata_by_path)
            if metadata is None:
                detail = "元数据不可读"
            else:
                detail = (
                    f"{metadata.dtype} · {metadata.width} × {metadata.height} 像元 · "
                    f"{metadata.resolution[0]:.6g} × {metadata.resolution[1]:.6g}"
                )
            lines.append(
                "| "
                + " | ".join(
                    [
                        _cell(layer.display_name),
                        _cell(_role_label(layer.role)),
                        _cell(f"`{layer.path}`"),
                        _cell(detail),
                        _cell(_projection_text(metadata)),
                    ]
                )
                + " |"
            )
    else:
        lines.append("当前任务没有已登记图层。")

    lines.extend(["", "## 这次用了什么", ""])
    inputs = _run_inputs_rows(last_run)
    if inputs:
        lines.extend(
            [
                "| 角色 | 文件与波段 | 路径 |",
                "| --- | --- | --- |",
            ]
        )
        for role, description, path in inputs:
            lines.append(
                f"| {_cell(role)} | {_cell(description)} | {_cell(f'`{path}`')} |"
            )
    elif last_run is None:
        lines.append("尚未记录最近一次处理运行；以下按当前任务图层与元数据生成。")
    else:
        lines.append("最近一次运行没有记录输入角色。")

    grid_text = _run_grid_text(last_run)
    calibration_text = _run_calibration_text(last_run)
    lines.extend(
        [
            "",
            "## 网格",
            "",
            grid_text or "尚未运行需要网格预检的处理。",
            "",
            "## 定标",
            "",
            calibration_text or "尚未运行需要辐射定标的处理。",
            "",
            "## 输出",
            "",
        ]
    )
    output_text = _run_output_text(last_run)
    lines.append(output_text or "尚未记录处理输出。")

    summary_lines = _run_summary_lines(last_run)
    if summary_lines:
        lines.extend(["", "## 运行摘要", ""])
        lines.extend(f"- {line}" for line in summary_lines)

    lines.extend(
        [
            "",
            "## 说明",
            "",
            "- 报告由桌面工作站按当前任务写入 `reports/`，文件名为唯一名称，不覆盖历史报告。",
            "- 原始影像只读；指数、定标、对齐和整景结果均写入任务 `results/`。",
            "- 6S 相关结果依赖当前平台；不可用时会明确提示「当前平台不可用 / 需自备 6S」。",
            "",
        ]
    )
    return "\n".join(lines)


def generate_task_report(
    task: Task,
    layers: Sequence[Layer],
    *,
    metadata_by_path: Mapping[str, RasterMetadata | None] | None = None,
    last_run: object | None = None,
    reports_dir: str | Path | None = None,
) -> ReportResult:
    """生成并写入任务报告，返回路径和正文。

    Args:
        task: 当前任务。
        layers: 当前任务已登记图层。
        metadata_by_path: 窗口已读取的元数据缓存，避免重复打开文件头。
        last_run: 最近一次 NDVI 或通用算法运行结果；没有时仍生成图层与元数据报告。
        reports_dir: 覆盖报告目录，默认使用 ``task.reports_dir``。

    Returns:
        已写入的 Markdown 报告。
    """
    created_at = datetime.now().astimezone().isoformat(timespec="seconds")
    title = f"{task.name} · 任务报告"
    text = build_report_markdown(
        task,
        layers,
        metadata_by_path=metadata_by_path,
        last_run=last_run,
        created_at=created_at,
    )
    directory = Path(reports_dir).expanduser() if reports_dir else task.reports_dir
    target = unique_path(directory, f"任务报告_{_stamp()}", ".md")
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f".{target.name}.tmp")
    temporary.write_text(text, encoding="utf-8")
    os.replace(temporary, target)
    return ReportResult(
        path=str(target.resolve()),
        title=title,
        text=text,
        created_at=created_at,
    )


# 常见调用方使用的短别名。
write_task_report = generate_task_report
generate_report = generate_task_report
