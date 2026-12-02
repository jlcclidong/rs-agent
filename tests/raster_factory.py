"""构造测试用的小 GeoTIFF。"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import rasterio
from rasterio.crs import CRS
from rasterio.transform import Affine

TRANSFORM = Affine(10.0, 0.0, 500000.0, 0.0, -10.0, 4000000.0)
CRS_UTM = CRS.from_epsg(32650)


def write_tif(
    path: Path | str,
    array: np.ndarray,
    *,
    transform: Affine = TRANSFORM,
    crs: CRS | None = CRS_UTM,
    nodata: float | None = None,
) -> str:
    """把二维或三维数组写成 GeoTIFF。三维按（波段, 行, 列）。"""
    data = np.asarray(array)
    if data.ndim == 2:
        data = data[np.newaxis, ...]
    destination = Path(path)
    profile = {
        "driver": "GTiff",
        "height": int(data.shape[1]),
        "width": int(data.shape[2]),
        "count": int(data.shape[0]),
        "dtype": data.dtype,
        "crs": crs,
        "transform": transform,
    }
    if nodata is not None:
        profile["nodata"] = nodata
    with rasterio.open(destination, "w", **profile) as dataset:
        dataset.write(data)
    return str(destination)
