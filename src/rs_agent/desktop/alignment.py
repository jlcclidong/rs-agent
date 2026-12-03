"""桌面层的显式网格对齐。

对齐只在用户确认方向后发生，并且总是写出新文件。这里使用已有的
``rasterio.warp.reproject``，不修改 ``assert_same_grid``，也不往
``rs_agent.tools`` 里新增工具。计算由后台 worker 调用，不在 GUI 主线程执行。
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.errors import RasterioError
from rasterio.warp import reproject

ALIGN_RED_TO_NIR = "red_to_nir"
ALIGN_NIR_TO_RED = "nir_to_red"
ALIGN_TO_REFERENCE = "to_reference"
ALIGN_DIRECTIONS = (ALIGN_RED_TO_NIR, ALIGN_NIR_TO_RED, ALIGN_TO_REFERENCE)

RESAMPLING_METHODS: dict[str, Resampling] = {
    "nearest": Resampling.nearest,
    "bilinear": Resampling.bilinear,
    "cubic": Resampling.cubic,
}
RESAMPLING_LABELS = {
    "nearest": "最近邻",
    "bilinear": "双线性",
    "cubic": "三次卷积",
}


def _now_iso() -> str:
    """返回带时区的 UTC 时间字符串。"""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def unique_path(directory: str | Path, stem: str, suffix: str = ".tif") -> Path:
    """在目录中生成不覆盖已有文件的新路径。"""
    folder = Path(directory).expanduser()
    folder.mkdir(parents=True, exist_ok=True)
    candidate = folder / f"{stem}{suffix}"
    index = 2
    while candidate.exists():
        candidate = folder / f"{stem}_{index}{suffix}"
        index += 1
    return candidate


@dataclass(frozen=True)
class AlignmentRequest:
    """把一幅单波段影像重采样到另一幅影像网格的请求。"""

    source_path: str
    source_band: int
    reference_path: str
    reference_band: int
    direction: str
    method: str = "bilinear"

    def __post_init__(self) -> None:
        if self.direction not in ALIGN_DIRECTIONS:
            raise ValueError(f"不支持的对齐方向：{self.direction}")
        if self.method not in RESAMPLING_METHODS:
            raise ValueError(f"不支持的重采样方法：{self.method}")

    @property
    def method_label(self) -> str:
        """重采样方法的中文名称。"""
        return RESAMPLING_LABELS[self.method]

    @property
    def direction_label(self) -> str:
        """对齐方向的中文说明。"""
        if self.direction == ALIGN_RED_TO_NIR:
            return "把红光重采样到近红外网格"
        if self.direction == ALIGN_NIR_TO_RED:
            return "把近红外重采样到红光网格"
        return "把输入重采样到参考网格"


@dataclass(frozen=True)
class AlignmentResult:
    """一次对齐写出的新文件及其来源记录。"""

    path: str
    metadata_path: str
    source_path: str
    source_band: int
    reference_path: str
    reference_band: int
    direction: str
    method: str
    target_width: int
    target_height: int
    target_transform: list[float]
    target_crs_epsg: int | None

    def to_dict(self) -> dict[str, Any]:
        """转换成便于写入任务报告的普通字典。"""
        return {
            "path": self.path,
            "metadata_path": self.metadata_path,
            "source_path": self.source_path,
            "source_band": self.source_band,
            "reference_path": self.reference_path,
            "reference_band": self.reference_band,
            "direction": self.direction,
            "direction_label": self.direction_label,
            "method": self.method,
            "method_label": RESAMPLING_LABELS[self.method],
            "target_width": self.target_width,
            "target_height": self.target_height,
            "target_transform": list(self.target_transform),
            "target_crs_epsg": self.target_crs_epsg,
        }

    @property
    def direction_label(self) -> str:
        """对齐方向的中文说明。"""
        if self.direction == ALIGN_RED_TO_NIR:
            return "把红光重采样到近红外网格"
        if self.direction == ALIGN_NIR_TO_RED:
            return "把近红外重采样到红光网格"
        return "把输入重采样到参考网格"

    @property
    def method_label(self) -> str:
        """重采样方法的中文名称。"""
        return RESAMPLING_LABELS[self.method]

    def describe(self) -> str:
        """给「这次用了什么」使用的一句话说明。"""
        return (
            f"{self.direction_label}（{self.method_label}），"
            f"目标网格 {self.target_width} × {self.target_height} 像元"
        )


def _write_sidecar(path: Path, payload: dict[str, Any]) -> None:
    """先写临时文件再替换，侧车记录不会只写一半。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    temporary.write_text(text, encoding="utf-8")
    os.replace(temporary, path)


