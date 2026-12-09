"""桌面层的通用算法执行流程。

本模块把算法登记表中的指数、正射、配准和大气校正接到已有工具函数上。
它不依赖 Qt，所有可能耗时的处理由 :mod:`rs_agent.desktop.algorithm_worker`
在 QThread 中调用。NDVI 仍走原有的 :func:`execute_ndvi_job` 公开 API；
NDWI、EVI、SAVI 复用同一套「预检 → 定标 → 显式对齐 → 调用工具 → 写结果」
流程，但按各自公式与参数调用已有工具，不重写 NDVI。
"""

from __future__ import annotations

import json
import math
import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from rs_agent.desktop.alignment import (
    ALIGN_TO_REFERENCE,
    AlignmentRequest,
    AlignmentResult,
    align_raster,
    unique_path,
)
from rs_agent.desktop.algorithm_registry import (
    CATEGORY_INDEX,
    GRID_MUST_MATCH,
    AlgorithmSpec,
    get_algorithm,
)
from rs_agent.desktop.grid_preflight import compare_grids
from rs_agent.desktop.ndvi_workflow import (
    CALIBRATION_AUTO,
    CALIBRATION_CALIBRATE,
    CALIBRATION_CONFIRMED,
    CALIBRATION_MODES,
    ROLE_LABELS,
    BandSelection,
    CalibrationRequiredError,
    GridMismatchError,
    NdviJob,
    NdviRunResult,
    execute_ndvi_job,
)
from rs_agent.desktop.raster_metadata import RasterMetadata, read_raster_metadata
from rs_agent.tools.indices import compute_evi, compute_ndvi, compute_ndwi, compute_savi
from rs_agent.tools.radiometry import radiometric_calibration

INDEX_ALGORITHM_IDS = ("ndwi", "evi", "savi")
_INTEGER_DTYPES = {
    "uint8",
    "uint16",
    "uint32",
    "uint64",
    "int8",
    "int16",
    "int32",
    "int64",
}


class AlgorithmWorkflowError(ValueError):
    """通用桌面流程无法继续时抛出的可捕获错误。"""


class UnsupportedDesktopAlgorithm(AlgorithmWorkflowError):
    """算法已登记，但本阶段尚未提供完整桌面向导。"""


@dataclass(frozen=True)
class AlgorithmInputInspection:
    """多输入指数算法的只读预检结果。"""

    algorithm_id: str
    selections: Mapping[str, BandSelection]
    metadatas: Mapping[str, RasterMetadata]
    integer_roles: tuple[str, ...]
    grid_consistent: bool
    grid_description: str

    @property
    def integer(self) -> bool:
        """是否有任一输入为整数存储。"""
        return bool(self.integer_roles)

    @property
    def dtype_text(self) -> str:
        """用中文说明各输入数据类型。"""
        parts: list[str] = []
        for role, selection in self.selections.items():
            metadata = self.metadatas[role]
            dtype = metadata.band_dtypes[selection.band - 1]
            parts.append(f"{ROLE_LABELS.get(role, role)} {dtype}")
        suffix = "；整数 DN 不能直接当反射率" if self.integer else "；可直接按反射率计算"
        return "，".join(parts) + suffix


@dataclass(frozen=True)
class IndexJob:
    """一次 NDWI / EVI / SAVI（以及可选 NDVI）桌面计算请求。"""

    algorithm_id: str
    results_dir: str | Path
    inputs: Mapping[str, BandSelection]
    reports_dir: str | Path | None = None
    calibration_mode: str = CALIBRATION_AUTO
    gain: float = 1.0
    offset: float = 0.0
    alignment_reference: str | None = None
    resampling: str = "bilinear"
    output_name: str = ""
    soil_l: float | None = None
    g: float = 2.5
    c1: float = 6.0
    c2: float = 7.5

    def __post_init__(self) -> None:
        if self.calibration_mode not in CALIBRATION_MODES:
            raise ValueError(f"不支持的定标模式：{self.calibration_mode}")
        if not math.isfinite(self.gain) or not math.isfinite(self.offset):
            raise ValueError("增益和偏移必须是有限数")
        if self.soil_l is not None and not math.isfinite(self.soil_l):
            raise ValueError("土壤调节系数 L 必须是有限数")
        object.__setattr__(self, "inputs", dict(self.inputs))


