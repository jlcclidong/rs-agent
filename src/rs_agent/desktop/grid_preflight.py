"""只看文件头的网格预检，以及给用户看的差异说明。

NDVI 需要红光与近红外逐像元对齐。这里只读取 ``read_raster_metadata`` 已经
提供的文件头信息（投影、仿射变换、行列数、分辨率），绝不为了比较而调用
``dataset.read()`` 或 ``read_band()``。网格不一致时，桌面层会询问把谁重采样
到谁的网格，不会修改 ``assert_same_grid`` 的严格行为。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from rs_agent.desktop.raster_metadata import RasterMetadata, read_raster_metadata


def _crs_key(metadata: RasterMetadata) -> str | None:
    """把 CRS 转成可稳定比较的 WKT；未定义时返回 None。"""
    return metadata.crs_wkt


def _projection_label(metadata: RasterMetadata) -> str:
    """用界面可读方式描述投影。"""
    if metadata.crs_epsg is not None:
        return f"EPSG:{metadata.crs_epsg}"
    if metadata.crs is not None:
        return "已定义（无 EPSG）"
    return "未定义"


def _resolution_label(metadata: RasterMetadata) -> str:
    unit = ""
    if metadata.crs is not None and metadata.crs.is_projected:
        unit = " m"
    elif metadata.crs is not None and metadata.crs.is_geographic:
        unit = "°"
    return f"{metadata.resolution[0]:.6g} × {metadata.resolution[1]:.6g}{unit}"


@dataclass(frozen=True)
class GridDifference:
    """一组网格差异，用中文列出给用户确认。"""

    projection: bool = False
    resolution: bool = False
    transform: bool = False
    size: bool = False
    messages: tuple[str, ...] = ()

    @property
    def consistent(self) -> bool:
        """没有任何差异时为 True。"""
        return not (self.projection or self.resolution or self.transform or self.size)

    def describe(self) -> str:
        """返回适合直接显示在界面或报告里的差异说明。"""
        if self.consistent:
            return "网格一致：投影、分辨率、范围与行列数都相同，可以直接逐像元计算。"
        return "网格不一致：\n" + "\n".join(f"· {line}" for line in self.messages)


@dataclass(frozen=True)
class GridPreflight:
    """两幅输入的网格比较结果。"""

    red: RasterMetadata
    nir: RasterMetadata
    difference: GridDifference

    @property
    def consistent(self) -> bool:
        """网格是否完全一致。"""
        return self.difference.consistent

    def describe(self) -> str:
        """返回中文预检说明。"""
        lines = [
            f"红光：{_projection_label(self.red)} · {_resolution_label(self.red)} · "
            f"{self.red.width} × {self.red.height} 像元",
            f"近红外：{_projection_label(self.nir)} · {_resolution_label(self.nir)} · "
            f"{self.nir.width} × {self.nir.height} 像元",
            self.difference.describe(),
        ]
        return "\n".join(lines)


def _load(metadata: RasterMetadata | str | Path) -> RasterMetadata:
    if isinstance(metadata, RasterMetadata):
        return metadata
    return read_raster_metadata(metadata)


def compare_grids(
    red: RasterMetadata | str | Path,
    nir: RasterMetadata | str | Path,
) -> GridPreflight:
    """只比较文件头，判断两幅输入是否在同一网格上。

    判定标准与 ``rs_agent.io.raster.assert_same_grid`` 保持一致：CRS、仿射
    变换和行列数必须完全相同。分辨率差异由仿射变换体现，但会单独说明，方便
    用户理解为什么要重采样。
    """
    red_meta = _load(red)
    nir_meta = _load(nir)
    messages: list[str] = []

    projection = _crs_key(red_meta) != _crs_key(nir_meta)
    if projection:
        messages.append(
            f"投影不同：红光 {_projection_label(red_meta)}，"
            f"近红外 {_projection_label(nir_meta)}"
        )

    resolution = red_meta.resolution != nir_meta.resolution
    if resolution:
        messages.append(
            f"分辨率不同：红光 {_resolution_label(red_meta)}，"
            f"近红外 {_resolution_label(nir_meta)}"
        )

    transform = red_meta.transform != nir_meta.transform
    if transform:
        messages.append(
            "范围或仿射变换不同：两幅影像的原点、像元方向或覆盖范围不完全一致"
        )

    size = (red_meta.width, red_meta.height) != (nir_meta.width, nir_meta.height)
    if size:
        messages.append(
            f"行列数不同：红光 {red_meta.width} × {red_meta.height}，"
            f"近红外 {nir_meta.width} × {nir_meta.height}"
        )

    return GridPreflight(
        red=red_meta,
        nir=nir_meta,
        difference=GridDifference(
            projection=projection,
            resolution=resolution,
            transform=transform,
            size=size,
            messages=tuple(messages),
        ),
    )