def align_raster(request: AlignmentRequest, destination: str | Path) -> AlignmentResult:
    """把请求中的源波段重采样到参考网格，并写出新的单波段 GeoTIFF。

    源文件和参考文件都只读。目标已存在时拒绝覆盖；调用方应先用
    :func:`unique_path` 生成新文件名。侧车 JSON 记录来源路径、波段、
    对齐方向、目标网格和重采样方法。
    """
    source_path = Path(request.source_path).expanduser()
    reference_path = Path(request.reference_path).expanduser()
    target = Path(destination).expanduser()
    if target.resolve() == source_path.resolve():
        raise ValueError("对齐输出不能覆盖源文件，请选择新的结果文件")
    if target.resolve() == reference_path.resolve():
        raise ValueError("对齐输出不能覆盖参考文件，请选择新的结果文件")
    if target.exists():
        raise FileExistsError(f"对齐目标已存在，不会覆盖：{target}")

    try:
        with rasterio.open(source_path) as source_ds:
            if request.source_band < 1 or request.source_band > source_ds.count:
                raise ValueError(
                    f"{source_path} 只有 {source_ds.count} 个波段，"
                    f"无法读取第 {request.source_band} 波段"
                )
            source = source_ds.read(request.source_band)
            source_transform = source_ds.transform
            source_crs = source_ds.crs
            source_nodata = (
                None
                if source_ds.nodatavals[request.source_band - 1] is None
                else float(source_ds.nodatavals[request.source_band - 1])
            )
            source_dtype = np.dtype(source_ds.dtypes[request.source_band - 1])

        with rasterio.open(reference_path) as reference_ds:
            if request.reference_band < 1 or request.reference_band > reference_ds.count:
                raise ValueError(
                    f"{reference_path} 只有 {reference_ds.count} 个波段，"
                    f"无法读取第 {request.reference_band} 波段"
                )
            target_transform = reference_ds.transform
            target_crs = reference_ds.crs
            target_width = int(reference_ds.width)
            target_height = int(reference_ds.height)
            reference_nodata = (
                None
                if reference_ds.nodatavals[request.reference_band - 1] is None
                else float(reference_ds.nodatavals[request.reference_band - 1])
            )

        # 最近邻保留原数据类型；双线性/三次卷积会插值出小数，写成 float32。
        resampling = RESAMPLING_METHODS[request.method]
        output_dtype = source_dtype if request.method == "nearest" else np.dtype("float32")
        destination_array = np.empty(
            (target_height, target_width), dtype=output_dtype
        )
        destination_nodata = source_nodata if source_nodata is not None else reference_nodata
        if destination_nodata is None and output_dtype.kind == "f":
            # 没有声明 NoData 的浮点输出用 NaN 填满，避免插值范围外留下未初始化值。
            destination_nodata = float("nan")
        if destination_nodata is not None and not (
            isinstance(destination_nodata, float) and np.isnan(destination_nodata)
        ):
            destination_array.fill(destination_nodata)
        elif destination_nodata is not None:
            destination_array.fill(np.nan)
        else:
            destination_array.fill(0)

        reproject(
            source=source,
            destination=destination_array,
            src_transform=source_transform,
            src_crs=source_crs,
            src_nodata=source_nodata,
            dst_transform=target_transform,
            dst_crs=target_crs,
            dst_nodata=destination_nodata,
            resampling=resampling,
        )

        target.parent.mkdir(parents=True, exist_ok=True)
        profile: dict[str, Any] = {
            "driver": "GTiff",
            "height": target_height,
            "width": target_width,
            "count": 1,
            "dtype": destination_array.dtype.name,
            "crs": target_crs,
            "transform": target_transform,
        }
        if destination_nodata is not None:
            profile["nodata"] = destination_nodata
        with rasterio.open(target, "w", **profile) as dataset:
            dataset.write(destination_array, 1)
            dataset.set_band_description(
                1,
                f"对齐自 {source_path.name} 第 {request.source_band} 波段",
            )
    except (RasterioError, OSError, ValueError, TypeError) as exc:
        if isinstance(exc, (FileExistsError, ValueError)):
            raise
        raise ValueError(f"无法对齐栅格：{source_path} → {target}（{exc}）") from exc

    metadata_path = target.with_name(f"{target.name}.meta.json")
    payload = {
        "kind": "grid_alignment",
        "created_at": _now_iso(),
        "source_path": str(source_path.resolve()),
        "source_band": request.source_band,
        "reference_path": str(reference_path.resolve()),
        "reference_band": request.reference_band,
        "direction": request.direction,
        "method": request.method,
        "target_path": str(target.resolve()),
        "target_grid": {
            "width": target_width,
            "height": target_height,
            "crs_wkt": None if target_crs is None else target_crs.to_wkt(),
            "crs_epsg": None if target_crs is None else target_crs.to_epsg(),
            "transform": list(target_transform)[:6],
        },
    }
    _write_sidecar(metadata_path, payload)
    return AlignmentResult(
        path=str(target.resolve()),
        metadata_path=str(metadata_path.resolve()),
        source_path=str(source_path.resolve()),
        source_band=request.source_band,
        reference_path=str(reference_path.resolve()),
        reference_band=request.reference_band,
        direction=request.direction,
        method=request.method,
        target_width=target_width,
        target_height=target_height,
        target_transform=list(target_transform)[:6],
        target_crs_epsg=None if target_crs is None else target_crs.to_epsg(),
    )
