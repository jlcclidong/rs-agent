"""NDVI 桌面主路径的纯逻辑：角色推断、定标校验与任务内结果写入。

窗口层只负责收集用户选择；真正的定标、网格对齐和 NDVI 计算由
:mod:`rs_agent.desktop.compute_worker` 在 QThread 中调用本模块完成。本模块
不依赖 Qt，测试可以直接调用。
"""

from __future__ import annotations

import json
import math
import os
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from rs_agent.desktop.alignment import (
    ALIGN_NIR_TO_RED,
    ALIGN_RED_TO_NIR,
    ALIGN_DIRECTIONS,
    AlignmentRequest,
    AlignmentResult,
    align_raster,
    unique_path,
)
from rs_agent.desktop.grid_preflight import GridPreflight, compare_grids
from rs_agent.desktop.raster_metadata import RasterMetadata, read_raster_metadata
from rs_agent.desktop.tasks import Layer
from rs_agent.tools.indices import compute_ndvi
from rs_agent.tools.radiometry import radiometric_calibration

ROLE_INPUT = "input"
ROLE_RED = "red"
ROLE_NIR = "nir"
ROLE_GREEN = "green"
ROLE_BLUE = "blue"
ROLE_DEM = "dem"
ROLE_REFERENCE = "reference"
ROLE_BASELINE = "baseline"
ROLE_RESULT = "result"
ROLE_LABELS = {
    ROLE_INPUT: "未指定",
    ROLE_RED: "红光",
    ROLE_NIR: "近红外",
    ROLE_GREEN: "绿光",
    ROLE_BLUE: "蓝光",
    ROLE_DEM: "DEM",
    ROLE_REFERENCE: "参考影像",
    ROLE_BASELINE: "基准影像",
    ROLE_RESULT: "结果",
}
ASSIGNABLE_ROLES = (
    ROLE_INPUT,
    ROLE_RED,
    ROLE_NIR,
    ROLE_GREEN,
    ROLE_BLUE,
    ROLE_DEM,
    ROLE_REFERENCE,
    ROLE_BASELINE,
)
# 带波段含义的角色；界面芯片在这些角色后显示波段号。
BAND_ROLES = {ROLE_RED, ROLE_NIR, ROLE_GREEN, ROLE_BLUE}

CALIBRATION_AUTO = "auto"
CALIBRATION_CALIBRATE = "calibrate"
CALIBRATION_CONFIRMED = "confirmed"
CALIBRATION_NONE = "none"
CALIBRATION_MODES = (
    CALIBRATION_AUTO,
    CALIBRATION_CALIBRATE,
    CALIBRATION_CONFIRMED,
    CALIBRATION_NONE,
)

_RED_PATTERN = re.compile(
    r"(?<![a-z0-9])(?:red|b0?4|band[ _-]?0?4)(?![a-z0-9])|红光", re.IGNORECASE
)
_NIR_PATTERN = re.compile(
    r"(?<![a-z0-9])(?:nir|b0?8|b8a|band[ _-]?0?8|near[ _-]?infrared)"
    r"(?![a-z0-9])|近红外",
    re.IGNORECASE,
)


class NdviWorkflowError(ValueError):
    """NDVI 主路径无法继续时抛出的可捕获错误。"""


class CalibrationRequiredError(NdviWorkflowError):
    """整数 DN 在未定标且未显式确认时不能被当作反射率计算。"""


class GridMismatchError(NdviWorkflowError):
    """两幅输入网格不一致，且用户尚未确认重采样方向。"""


@dataclass(frozen=True)
class BandSelection:
    """一个带角色含义的波段选择。"""

    path: str
    band: int = 1
    display_name: str = ""

    def __post_init__(self) -> None:
        if not str(self.path).strip():
            raise ValueError("波段选择的文件路径不能为空")
        if int(self.band) < 1:
            raise ValueError(f"波段号从 1 开始，收到 {self.band}")

    @property
    def name(self) -> str:
        """优先显示调用方给的名称，没有时使用文件名。"""
        return self.display_name.strip() or Path(self.path).name

    def describe(self) -> str:
        """例如「红光.tif · B1」。"""
        return f"{self.name} · B{self.band}"


