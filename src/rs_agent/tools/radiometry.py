"""按文件路径做辐射定标：DN * gain + offset。"""

from __future__ import annotations

import numpy as np

from rs_agent.io.raster import DEFAULT_NODATA, read_band, write_raster
from rs_algorithms import call


def radiometric_calibration(
    input_path: str,
    output_path: str,
    gain: float,
    offset: float,
    band: int = 1,
    input_nodata: float | None = None,
) -> str:
    """把一个波段定标为 gain * DN + offset，并写出 float32 GeoTIFF。

    源 NoData 和非有限值写成 -9999。地理参考与输入一致。
    Landsat Collection 2 地表反射率常用 gain=0.0000275、offset=-0.2；
    地表温度常用 gain=0.00341802、offset=149.0。

    Args:
        input_path: 输入 GeoTIFF。
        output_path: 输出 GeoTIFF。
        gain: 增益。绝对值必须大于双精度机器精度，不能为 0。
        offset: 偏移。
        band: 要定标的波段号，从 1 开始。
        input_nodata: 覆盖文件中的 NoData。省略时使用文件自己的 NoData。

    Returns:
        输出栅格路径。
    """
    source = read_band(input_path, band)
    sentinel = source.nodata if input_nodata is None else float(input_nodata)
    calibrated = call(
        "radiometric_calibration",
        samples=source.flat_floats(),
        gain=gain,
        offset=offset,
        input_nodata=sentinel,
        output_nodata=DEFAULT_NODATA,
    )
    array = np.asarray(calibrated, dtype=np.float32).reshape(source.height, source.width)
    return write_raster(
        output_path,
        array,
        transform=source.transform,
        crs=source.crs,
        nodata=DEFAULT_NODATA,
        descriptions=["calibrated"],
    )
