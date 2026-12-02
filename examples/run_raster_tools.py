"""不调用模型，演示辐射定标和 NDVI 的文件流程。

    python examples/run_raster_tools.py

脚本在临时目录里写两幅整数 DN 影像，先定标成反射率，再计算 NDVI。
"""

from __future__ import annotations

import tempfile
from pathlib import Path

import numpy as np
import rasterio
from rasterio.crs import CRS
from rasterio.transform import Affine

from rs_agent.tools.indices import compute_ndvi
from rs_agent.tools.radiometry import radiometric_calibration

GAIN = 0.0000275
OFFSET = -0.2
TRANSFORM = Affine(10.0, 0.0, 500000.0, 0.0, -10.0, 4000000.0)


def _write_dn(path: Path, values: list[int]) -> None:
    array = np.array(values, dtype=np.uint16).reshape(1, len(values))
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        height=1,
        width=len(values),
        count=1,
        dtype="uint16",
        crs=CRS.from_epsg(32650),
        transform=TRANSFORM,
        nodata=0,
    ) as dataset:
        dataset.write(array, 1)


def main() -> None:
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        _write_dn(root / "red_dn.tif", [8000, 0])
        _write_dn(root / "nir_dn.tif", [12000, 0])
        red = radiometric_calibration(str(root / "red_dn.tif"), str(root / "red.tif"), GAIN, OFFSET)
        nir = radiometric_calibration(str(root / "nir_dn.tif"), str(root / "nir.tif"), GAIN, OFFSET)
        ndvi = compute_ndvi(red, nir, str(root / "ndvi.tif"))
        with rasterio.open(ndvi) as dataset:
            values = dataset.read(1)[0]
            print(f"NDVI: {ndvi}")
            print(f"坐标系: {dataset.crs}")
            print(f"NoData: {dataset.nodata}")
            print(f"像元: {values[0]:.6f}，空值像元: {values[1]:.1f}")


if __name__ == "__main__":
    main()