@dataclass(frozen=True)
class InferredNdviSelection:
    """根据文件名、图层角色和波段描述推断出的默认角色。"""

    red: BandSelection | None
    nir: BandSelection | None
    notes: tuple[str, ...] = ()

    @property
    def complete(self) -> bool:
        """红光与近红外都已推断出来。"""
        return self.red is not None and self.nir is not None


@dataclass(frozen=True)
class NdviInputInspection:
    """只读文件头得到的输入检查结果。"""

    red: BandSelection
    nir: BandSelection
    red_metadata: RasterMetadata
    nir_metadata: RasterMetadata
    red_integer: bool
    nir_integer: bool
    grid: GridPreflight

    @property
    def integer(self) -> bool:
        """任一输入是否为整数存储。"""
        return self.red_integer or self.nir_integer

    @property
    def dtype_text(self) -> str:
        """用中文说明输入数据类型和是否需要定标。"""
        parts = [
            f"红光 {self.red_metadata.band_dtypes[self.red.band - 1]}",
            f"近红外 {self.nir_metadata.band_dtypes[self.nir.band - 1]}",
        ]
        suffix = "；整数 DN 不能直接当反射率" if self.integer else "；可直接按反射率计算"
        return "，".join(parts) + suffix


@dataclass(frozen=True)
class NdviJob:
    """一次 NDVI 桌面计算请求。"""

    results_dir: str | Path
    red: BandSelection
    nir: BandSelection
    reports_dir: str | Path | None = None
    calibration_mode: str = CALIBRATION_AUTO
    gain: float = 1.0
    offset: float = 0.0
    alignment_direction: str | None = None
    resampling: str = "bilinear"
    output_name: str = "NDVI"

    def __post_init__(self) -> None:
        if self.calibration_mode not in CALIBRATION_MODES:
            raise ValueError(f"不支持的定标模式：{self.calibration_mode}")
        if self.alignment_direction is not None and self.alignment_direction not in ALIGN_DIRECTIONS:
            raise ValueError(f"不支持的对齐方向：{self.alignment_direction}")
        if not math.isfinite(self.gain) or not math.isfinite(self.offset):
            raise ValueError("增益和偏移必须是有限数")


@dataclass(frozen=True)
class NdviRunResult:
    """一次 NDVI 运行的结果和「这次用了什么」记录。"""

    output_path: str
    red_original: BandSelection
    nir_original: BandSelection
    red_used: BandSelection
    nir_used: BandSelection
    grid_consistent: bool
    alignment: AlignmentResult | None
    calibration_mode: str
    calibrated: tuple[str, ...]
    gain: float
    offset: float
    input_integer: bool
    report_path: str | None
    summary_lines: tuple[str, ...]

    def provenance_text(self) -> str:
        """返回可展开展示的多行说明。"""
        return "\n".join(self.summary_lines)

    def to_dict(self) -> dict[str, Any]:
        """转换成便于测试和写报告的普通字典。"""
        return {
            "output_path": self.output_path,
            "red_original": {
                "path": self.red_original.path,
                "band": self.red_original.band,
                "display_name": self.red_original.name,
            },
            "nir_original": {
                "path": self.nir_original.path,
                "band": self.nir_original.band,
                "display_name": self.nir_original.name,
            },
            "red_used": {
                "path": self.red_used.path,
                "band": self.red_used.band,
                "display_name": self.red_used.name,
            },
            "nir_used": {
                "path": self.nir_used.path,
                "band": self.nir_used.band,
                "display_name": self.nir_used.name,
            },
            "grid_consistent": self.grid_consistent,
            "alignment": None if self.alignment is None else self.alignment.to_dict(),
            "calibration_mode": self.calibration_mode,
            "calibrated": list(self.calibrated),
            "gain": self.gain,
            "offset": self.offset,
            "input_integer": self.input_integer,
            "report_path": self.report_path,
            "summary_lines": list(self.summary_lines),
        }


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