@dataclass(frozen=True)
class SceneJob:
    """一次正射、配准或大气校正桌面请求。"""

    algorithm_id: str
    results_dir: str | Path
    inputs: Mapping[str, str]
    reports_dir: str | Path | None = None
    options: Mapping[str, Any] = field(default_factory=dict)
    output_name: str = ""

    def __post_init__(self) -> None:
        object.__setattr__(self, "inputs", dict(self.inputs))
        object.__setattr__(self, "options", dict(self.options))


@dataclass(frozen=True)
class AlgorithmRunResult:
    """一次通用桌面算法的结果与「这次用了什么」记录。"""

    algorithm_id: str
    name: str
    output_path: str | None
    output_paths: tuple[str, ...]
    inputs: Mapping[str, Any]
    grid_consistent: bool
    grid_description: str
    calibration_mode: str
    calibrated: tuple[str, ...]
    gain: float
    offset: float
    report_path: str | None
    summary_lines: tuple[str, ...]
    payload: Mapping[str, Any] = field(default_factory=dict)

    @property
    def result_type(self) -> str:
        """结果类型：栅格或报告。"""
        return "raster" if self.output_paths else "report"

    def provenance_text(self) -> str:
        """返回可展开展示的多行说明。"""
        return "\n".join(self.summary_lines)

    def to_dict(self) -> dict[str, Any]:
        """转换成便于测试、报告和界面使用的普通字典。"""
        return {
            "algorithm_id": self.algorithm_id,
            "name": self.name,
            "output_path": self.output_path,
            "output_paths": list(self.output_paths),
            "inputs": dict(self.inputs),
            "grid_consistent": self.grid_consistent,
            "grid_description": self.grid_description,
            "calibration_mode": self.calibration_mode,
            "calibrated": list(self.calibrated),
            "gain": self.gain,
            "offset": self.offset,
            "report_path": self.report_path,
            "summary_lines": list(self.summary_lines),
            "payload": dict(self.payload),
        }


def _stamp() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _root(path: str | Path) -> Path:
    return Path(path).expanduser().resolve()


def _band_integer(metadata: RasterMetadata, band: int) -> bool:
    if band < 1 or band > len(metadata.band_dtypes):
        raise ValueError(
            f"{metadata.path} 只有 {len(metadata.band_dtypes)} 个波段，"
            f"无法读取第 {band} 波段"
        )
    return metadata.band_dtypes[band - 1].lower().strip() in _INTEGER_DTYPES


def _metadata_for_selection(
    selection: BandSelection,
    cache: dict[str, RasterMetadata],
) -> RasterMetadata:
    key = str(Path(selection.path).expanduser().resolve())
    if key not in cache:
        cache[key] = read_raster_metadata(selection.path)
    return cache[key]


def _selection_dict(selection: BandSelection) -> dict[str, Any]:
    return {
        "path": str(Path(selection.path).expanduser().resolve()),
        "band": selection.band,
        "display_name": selection.name,
    }


