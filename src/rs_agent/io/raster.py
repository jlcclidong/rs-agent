"""用 rasterio 读写 GeoTIFF。

本模块只搬运数组和地理参考，不计算指数，也不启动 GeoDa 或 geoda_index_cli。
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import rasterio
from rasterio.crs import CRS
from rasterio.errors import RasterioIOError
from rasterio.transform import Affine
from rasterio.windows import Window
from rasterio.windows import transform as window_transform

# 与抽出的辐射定标、指数块写出的哨兵一致。
DEFAULT_NODATA = -9999.0


@dataclass(frozen=True)
class RasterHeader:
    """只读文件头，不读取像元。

    ``band_scales`` / ``band_offsets`` 直接来自 GeoTIFF 的 scale/offset
    元数据；未写入时 rasterio 会返回 1.0 / 0.0，调用方需要把这一对默认值
    当作“没有标签”，而不是把整数 DN 当成反射率。
    """

    path: str
    width: int
    height: int
    count: int
    dtypes: tuple[str, ...]
    crs: CRS | None
    transform: Affine
    nodata: float | None
    band_nodata: tuple[float | None, ...]
    band_scales: tuple[float, ...]
    band_offsets: tuple[float, ...]
    band_descriptions: tuple[str | None, ...]
    tags: tuple[tuple[str, str], ...]
    band_tags: tuple[tuple[tuple[str, str], ...], ...]


@dataclass(frozen=True)
class RasterBand:
    """一个波段的像元和它所在文件的地理参考。"""

    values: np.ndarray
    transform: Affine
    crs: CRS | None
    nodata: float | None
    path: str
    band: int

    @property
    def height(self) -> int:
        return int(self.values.shape[0])

    @property
    def width(self) -> int:
        return int(self.values.shape[1])

    @property
    def dtype(self) -> np.dtype:
        return self.values.dtype

    def flat_floats(self) -> list[float]:
        return [float(value) for value in self.values.reshape(-1).tolist()]


def is_integer_raster(band: RasterBand) -> bool:
    """整数存储的影像在算指数前要先确认辐射定标。布尔掩膜不算。"""
    return band.dtype.kind in {"i", "u"}


def _open(path: str):
    try:
        return rasterio.open(path)
    except RasterioIOError as exc:
        raise ValueError(f"无法打开栅格：{path}") from exc


def read_raster_header(path: str) -> RasterHeader:
    """读取文件头、波段描述、scale/offset 和标签，不读取像元。"""
    with _open(path) as dataset:
        band_nodata = tuple(
            None if value is None else float(value) for value in dataset.nodatavals
        )
        descriptions = tuple(
            None if item is None else str(item) for item in dataset.descriptions
        )
        tags = tuple(sorted((str(key), str(value)) for key, value in dataset.tags().items()))
        band_tags = tuple(
            tuple(sorted((str(key), str(value)) for key, value in dataset.tags(index).items()))
            for index in range(1, int(dataset.count) + 1)
        )
        return RasterHeader(
            path=str(path),
            width=int(dataset.width),
            height=int(dataset.height),
            count=int(dataset.count),
            dtypes=tuple(str(item) for item in dataset.dtypes),
            crs=dataset.crs,
            transform=dataset.transform,
            nodata=None if dataset.nodata is None else float(dataset.nodata),
            band_nodata=band_nodata,
            band_scales=tuple(float(item) for item in dataset.scales),
            band_offsets=tuple(float(item) for item in dataset.offsets),
            band_descriptions=descriptions,
            tags=tags,
            band_tags=band_tags,
        )


def read_band_window(path: str, band: int, window: Window) -> np.ndarray:
    """按窗口读取一个波段；窗口可以越界，越界部分填 NoData 或 0。"""
    if band < 1:
        raise ValueError(f"波段号从 1 开始，收到 {band}")
    with _open(path) as dataset:
        if band > dataset.count:
            raise ValueError(f"{path} 只有 {dataset.count} 个波段，无法读取第 {band} 波段")
        fill = dataset.nodata if dataset.nodata is not None else 0
        return dataset.read(band, window=window, boundless=True, fill_value=fill)


def read_band(path: str, band: int = 1) -> RasterBand:
    """按 1 起始的波段号读取一整幅波段，保留 NoData 原值。"""
    if band < 1:
        raise ValueError(f"波段号从 1 开始，收到 {band}")
    with _open(path) as dataset:
        if band > dataset.count:
            raise ValueError(f"{path} 只有 {dataset.count} 个波段，无法读取第 {band} 波段")
        nodata = None if dataset.nodata is None else float(dataset.nodata)
        return RasterBand(
            values=dataset.read(band),
            transform=dataset.transform,
            crs=dataset.crs,
            nodata=nodata,
            path=str(path),
            band=band,
        )


def read_stack(path: str) -> list[RasterBand]:
    """按波段顺序读出文件中的每一个波段。"""
    with _open(path) as dataset:
        count = dataset.count
    return [read_band(path, index) for index in range(1, count + 1)]


def _crs_wkt(crs: CRS | None) -> str:
    if crs is None:
        return ""
    return crs.to_wkt()


def assert_same_grid(*bands: RasterBand) -> None:
    """要求行列、仿射变换和坐标系一致。不一致时不偷偷重投影。"""
    if len(bands) < 2:
        return
    first = bands[0]
    for other in bands[1:]:
        if other.values.shape != first.values.shape:
            raise ValueError(
                f"栅格行列数不一致：{first.path} 是 {first.height}×{first.width}，"
                f"{other.path} 是 {other.height}×{other.width}"
            )
        if other.transform != first.transform:
            raise ValueError(
                f"栅格仿射变换不一致：{first.path} 与 {other.path}。"
                "这些工具不在计算前重投影，请先把影像配到同一网格。"
            )
        if _crs_wkt(other.crs) != _crs_wkt(first.crs):
            raise ValueError(f"栅格坐标系不一致：{first.path} 与 {other.path}")


def shared_nodata(bands: list[RasterBand]) -> float:
    """取共同的 NoData。文件没写 NoData 时返回 NaN，表示只屏蔽非有限值。"""
    if not bands:
        raise ValueError("没有可读取的波段")
    sentinels = [float("nan") if band.nodata is None else float(band.nodata) for band in bands]
    first = sentinels[0]
    for other in sentinels[1:]:
        both_missing = math.isnan(first) and math.isnan(other)
        if both_missing:
            continue
        if other != first:
            raise ValueError("参与同一次计算的波段 NoData 必须相同。")
    return first


def require_calibration(bands: list[RasterBand], calibration_confirmed: bool) -> None:
    """整数影像在计算指数前必须由调用方确认已经考虑辐射定标。"""
    integer = [band for band in bands if is_integer_raster(band)]
    if not integer or calibration_confirmed:
        return
    detail = "；".join(
        f"{band.path} 第 {band.band} 波段（{band.dtype}）" for band in integer
    )
    raise ValueError(
        "整数影像在计算指数前必须确认辐射定标。"
        f"尚未确认的输入：{detail}。"
        "请先调用 radiometric_calibration 写出反射率，"
        "或传入 calibration_confirmed=True，并给出 scale 与 offset。"
    )


def window_affine(transform: Affine, column: int, row: int, width: int, height: int) -> Affine:
    """像素窗口左上角对应的仿射变换。"""
    return window_transform(Window(column, row, width, height), transform)


def write_raster(
    path: str,
    array: np.ndarray,
    *,
    transform: Affine,
    crs: CRS | None,
    nodata: float | None,
    descriptions: list[str] | None = None,
) -> str:
    """把二维或三维数组写成 GeoTIFF。三维的轴顺序是（波段, 行, 列）。"""
    data = np.asarray(array)
    if data.ndim == 2:
        data = data[np.newaxis, ...]
    if data.ndim != 3:
        raise ValueError("写出的数组必须是二维或三维")
    count = int(data.shape[0])
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    profile: dict = {
        "driver": "GTiff",
        "height": int(data.shape[1]),
        "width": int(data.shape[2]),
        "count": count,
        "dtype": data.dtype,
        "crs": crs,
        "transform": transform,
    }
    if nodata is not None:
        profile["nodata"] = nodata
    with rasterio.open(destination, "w", **profile) as dataset:
        dataset.write(data)
        if descriptions:
            for index, text in enumerate(descriptions, start=1):
                if index > count:
                    break
                dataset.set_band_description(index, text)
    return str(destination)