def _band_integer(metadata: RasterMetadata, band: int) -> bool:
    if band < 1 or band > len(metadata.band_dtypes):
        raise ValueError(
            f"{metadata.path} 只有 {len(metadata.band_dtypes)} 个波段，"
            f"无法读取第 {band} 波段"
        )
    return metadata.band_dtypes[band - 1].lower().strip() in {
        "uint8",
        "uint16",
        "uint32",
        "uint64",
        "int8",
        "int16",
        "int32",
        "int64",
    }


def _role_from_text(*texts: str | None) -> str | None:
    """从文件名或波段描述里识别红光/近红外。"""
    combined = " ".join(text for text in texts if text)
    if not combined:
        return None
    if _RED_PATTERN.search(combined):
        return ROLE_RED
    if _NIR_PATTERN.search(combined):
        return ROLE_NIR
    return None


def infer_role_for_layer(layer: Layer, metadata: RasterMetadata | None) -> str | None:
    """为单波段图层推断红光/近红外角色；多波段图层交给波段选择。"""
    if layer.role in {ROLE_RED, ROLE_NIR}:
        return layer.role
    if metadata is not None and metadata.band_count > 1:
        return None
    descriptions = ""
    if metadata is not None:
        descriptions = " ".join(
            text for text in metadata.band_descriptions if text
        )
    return _role_from_text(layer.display_name, Path(layer.path).name, descriptions)


def _bands_from_descriptions(metadata: RasterMetadata) -> tuple[int | None, int | None]:
    """按波段描述找红光/近红外波段号。"""
    red_band: int | None = None
    nir_band: int | None = None
    for index, description in enumerate(metadata.band_descriptions, start=1):
        if not description:
            continue
        role = _role_from_text(description)
        if role == ROLE_RED and red_band is None:
            red_band = index
        elif role == ROLE_NIR and nir_band is None:
            nir_band = index
    return red_band, nir_band


def _band_for_role(metadata: RasterMetadata, role: str) -> tuple[int, str | None]:
    """推断多波段文件里的红光/近红外波段号，并给出假设说明。"""
    red_band, nir_band = _bands_from_descriptions(metadata)
    chosen = red_band if role == ROLE_RED else nir_band
    if chosen is not None:
        return chosen, None
    if metadata.band_count >= 8:
        return (
            (4 if role == ROLE_RED else 8),
            "文件有 8 个以上波段且没有可识别的波段描述，"
            "暂按哨兵 2 号 B4（红光）/ B8（近红外）预填，请确认。",
        )
    fallback = 1 if role == ROLE_RED else 2
    if metadata.band_count < fallback:
        fallback = metadata.band_count
    return (
        fallback,
        "没有可识别的波段描述，暂按前两个波段预填红光/近红外，请确认实际波段顺序。",
    )