def inspect_index_inputs(
    algorithm_id: str,
    inputs: Mapping[str, BandSelection],
) -> AlgorithmInputInspection:
    """只读文件头，检查指数算法的角色、波段、数据类型与网格。"""
    spec = get_algorithm(algorithm_id)
    if spec.category != CATEGORY_INDEX:
        raise AlgorithmWorkflowError(f"{spec.name} 不是指数算法，不能做指数预检。")
    missing = [
        role.role_id
        for role in spec.required_roles
        if role.role_id not in inputs
    ]
    if missing:
        labels = "、".join(spec.role(item).label for item in missing)
        raise AlgorithmWorkflowError(f"缺少必需输入：{labels}。")
    ordered: dict[str, BandSelection] = {}
    for role in spec.roles:
        if role.role_id in inputs:
            ordered[role.role_id] = inputs[role.role_id]

    cache: dict[str, RasterMetadata] = {}
    metadatas: dict[str, RasterMetadata] = {}
    integer_roles: list[str] = []
    for role, selection in ordered.items():
        metadata = _metadata_for_selection(selection, cache)
        metadatas[role] = metadata
        if _band_integer(metadata, selection.band):
            integer_roles.append(role)

    if len(ordered) < 2:
        raise AlgorithmWorkflowError("指数计算至少需要两个带角色的输入。")
    reference_role = "nir" if "nir" in ordered else next(iter(ordered))
    reference = ordered[reference_role]
    reference_metadata = metadatas[reference_role]
    descriptions: list[str] = []
    consistent = True
    for role, selection in ordered.items():
        if role == reference_role:
            continue
        grid = compare_grids(reference_metadata, metadatas[role])
        if not grid.consistent:
            consistent = False
            descriptions.append(
                f"{ROLE_LABELS.get(role, role)}（{selection.name}）与参考网格不一致。"
            )
            descriptions.extend(grid.difference.messages)
    if consistent:
        grid_description = "网格一致：所有输入投影、分辨率、范围与行列数相同。"
    else:
        grid_description = (
            "网格不一致：\n"
            + "\n".join(f"· {line}" for line in descriptions)
            + "\n请先确认把其它输入重采样到参考网格，或先检查文件。"
        )
    return AlgorithmInputInspection(
        algorithm_id=algorithm_id,
        selections=ordered,
        metadatas=metadatas,
        integer_roles=tuple(integer_roles),
        grid_consistent=consistent,
        grid_description=grid_description,
    )


def _write_run_record(
    reports_dir: str | Path | None,
    payload: dict[str, Any],
    stem: str,
) -> str | None:
    """在任务 reports/ 写一份运行记录，不覆盖已有文件。"""
    if reports_dir is None:
        return None
    target = unique_path(reports_dir, stem, ".json")
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f".{target.name}.tmp")
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    temporary.write_text(text, encoding="utf-8")
    os.replace(temporary, target)
    return str(target.resolve())


def _calibration_mode_for(
    inspection: AlgorithmInputInspection,
    requested: str,
) -> tuple[str, bool]:
    """校验定标模式，返回实际模式与是否按确认参数直接计算。"""
    if not inspection.integer:
        if requested == CALIBRATION_CALIBRATE:
            return CALIBRATION_CALIBRATE, False
        return CALIBRATION_AUTO, False
    if requested in {CALIBRATION_AUTO, "none"}:
        raise CalibrationRequiredError(
            "输入包含整数 DN，不能直接当反射率计算指数。"
            "请先辐射定标，或显式选择高级确认并给出 scale/offset。"
        )
    all_integer = len(inspection.integer_roles) == len(inspection.selections)
    if not all_integer and requested == CALIBRATION_CONFIRMED:
        raise AlgorithmWorkflowError(
            "高级确认要求所有整数输入共用同一组 scale/offset；"
            "当前只有部分输入是整数 DN。请先统一为浮点反射率。"
        )
    return requested, requested == CALIBRATION_CONFIRMED


