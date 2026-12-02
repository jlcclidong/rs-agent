"""镶嵌、裁剪、波段选择、统计和拉伸的文件工具。"""

from __future__ import annotations

import math

import numpy as np

from rs_agent.io.raster import (
    DEFAULT_NODATA,
    RasterBand,
    assert_same_grid,
    read_band,
    read_stack,
    shared_nodata,
    window_affine,
    write_raster,
)
from rs_algorithms import call
from rs_algorithms.mosaic import cityblock_distance, is_empty


def _samples(band: RasterBand) -> tuple[list[float], float]:
    """非有限值改写成 NoData，避免统计和拉伸被 NaN 带偏。"""
    if band.nodata is None or math.isnan(float(band.nodata)):
        sentinel = DEFAULT_NODATA
    else:
        sentinel = float(band.nodata)
    samples: list[float] = []
    for value in band.flat_floats():
        samples.append(sentinel if not math.isfinite(value) else value)
    return samples, sentinel


def _plain_number(value):
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, np.integer)) and not isinstance(value, bool):
        return int(value)
    if isinstance(value, (float, np.floating)):
        return float(value)
    return value


def raster_stats(image_path: str, band: int = 1) -> dict:
    """计算一个波段的均值、总体标准差、最小值、最大值和有效像元数。

    Args:
        image_path: GeoTIFF 路径。
        band: 波段号，从 1 开始。

    Returns:
        valid、mean、stddev、min、max、count、total_count。
    """
    samples, sentinel = _samples(read_band(image_path, band))
    summary = call("stats", samples=samples, nodata=sentinel)
    return {key: _plain_number(value) for key, value in summary.items()}


def raster_percentile(image_path: str, rank: float, band: int = 1) -> float:
    """线性插值百分位。rank 取 0 到 100。

    Args:
        image_path: GeoTIFF 路径。
        rank: 百分位，例如 2 或 98。
        band: 波段号。

    Returns:
        百分位数值。没有有效像元时返回 0。
    """
    samples, sentinel = _samples(read_band(image_path, band))
    return float(call("percentile", samples=samples, rank=rank, nodata=sentinel))


def raster_histogram(
    image_path: str,
    band: int = 1,
    bin_count: int = 256,
    range_min: float = 0.0,
    range_max: float = 0.0,
) -> dict:
    """等宽直方图。range_min 和 range_max 同时为 0 时，用有效像元的最小和最大值。

    Args:
        image_path: GeoTIFF 路径。
        band: 波段号。
        bin_count: 直方图箱数。
        range_min: 统计范围下界。
        range_max: 统计范围上界。

    Returns:
        bins、bin_edges、min、max、bin_count。
    """
    samples, sentinel = _samples(read_band(image_path, band))
    result = call(
        "histogram",
        samples=samples,
        bin_count=bin_count,
        nodata=sentinel,
        range_min=range_min,
        range_max=range_max,
    )
    return {
        "bins": [int(value) for value in result["bins"]],
        "bin_edges": [float(value) for value in result["bin_edges"]],
        "min": float(result["min"]),
        "max": float(result["max"]),
        "bin_count": int(result["bin_count"]),
    }


def _replace_nonfinite(values: list[float], sentinel: float) -> list[float]:
    output: list[float] = []
    for value in values:
        number = float(value)
        output.append(sentinel if not math.isfinite(number) else number)
    return output


def mosaic_rasters(input_paths: list[str], output_path: str, mode: str = "average", band: int = 1) -> str:
    """在同一网格上镶嵌。mode 可以是 overwrite、average、maximum 或 minimum。

    本工具不重投影。空像元在结果里写成输入的 NoData；输入没有 NoData 时写成 -9999。

    Args:
        input_paths: 至少一幅 GeoTIFF，行列、变换和坐标系必须相同。
        output_path: float32 输出。
        mode: overwrite、average、maximum 或 minimum。
        band: 每幅影像使用的波段号。

    Returns:
        输出栅格路径。
    """
    if not input_paths:
        raise ValueError("至少需要一幅影像")
    if mode not in {"overwrite", "average", "maximum", "minimum"}:
        raise ValueError("mode 只能是 overwrite、average、maximum 或 minimum")
    bands = [read_band(path, band) for path in input_paths]
    assert_same_grid(*bands)
    nodata = shared_nodata(bands)
    algorithm_nodata = None if math.isnan(nodata) else nodata
    blended = call(
        "mosaic",
        mode=mode,
        layers=[item.flat_floats() for item in bands],
        nodata=algorithm_nodata,
    )
    sentinel = DEFAULT_NODATA if algorithm_nodata is None else float(algorithm_nodata)
    array = np.asarray(_replace_nonfinite(blended, sentinel), dtype=np.float32)
    template = bands[0]
    array = array.reshape(template.height, template.width)
    return write_raster(
        output_path,
        array,
        transform=template.transform,
        crs=template.crs,
        nodata=float(np.float32(sentinel)),
        descriptions=[f"mosaic_{mode}"],
    )