def infer_ndvi_selection(
    layers: Sequence[Layer],
    *,
    metadata_by_path: Mapping[str, RasterMetadata | None] | None = None,
) -> InferredNdviSelection:
    """根据已挂图层推断红光与近红外的默认选择。

    优先使用图层角色和波段描述；单波段文件再看文件名中的 red/nir 提示。
    推断只是预填，界面必须允许用户改；无法可靠判断时把假设写进 notes。
    """
    entries: list[tuple[Layer, RasterMetadata | None, str | None]] = []
    for layer in layers:
        metadata = _metadata_for(layer, metadata_by_path)
        entries.append((layer, metadata, infer_role_for_layer(layer, metadata)))

    notes: list[str] = []
    red_entry = next((item for item in entries if item[2] == ROLE_RED), None)
    nir_entry = next((item for item in entries if item[2] == ROLE_NIR), None)

    # 多波段文件：从描述或常见哨兵 2 号顺序推断红光/近红外波段。
    if red_entry is None or nir_entry is None:
        for layer, metadata, _role in entries:
            if metadata is None or metadata.band_count < 2:
                continue
            red_band, red_note = _band_for_role(metadata, ROLE_RED)
            nir_band, nir_note = _band_for_role(metadata, ROLE_NIR)
            if red_entry is None:
                red_entry = (
                    layer,
                    metadata,
                    ROLE_RED,
                )
            if nir_entry is None:
                nir_entry = (
                    layer,
                    metadata,
                    ROLE_NIR,
                )
            for note in (red_note, nir_note):
                if note and note not in notes:
                    notes.append(note)
            if red_entry is not None and nir_entry is not None:
                # 两个角色落在同一个多波段文件里。
                if red_entry[0].path == nir_entry[0].path:
                    return InferredNdviSelection(
                        red=BandSelection(
                            path=red_entry[0].path,
                            band=red_band,
                            display_name=red_entry[0].display_name,
                        ),
                        nir=BandSelection(
                            path=nir_entry[0].path,
                            band=nir_band,
                            display_name=nir_entry[0].display_name,
                        ),
                        notes=tuple(notes),
                    )
                break

    # 两个单波段图层但文件名没有 red/nir：按挂载顺序预填，并明确说明。
    if red_entry is None or nir_entry is None:
        unused = [
            item
            for item in entries
            if item[1] is not None and item[1].band_count == 1
            and item[0].path not in {
                red_entry[0].path if red_entry else "",
                nir_entry[0].path if nir_entry else "",
            }
        ]
        if red_entry is None and unused:
            red_entry = unused.pop(0)
            notes.append("未从文件名识别红光，暂按图层顺序预填，请确认。")
        if nir_entry is None and unused:
            nir_entry = unused.pop(0)
            notes.append("未从文件名识别近红外，暂按图层顺序预填，请确认。")

    red = None
    if red_entry is not None:
        band = 1
        if red_entry[1] is not None and red_entry[1].band_count > 1:
            band, _ = _band_for_role(red_entry[1], ROLE_RED)
        red = BandSelection(
            path=red_entry[0].path,
            band=band,
            display_name=red_entry[0].display_name,
        )
    nir = None
    if nir_entry is not None:
        band = 1
        if nir_entry[1] is not None and nir_entry[1].band_count > 1:
            band, _ = _band_for_role(nir_entry[1], ROLE_NIR)
        nir = BandSelection(
            path=nir_entry[0].path,
            band=band,
            display_name=nir_entry[0].display_name,
        )
    return InferredNdviSelection(red=red, nir=nir, notes=tuple(notes))


def inspect_ndvi_inputs(red: BandSelection, nir: BandSelection) -> NdviInputInspection:
    """只读元数据，检查波段号、数据类型和网格。"""
    red_metadata = read_raster_metadata(red.path)
    if red.path == nir.path:
        nir_metadata = red_metadata
    else:
        nir_metadata = read_raster_metadata(nir.path)
    red_integer = _band_integer(red_metadata, red.band)
    nir_integer = _band_integer(nir_metadata, nir.band)
    grid = compare_grids(red_metadata, nir_metadata)
    return NdviInputInspection(
        red=red,
        nir=nir,
        red_metadata=red_metadata,
        nir_metadata=nir_metadata,
        red_integer=red_integer,
        nir_integer=nir_integer,
        grid=grid,
    )


def _write_report(
    reports_dir: str | Path | None,
    payload: dict[str, Any],
    stamp: str,
) -> str | None:
    """在任务 reports/ 写一份简短运行记录，不覆盖已有文件。"""
    if reports_dir is None:
        return None
    target = unique_path(reports_dir, f"NDVI_{stamp}_这次用了什么", ".json")
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f".{target.name}.tmp")
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    temporary.write_text(text, encoding="utf-8")
    os.replace(temporary, target)
    return str(target.resolve())