def execute_index_job(job: IndexJob) -> NdviRunResult | AlgorithmRunResult:
    """执行 NDWI、EVI、SAVI；NDVI 保持原有公开 API。"""
    spec = get_algorithm(job.algorithm_id)
    if spec.algorithm_id == "ndvi":
        direction = None
        if job.alignment_reference == "nir":
            direction = "red_to_nir"
        elif job.alignment_reference == "red":
            direction = "nir_to_red"
        return execute_ndvi_job(
            NdviJob(
                results_dir=job.results_dir,
                reports_dir=job.reports_dir,
                red=job.inputs["red"],
                nir=job.inputs["nir"],
                calibration_mode=job.calibration_mode,
                gain=job.gain,
                offset=job.offset,
                alignment_direction=direction,
                resampling=job.resampling,
                output_name=job.output_name or "NDVI",
            )
        )
    if spec.algorithm_id not in INDEX_ALGORITHM_IDS:
        raise AlgorithmWorkflowError(f"{spec.name} 不是本流程支持的指数算法。")

    inspection = inspect_index_inputs(job.algorithm_id, job.inputs)
    mode, confirmed = _calibration_mode_for(inspection, job.calibration_mode)
    if not inspection.grid_consistent and job.alignment_reference is None:
        raise GridMismatchError(
            inspection.grid_description
            + "\n请先选择把其它输入重采样到参考网格，或先检查文件。"
        )
    if job.alignment_reference is not None:
        if job.alignment_reference not in inspection.selections:
            raise AlgorithmWorkflowError("对齐参考角色不在当前输入中。")
        if inspection.grid_consistent and job.alignment_reference not in inspection.selections:
            raise AlgorithmWorkflowError("对齐参考角色不在当前输入中。")

    stamp = _stamp()
    results_dir = Path(job.results_dir).expanduser()
    results_dir.mkdir(parents=True, exist_ok=True)

    used: dict[str, BandSelection] = dict(inspection.selections)
    calibrated: list[str] = []

    if mode == CALIBRATION_CALIBRATE and inspection.integer:
        for role in inspection.integer_roles:
            selection = used[role]
            calibrated_path = unique_path(
                results_dir,
                f"{Path(selection.path).stem}_{ROLE_LABELS.get(role, role)}定标_{stamp}",
            )
            radiometric_calibration(
                selection.path,
                str(calibrated_path),
                gain=job.gain,
                offset=job.offset,
                band=selection.band,
            )
            used[role] = BandSelection(
                path=str(calibrated_path),
                band=1,
                display_name=f"{selection.name} · 定标",
            )
            calibrated.append(str(calibrated_path))

    alignments: list[AlignmentResult] = []
    if not inspection.grid_consistent and job.alignment_reference is not None:
        reference_role = job.alignment_reference
        reference_selection = used[reference_role]
        reference_metadata = read_raster_metadata(reference_selection.path)
        for role, selection in list(used.items()):
            if role == reference_role:
                continue
            current_metadata = read_raster_metadata(selection.path)
            if compare_grids(reference_metadata, current_metadata).consistent:
                continue
            target_path = unique_path(
                results_dir,
                f"{Path(selection.path).stem}_{ROLE_LABELS.get(role, role)}对齐_{stamp}",
            )
            request = AlignmentRequest(
                source_path=selection.path,
                source_band=selection.band,
                reference_path=reference_selection.path,
                reference_band=reference_selection.band,
                direction=ALIGN_TO_REFERENCE,
                method=job.resampling,
            )
            alignment = align_raster(request, target_path)
            alignments.append(alignment)
            used[role] = BandSelection(
                path=alignment.path,
                band=1,
                display_name=f"{selection.name} · 已对齐",
            )

    final_reference = used["nir"] if "nir" in used else next(iter(used.values()))
    final_metadata = read_raster_metadata(final_reference.path)
    for role, selection in used.items():
        final = compare_grids(final_metadata, selection.path)
        if not final.consistent:
            raise GridMismatchError(
                "对齐后网格仍不一致，已停止计算：\n" + final.describe()
            )

    output_name = job.output_name or spec.algorithm_id.upper()
    base_stem = Path(next(iter(used.values())).path).stem
    output_path = unique_path(results_dir, f"{base_stem}_{output_name}_{stamp}")
    scale = job.gain if confirmed else 1.0
    offset = job.offset if confirmed else 0.0
    bands = {role: selection.band for role, selection in used.items()}
    soil_l = job.soil_l
    if spec.algorithm_id == "ndwi":
        compute_ndwi(
            used["green"].path,
            used["nir"].path,
            str(output_path),
            scale=scale,
            offset=offset,
            calibration_confirmed=confirmed,
            green_band=bands["green"],
            nir_band=bands["nir"],
        )
    elif spec.algorithm_id == "evi":
        compute_evi(
            used["blue"].path,
            used["red"].path,
            used["nir"].path,
            str(output_path),
            scale=scale,
            offset=offset,
            calibration_confirmed=confirmed,
            g=job.g,
            c1=job.c1,
            c2=job.c2,
            soil_l=1.0 if soil_l is None else float(soil_l),
            blue_band=bands["blue"],
            red_band=bands["red"],
            nir_band=bands["nir"],
        )
    elif spec.algorithm_id == "savi":
        compute_savi(
            used["red"].path,
            used["nir"].path,
            str(output_path),
            soil_l=0.5 if soil_l is None else float(soil_l),
            scale=scale,
            offset=offset,
            calibration_confirmed=confirmed,
            red_band=bands["red"],
            nir_band=bands["nir"],
        )
    else:  # pragma: no cover - 上面的分支已经覆盖所有登记指数
        raise AlgorithmWorkflowError(f"未实现的指数算法：{spec.algorithm_id}")

    lines = [f"算法：{spec.name}"]
    for role, original in job.inputs.items():
        role_label = ROLE_LABELS.get(role, role)
        lines.append(f"{role_label}：{original.describe()}")
    if inspection.grid_consistent:
        lines.append("网格：一致，未重采样。")
    elif alignments:
        lines.append(
            "网格：不一致，"
            + "；".join(item.describe() for item in alignments)
            + "。"
        )
    if mode == CALIBRATION_CALIBRATE and calibrated:
        lines.append(
            "定标：整数 DN 先用 radiometric_calibration 定标为 float32"
            f"（gain={job.gain:g}，offset={job.offset:g}），再计算指数。"
        )
        for path in calibrated:
            lines.append(f"定标文件：{path}")
    elif confirmed and inspection.integer:
        lines.append(
            "定标：按高级选项显式确认，直接以 "
            f"scale={job.gain:g}、offset={job.offset:g} 计算。"
        )
    else:
        lines.append("定标：输入为浮点反射率，scale=1、offset=0，不再定标。")
    if spec.algorithm_id == "savi":
        lines.append(f"土壤调节系数 L：{0.5 if soil_l is None else soil_l:g}")
    if spec.algorithm_id == "evi":
        lines.append(
            f"EVI 参数：g={job.g:g}，c1={job.c1:g}，c2={job.c2:g}，"
            f"L={1.0 if soil_l is None else soil_l:g}"
        )
    lines.append(f"输出：{output_path}")

    payload: dict[str, Any] = {
        "kind": "index_desktop_run",
        "created_at": _now_iso(),
        "algorithm_id": spec.algorithm_id,
        "algorithm_name": spec.name,
        "inputs_original": {
            role: _selection_dict(selection)
            for role, selection in job.inputs.items()
        },
        "inputs_used": {
            role: _selection_dict(selection) for role, selection in used.items()
        },
        "grid_consistent": inspection.grid_consistent,
        "grid_description": inspection.grid_description,
        "alignment": [item.to_dict() for item in alignments],
        "calibration": {
            "mode": mode,
            "gain": job.gain,
            "offset": job.offset,
            "input_integer": inspection.integer,
            "calibrated": list(calibrated),
        },
        "output_path": str(output_path.resolve()),
        "summary_lines": lines,
    }
    if spec.algorithm_id in {"savi", "evi"}:
        payload["soil_l"] = 0.5 if soil_l is None else soil_l
    report_path = _write_run_record(
        job.reports_dir,
        payload,
        f"{spec.algorithm_id.upper()}_{stamp}_这次用了什么",
    )
    if report_path is not None:
        lines.append(f"报告：{report_path}")
        payload["report_path"] = report_path

    return AlgorithmRunResult(
        algorithm_id=spec.algorithm_id,
        name=spec.name,
        output_path=str(output_path.resolve()),
        output_paths=(str(output_path.resolve()),),
        inputs=payload["inputs_original"],
        grid_consistent=inspection.grid_consistent,
        grid_description=inspection.grid_description,
        calibration_mode=mode,
        calibrated=tuple(calibrated),
        gain=job.gain,
        offset=job.offset,
        report_path=report_path,
        summary_lines=tuple(lines),
        payload=payload,
    )


