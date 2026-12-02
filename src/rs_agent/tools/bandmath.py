"""对多波段 GeoTIFF 做波段运算。"""

from __future__ import annotations

import numpy as np

from rs_agent.io.raster import DEFAULT_NODATA, read_stack, write_raster
from rs_algorithms import call


def band_math(
    image_path: str,
    expression: str,
    output_path: str,
    nodata: float | None = None,
) -> str:
    """按表达式逐像元计算，B1、B2 表示文件中的第 1、第 2 波段。

    支持 + - * / ^，以及 abs、sqrt、pow、log、log10、exp、sin、cos、tan、min、max。
    除法分母过小或函数定义域不合法时，该像元写成 NoData。

    Args:
        image_path: 多波段 GeoTIFF。
        expression: 波段表达式，例如 (B2-B1)/(B2+B1)。
        output_path: 单波段 float32 输出。
        nodata: 计算用的 NoData。省略时用文件 NoData；文件也没有则用 -9999。

    Returns:
        输出栅格路径。
    """
    bands = read_stack(image_path)
    if nodata is None:
        sentinel = DEFAULT_NODATA if bands[0].nodata is None else float(bands[0].nodata)
    else:
        sentinel = float(nodata)
    mapping = {index: band.flat_floats() for index, band in enumerate(bands, start=1)}
    result = call("band_math", expression=expression, bands=mapping, nodata=sentinel)
    template = bands[0]
    array = np.asarray(result, dtype=np.float32).reshape(template.height, template.width)
    return write_raster(
        output_path,
        array,
        transform=template.transform,
        crs=template.crs,
        nodata=float(np.float32(sentinel)),
        descriptions=["band_math"],
    )