def feather_rasters(base_path: str, incoming_path: str, output_path: str, band: int = 1) -> str:
    """按到无效像元的城区距离加权融合两幅同网格影像。

    Args:
        base_path: 底图。
        incoming_path: 叠加上去的影像。
        output_path: float32 输出。
        band: 波段号。

    Returns:
        输出栅格路径。
    """
    base = read_band(base_path, band)
    incoming = read_band(incoming_path, band)
    assert_same_grid(base, incoming)
    nodata = shared_nodata([base, incoming])
    algorithm_nodata = None if math.isnan(nodata) else nodata
    base_values = base.flat_floats()
    incoming_values = incoming.flat_floats()
    base_valid = [0 if is_empty(float(value), algorithm_nodata) else 1 for value in base_values]
    incoming_valid = [0 if is_empty(float(value), algorithm_nodata) else 1 for value in incoming_values]
    blended = call(
        "feather",
        base=base_values,
        incoming=incoming_values,
        base_distance=cityblock_distance(base_valid, base.width),
        incoming_distance=cityblock_distance(incoming_valid, incoming.width),
        nodata=algorithm_nodata,
    )
    sentinel = DEFAULT_NODATA if algorithm_nodata is None else float(algorithm_nodata)
    array = np.asarray(_replace_nonfinite(blended, sentinel), dtype=np.float32)
    array = array.reshape(base.height, base.width)
    return write_raster(
        output_path,
        array,
        transform=base.transform,
        crs=base.crs,
        nodata=float(np.float32(sentinel)),
        descriptions=["feather"],
    )


def clip_raster(
    input_path: str,
    output_path: str,
    x: int,
    y: int,
    clip_width: int,
    clip_height: int,
    band: int = 1,
) -> str:
    """按像元窗口裁剪，并平移仿射变换，使裁剪结果仍对到原来的地面位置。

    Args:
        input_path: 输入 GeoTIFF。
        output_path: 裁剪结果，数据类型与输入波段相同。
        x: 窗口左上角列号，从 0 开始。
        y: 窗口左上角行号，从 0 开始。
        clip_width: 窗口宽度，单位是像元。
        clip_height: 窗口高度，单位是像元。
        band: 波段号。

    Returns:
        输出栅格路径。
    """
    source = read_band(input_path, band)
    clipped = call(
        "clip",
        samples=source.values.reshape(-1),
        width=source.width,
        x=x,
        y=y,
        clip_width=clip_width,
        clip_height=clip_height,
    )
    array = np.asarray(clipped, dtype=source.dtype).reshape(clip_height, clip_width)
    return write_raster(
        output_path,
        array,
        transform=window_affine(source.transform, x, y, clip_width, clip_height),
        crs=source.crs,
        nodata=source.nodata,
        descriptions=["clip"],
    )


def select_raster_bands(input_path: str, output_path: str, order: list[int]) -> str:
    """按 1 起始的波段号重新排列并写出。各波段的数据类型必须相同。

    Args:
        input_path: 多波段 GeoTIFF。
        output_path: 重排后的 GeoTIFF。
        order: 例如 [3, 2, 1] 表示输出的前三个波段来自原文件的 3、2、1。

    Returns:
        输出栅格路径。
    """
    bands = read_stack(input_path)
    if not order:
        raise ValueError("band order 不能为空")
    dtypes = {bands[number - 1].dtype for number in order}
    if len(dtypes) != 1:
        raise ValueError("选中的波段数据类型不一致，无法写进同一个 GeoTIFF")
    mapping = {index: band.values.reshape(-1).tolist() for index, band in enumerate(bands, start=1)}
    selected = call("select_bands", bands=mapping, order=order)
    dtype = bands[order[0] - 1].dtype
    template = bands[0]
    stack = np.stack(
        [np.asarray(values, dtype=dtype).reshape(template.height, template.width) for values in selected],
        axis=0,
    )
    nodata = shared_nodata([bands[number - 1] for number in order])
    stored = None if math.isnan(nodata) else nodata
    return write_raster(
        output_path,
        stack,
        transform=template.transform,
        crs=template.crs,
        nodata=stored,
        descriptions=[f"band_{number}" for number in order],
    )


def color_stretch(
    image_path: str,
    output_path: str,
    band: int = 1,
    mode: str = "minmax",
    ramp: str = "grayscale",
) -> str:
    """把一个波段拉伸成三波段 RGB，供显示使用。

    mode 可以是 minmax、percent、stddev 或 none。ramp 可以是 grayscale、vegetation、water 或 heat。
    NoData 像元写成黑色。RGB 文件不再单独设置 NoData，避免把合法的 0 当成空值。

    Args:
        image_path: 输入 GeoTIFF。
        output_path: uint8 三波段 GeoTIFF。
        band: 要拉伸的波段。
        mode: minmax、percent、stddev 或 none。
        ramp: grayscale、vegetation、water 或 heat。

    Returns:
        输出栅格路径。
    """
    source = read_band(image_path, band)
    samples, sentinel = _samples(source)
    colors = call("color_stretch", samples=samples, nodata=sentinel, mode=mode, ramp=ramp)
    rgb = np.asarray(colors, dtype=np.uint8).reshape(source.height, source.width, 3)
    rgb = np.transpose(rgb, (2, 0, 1))
    return write_raster(
        output_path,
        rgb,
        transform=source.transform,
        crs=source.crs,
        nodata=None,
        descriptions=["red", "green", "blue"],
    )