def _result_paths_from_scene(
    algorithm_id: str,
    returned: object,
    output_path: str | None,
) -> tuple[str, ...]:
    """从整景工具返回值中提取可登记的栅格路径。"""
    paths: list[str] = []
    if output_path is not None:
        paths.append(output_path)
    if isinstance(returned, Mapping):
        stacked = returned.get("stacked")
        if isinstance(stacked, str) and Path(stacked).is_file():
            paths.append(stacked)
        bands = returned.get("bands")
        if isinstance(bands, (list, tuple)):
            for item in bands:
                if isinstance(item, str) and Path(item).is_file():
                    paths.append(item)
    ordered: list[str] = []
    for item in paths:
        resolved = str(Path(item).expanduser().resolve())
        if resolved not in ordered:
            ordered.append(resolved)
    return tuple(ordered)


def _write_match_report(
    reports_dir: Path,
    spec: AlgorithmSpec,
    payload: Mapping[str, Any],
    stamp: str,
) -> str:
    """把配准匹配结果写成可读 Markdown 报告。"""
    target = unique_path(reports_dir, f"{spec.algorithm_id}_{stamp}_匹配结果", ".md")
    target.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        f"# {spec.name}",
        "",
        f"- 生成时间：{_now_iso()}",
        f"- 基准 / 待配准影像：`{payload.get('baseline')}`",
        f"- 参考影像：`{payload.get('reference')}`",
        "",
        "## 匹配统计",
        "",
    ]
    for key, value in payload.get("statistics", {}).items():
        lines.append(f"- {key}：{value}")
    lines.extend(["", "## 说明", "", "本报告只记录同名点匹配结果；如需改正地理参考并写出新栅格，请提供控制点 CSV 或 DEM 后重新运行配准。"])
    text = "\n".join(lines).strip() + "\n"
    temporary = target.with_name(f".{target.name}.tmp")
    temporary.write_text(text, encoding="utf-8")
    os.replace(temporary, target)
    return str(target.resolve())