def _stamp() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def execute_ndvi_job(job: NdviJob) -> NdviRunResult:
    """执行一次完整的 NDVI 桌面计算。

    顺序为：检查文件头 → 必要时先辐射定标 → 必要时按确认方向对齐 →
    调用 ``compute_ndvi`` 写出结果 → 在 reports/ 写运行记录。所有写出的
    文件都在任务结果目录中，且不会覆盖源文件。
    """
    inspection = inspect_ndvi_inputs(job.red, job.nir)
    red_metadata = inspection.red_metadata
    nir_metadata = inspection.nir_metadata
    red_integer = inspection.red_integer
    nir_integer = inspection.nir_integer

    if red_integer != nir_integer and job.calibration_mode != CALIBRATION_CALIBRATE:
        raise NdviWorkflowError(
            "红光与近红外的数据类型不同，不能共用同一组 scale/offset。"
            "请先用 radiometric_calibration 把整数 DN 定标为浮点反射率。"
        )
    if inspection.integer and job.calibration_mode in {CALIBRATION_AUTO, CALIBRATION_NONE}:
        raise CalibrationRequiredError(
            "输入是整数 DN，不能直接当反射率计算 NDVI。"
            "请先辐射定标，或显式选择高级确认并给出 scale/offset。"
        )
    if (
        job.calibration_mode == CALIBRATION_CONFIRMED
        and inspection.integer
        and not (red_integer and nir_integer)
    ):
        raise NdviWorkflowError(
            "高级确认要求红光与近红外使用同一组 scale/offset，"
            "当前只有一侧是整数 DN。请先统一为浮点反射率。"
        )

    if not inspection.grid.consistent and job.alignment_direction is None:
        raise GridMismatchError(
            inspection.grid.describe()
            + "\n请先选择把红光还是近红外重采样到对方网格，或先检查文件。"
        )

    stamp = _stamp()
    results_dir = Path(job.results_dir).expanduser()
    results_dir.mkdir(parents=True, exist_ok=True)

    red_used = job.red
    nir_used = job.nir
    calibrated: list[str] = []

    # 整数输入优先走 radiometric_calibration，得到 float32 反射率后再计算。
    if job.calibration_mode == CALIBRATION_CALIBRATE:
        if red_integer:
            calibrated_path = unique_path(
                results_dir, f"{Path(job.red.path).stem}_红光标定_{stamp}"
            )
            radiometric_calibration(
                job.red.path,
                str(calibrated_path),
                gain=job.gain,
                offset=job.offset,
                band=job.red.band,
            )
            red_used = BandSelection(
                path=str(calibrated_path),
                band=1,
                display_name=f"{job.red.name} · 定标",
            )
            calibrated.append(str(calibrated_path))
        if nir_integer:
            calibrated_path = unique_path(
                results_dir, f"{Path(job.nir.path).stem}_近红外定标_{stamp}"
            )
            radiometric_calibration(
                job.nir.path,
                str(calibrated_path),
                gain=job.gain,
                offset=job.offset,
                band=job.nir.band,
            )
            nir_used = BandSelection(
                path=str(calibrated_path),
                band=1,
                display_name=f"{job.nir.name} · 定标",
            )
            calibrated.append(str(calibrated_path))

    alignment: AlignmentResult | None = None
    if not inspection.grid.consistent:
        direction = job.alignment_direction or ALIGN_RED_TO_NIR
        if direction == ALIGN_RED_TO_NIR:
            request = AlignmentRequest(
                source_path=red_used.path,
                source_band=red_used.band,
                reference_path=nir_used.path,
                reference_band=nir_used.band,
                direction=direction,
                method=job.resampling,
            )
            target_path = unique_path(
                results_dir, f"{Path(red_used.path).stem}_对齐到近红外_{stamp}"
            )
        else:
            request = AlignmentRequest(
                source_path=nir_used.path,
                source_band=nir_used.band,
                reference_path=red_used.path,
                reference_band=red_used.band,
                direction=direction,
                method=job.resampling,
            )
            target_path = unique_path(
                results_dir, f"{Path(nir_used.path).stem}_对齐到红光_{stamp}"
            )
        alignment = align_raster(request, target_path)
        if direction == ALIGN_RED_TO_NIR:
            red_used = BandSelection(
                path=alignment.path,
                band=1,
                display_name=f"{job.red.name} · 已对齐",
            )
        else:
            nir_used = BandSelection(
                path=alignment.path,
                band=1,
                display_name=f"{job.nir.name} · 已对齐",
            )

    # 对齐后再做一次只读网格校验，避免把未对齐结果写出去。
    final_grid = compare_grids(red_used.path, nir_used.path)
    if not final_grid.consistent:
        raise GridMismatchError(
            "对齐后网格仍不一致，已停止计算：\n" + final_grid.describe()
        )

    output_path = unique_path(
        results_dir, f"{Path(job.red.path).stem}_{job.output_name}_{stamp}"
    )
    if job.calibration_mode == CALIBRATION_CONFIRMED and inspection.integer:
        scale, offset, confirmed = job.gain, job.offset, True
    else:
        scale, offset, confirmed = 1.0, 0.0, False
    compute_ndvi(
        red_used.path,
        nir_used.path,
        str(output_path),
        scale=scale,
        offset=offset,
        calibration_confirmed=confirmed,
        red_band=red_used.band,
        nir_band=nir_used.band,
    )

    lines = [
        f"红光：{job.red.describe()}",
        f"近红外：{job.nir.describe()}",
    ]
    if inspection.grid.consistent:
        lines.append("网格：一致，未重采样。")
    elif alignment is not None:
        lines.append(f"网格：不一致，{alignment.describe()}。")
    if job.calibration_mode == CALIBRATION_CALIBRATE and calibrated:
        lines.append(
            "定标：整数 DN 先用 radiometric_calibration 定标为 float32"
            f"（gain={job.gain:g}，offset={job.offset:g}），再计算 NDVI。"
        )
        for path in calibrated:
            lines.append(f"定标文件：{path}")
    elif job.calibration_mode == CALIBRATION_CONFIRMED and inspection.integer:
        lines.append(
            "定标：按高级选项显式确认，直接以 "
            f"scale={job.gain:g}、offset={job.offset:g} 计算 NDVI。"
        )
    else:
        lines.append("定标：输入为浮点反射率，scale=1、offset=0，不再定标。")
    lines.append(f"输出：{output_path}")

    payload = {
        "kind": "ndvi_desktop_run",
        "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "red_original": {
            "path": str(Path(job.red.path).resolve()),
            "band": job.red.band,
            "display_name": job.red.name,
        },
        "nir_original": {
            "path": str(Path(job.nir.path).resolve()),
            "band": job.nir.band,
            "display_name": job.nir.name,
        },
        "red_used": {"path": red_used.path, "band": red_used.band},
        "nir_used": {"path": nir_used.path, "band": nir_used.band},
        "grid_consistent": inspection.grid.consistent,
        "grid_difference": inspection.grid.difference.describe(),
        "alignment": None if alignment is None else alignment.to_dict(),
        "calibration": {
            "mode": job.calibration_mode,
            "gain": job.gain,
            "offset": job.offset,
            "input_integer": inspection.integer,
            "calibrated": list(calibrated),
        },
        "output_path": str(output_path.resolve()),
        "summary_lines": lines,
    }
    report_path = _write_report(job.reports_dir, payload, stamp)
    if report_path is not None:
        lines.append(f"报告：{report_path}")
        payload["report_path"] = report_path

    return NdviRunResult(
        output_path=str(output_path.resolve()),
        red_original=job.red,
        nir_original=job.nir,
        red_used=red_used,
        nir_used=nir_used,
        grid_consistent=inspection.grid.consistent,
        alignment=alignment,
        calibration_mode=job.calibration_mode,
        calibrated=tuple(calibrated),
        gain=job.gain,
        offset=job.offset,
        input_integer=inspection.integer,
        report_path=report_path,
        summary_lines=tuple(lines),
    )


def alignment_direction_label(direction: str | None) -> str:
    """返回对齐方向的中文标签，供界面下拉框使用。"""
    if direction == ALIGN_RED_TO_NIR:
        return "把红光重采样到近红外网格"
    if direction == ALIGN_NIR_TO_RED:
        return "把近红外重采样到红光网格"
    return "先检查文件（中止计算）"
