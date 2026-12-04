"""只读栅格元数据。

本模块只通过 rasterio 读取文件头、仿射变换、坐标系和 NoData 等信息，
不调用 dataset.read()，因此不会把整幅像元加载进内存。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import rasterio
from rasterio.crs import CRS
from rasterio.errors import RasterioError
from rasterio.transform import Affine


@dataclass(frozen=True)
class RasterMetadata:
    """打开栅格后即可获得的常用元数据。"""

    path: str
    driver: str
    width: int
    height: int
    band_count: int
    dtype: str
    band_dtypes: tuple[str, ...]
    crs: CRS | None
    transform: Affine
    resolution: tuple[float, float]
    nodata: float | None
    band_nodata: tuple[float | None, ...]
    band_descriptions: tuple[str | None, ...]
    bounds: tuple[float, float, float, float]
    band_scales: tuple[float, ...] = ()
    band_offsets: tuple[float, ...] = ()
    tags: tuple[tuple[str, str], ...] = ()
    band_tags: tuple[tuple[tuple[str, str], ...], ...] = ()

    @property
    def crs_wkt(self) -> str | None:
        """坐标系的 WKT 文本；没有坐标系时返回 None。"""
        return None if self.crs is None else self.crs.to_wkt()

    @property
    def crs_epsg(self) -> int | None:
        """坐标系的 EPSG 代码；无法确定时返回 None。"""
        return None if self.crs is None else self.crs.to_epsg()

    def to_dict(self) -> dict[str, Any]:
        """转换成便于桌面层序列化的字典。"""
        return {
            "path": self.path,
            "driver": self.driver,
            "width": self.width,
            "height": self.height,
            "band_count": self.band_count,
            "dtype": self.dtype,
            "band_dtypes": list(self.band_dtypes),
            "crs_wkt": self.crs_wkt,
            "crs_epsg": self.crs_epsg,
            "transform": list(self.transform)[:6],
            "resolution": list(self.resolution),
            "nodata": self.nodata,
            "band_nodata": list(self.band_nodata),
            "band_descriptions": list(self.band_descriptions),
            "bounds": list(self.bounds),
            "band_scales": list(self.band_scales),
            "band_offsets": list(self.band_offsets),
            "tags": dict(self.tags),
            "band_tags": [dict(item) for item in self.band_tags],
        }


def read_raster_metadata(path: str | Path) -> RasterMetadata:
    """读取单个栅格的元数据，不读取像元数组。

    文件不存在、不是栅格或无法打开时抛出 ValueError，调用方可以捕获后
    继续显示界面或提示用户，而不会让进程因底层异常直接崩溃。
    """
    source = Path(path).expanduser()
    try:
        with rasterio.open(source) as dataset:
            dtypes = tuple(str(item) for item in dataset.dtypes)
            nodata_values = tuple(
                None if value is None else float(value) for value in dataset.nodatavals
            )
            descriptions = tuple(
                None if item is None else str(item) for item in dataset.descriptions
            )
            scales = tuple(float(item) for item in dataset.scales)
            offsets = tuple(float(item) for item in dataset.offsets)
            tags = tuple(sorted((str(key), str(value)) for key, value in dataset.tags().items()))
            band_tags = tuple(
                tuple(sorted((str(key), str(value)) for key, value in dataset.tags(index).items()))
                for index in range(1, int(dataset.count) + 1)
            )
            try:
                resolution = tuple(float(item) for item in dataset.res)
            except (TypeError, ValueError):
                resolution = (abs(float(dataset.transform.a)), abs(float(dataset.transform.e)))
            bounds = dataset.bounds
            return RasterMetadata(
                path=str(source),
                driver=str(dataset.driver),
                width=int(dataset.width),
                height=int(dataset.height),
                band_count=int(dataset.count),
                dtype=dtypes[0] if dtypes and len(set(dtypes)) == 1 else "mixed",
                band_dtypes=dtypes,
                crs=dataset.crs,
                transform=dataset.transform,
                resolution=(resolution[0], resolution[1]),
                nodata=None if dataset.nodata is None else float(dataset.nodata),
                band_nodata=nodata_values,
                band_descriptions=descriptions,
                bounds=(float(bounds.left), float(bounds.bottom), float(bounds.right), float(bounds.top)),
                band_scales=scales,
                band_offsets=offsets,
                tags=tags,
                band_tags=band_tags,
            )
    except (RasterioError, OSError, ValueError, TypeError) as exc:
        raise ValueError(f"无法读取栅格元数据：{source}（{exc}）") from exc