def execute_scene_job(job: SceneJob) -> AlgorithmRunResult:
    """旧的正射 / 配准 / 大气校正整景流程已删除。

    产品只保留 NDVI、NDWI、EVI、SAVI；指数走 :func:`execute_index_job`。
    保留本函数只为让旧调用方得到明确中文错误，而不是导入失败。
    """
    spec = get_algorithm(job.algorithm_id) if job.algorithm_id in {
        "ndvi", "ndwi", "evi", "savi"
    } else None
    name = spec.name if spec is not None else job.algorithm_id
    raise UnsupportedDesktopAlgorithm(
        f"{name} 不属于保留的指数算法；当前只支持 NDVI、NDWI、EVI、SAVI。"
    )


def execute_algorithm_job(job: IndexJob | SceneJob) -> NdviRunResult | AlgorithmRunResult:
    """按请求类型分派到指数或整景流程；供后台 worker 调用。"""
    if isinstance(job, IndexJob):
        return execute_index_job(job)
    if isinstance(job, SceneJob):
        return execute_scene_job(job)
    raise TypeError(f"不支持的桌面算法请求：{type(job).__name__}")


def inspect_algorithm_inputs(
    algorithm_id: str,
    inputs: Mapping[str, BandSelection],
) -> AlgorithmInputInspection:
    """通用预检入口；当前多输入预检覆盖指数算法。"""
    return inspect_index_inputs(algorithm_id, inputs)


# 便于调用方使用的短别名。
execute_algorithm = execute_algorithm_job
execute_index = execute_index_job
execute_scene = execute_scene_job
