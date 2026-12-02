"""按文件路径计算 NDVI、NDWI、EVI 和 SAVI。"""

from __future__ import annotations

import math

import numpy as np

from rs_agent.io.raster import (
    RasterBand,
    assert_same_grid,
    read_band,
    require_calibration,
    shared_nodata,
    write_raster,
)
from rs_algorithms import call
from rs_algorithms.numeric import f32, prepare_band


def _check_scale(scale: float, offset: float, output_nodata: float) -> None:
    if not math.isfinite(scale) or not math.isfinite(offset) or not math.isfinite(output_nodata):
        raise ValueError("scale、offset 和 output_nodata 必须是有限数")


def _prepare(band: RasterBand, input_nodata: float, scale: float, offset: float) -> list[float]:
    return prepare_band(
        band.flat_floats(),
        input_nodata=input_nodata,
        output_nodata=float("nan"),
        scale=scale,
        offset=offset,
    )


def _publish(values: list[float], output_nodata: float) -> list[float]:
    published = f32(output_nodata)
    return [published if not math.isfinite(value) else value for value in values]


def _write_index(
    template: RasterBand,
    values: list[float],
    output_path: str,
    output_nodata: float,
    description: str,
) -> str:
    array = np.asarray(values, dtype=np.float32).reshape(template.height, template.width)
    return write_raster(
        output_path,
        array,
        transform=template.transform,
        crs=template.crs,
        nodata=float(f32(output_nodata)),
        descriptions=[description],
    )


def compute_ndvi(
    red_path: str,
    nir_path: str,
    output_path: str,
    scale: float = 1.0,
    offset: float = 0.0,
    calibration_confirmed: bool = False,
    red_band: int = 1,
    nir_band: int = 1,
    output_nodata: float = -9999.0,
) -> str:
    """从红光和近红外 GeoTIFF 计算 NDVI，并写出带地理参考的结果。

    浮点反射率可以直接计算。整数影像必须先确认辐射定标：把
    calibration_confirmed 设为 True，并传入定标用的 scale 和 offset；
    或者先调用 radiometric_calibration，再把浮点结果交给本工具。

    Args:
        red_path: 红光波段 GeoTIFF 路径。
        nir_path: 近红外波段 GeoTIFF 路径。两幅影像必须同一网格。
        output_path: 输出的单波段 NDVI GeoTIFF。
        scale: 定标增益，计算前做 value * scale + offset。浮点反射率保持 1。
        offset: 定标偏移。
        calibration_confirmed: 整数影像必须为 True，表示调用方已确认辐射定标。
        red_band: 红光在 red_path 中的波段号，从 1 开始。
        nir_band: 近红外在 nir_path 中的波段号，从 1 开始。
        output_nodata: 写出的 NoData，默认 -9999。

    Returns:
        输出栅格路径。
    """
    _check_scale(scale, offset, output_nodata)
    red = read_band(red_path, red_band)
    nir = read_band(nir_path, nir_band)
    assert_same_grid(red, nir)
    require_calibration([red, nir], calibration_confirmed)
    result = call(
        "ndvi",
        red=red.flat_floats(),
        nir=nir.flat_floats(),
        scale=scale,
        offset=offset,
        input_nodata=shared_nodata([red, nir]),
        output_nodata=output_nodata,
    )
    return _write_index(red, result, output_path, output_nodata, "NDVI")


def compute_ndwi(
    green_path: str,
    nir_path: str,
    output_path: str,
    scale: float = 1.0,
    offset: float = 0.0,
    calibration_confirmed: bool = False,
    green_band: int = 1,
    nir_band: int = 1,
    output_nodata: float = -9999.0,
) -> str:
    """计算 NDWI = (Green - NIR) / (Green + NIR)，并写出 GeoTIFF。

    整数影像的规则与 compute_ndvi 相同：必须先确认辐射定标。

    Args:
        green_path: 绿光波段路径。
        nir_path: 近红外波段路径。
        output_path: 输出路径。
        scale: 定标增益。
        offset: 定标偏移。
        calibration_confirmed: 整数影像必须为 True。
        green_band: 绿光波段号，从 1 开始。
        nir_band: 近红外波段号，从 1 开始。
        output_nodata: 写出的 NoData。

    Returns:
        输出栅格路径。
    """
    _check_scale(scale, offset, output_nodata)
    green = read_band(green_path, green_band)
    nir = read_band(nir_path, nir_band)
    assert_same_grid(green, nir)
    require_calibration([green, nir], calibration_confirmed)
    nodata = shared_nodata([green, nir])
    raw = call(
        "ndwi",
        green=_prepare(green, nodata, scale, offset),
        nir=_prepare(nir, nodata, scale, offset),
        nodata=float("nan"),
    )
    return _write_index(green, _publish(raw, output_nodata), output_path, output_nodata, "NDWI")


def compute_evi(
    blue_path: str,
    red_path: str,
    nir_path: str,
    output_path: str,
    scale: float = 1.0,
    offset: float = 0.0,
    calibration_confirmed: bool = False,
    g: float = 2.5,
    c1: float = 6.0,
    c2: float = 7.5,
    soil_l: float = 1.0,
    blue_band: int = 1,
    red_band: int = 1,
    nir_band: int = 1,
    output_nodata: float = -9999.0,
) -> str:
    """用桌面程序的默认系数计算 EVI，并写出 GeoTIFF。

    整数影像必须先确认辐射定标。结果会限制在 -1 到 1。

    Args:
        blue_path: 蓝光波段路径。
        red_path: 红光波段路径。
        nir_path: 近红外波段路径。
        output_path: 输出路径。
        scale: 定标增益，三个波段使用同一组系数。
        offset: 定标偏移。
        calibration_confirmed: 整数影像必须为 True。
        g: 增益，默认 2.5。
        c1: 红光大气校正系数，默认 6。
        c2: 蓝光大气校正系数，默认 7.5。
        soil_l: 土壤调节项，默认 1。
        blue_band: 蓝光波段号。
        red_band: 红光波段号。
        nir_band: 近红外波段号。
        output_nodata: 写出的 NoData。

    Returns:
        输出栅格路径。
    """
    _check_scale(scale, offset, output_nodata)
    blue = read_band(blue_path, blue_band)
    red = read_band(red_path, red_band)
    nir = read_band(nir_path, nir_band)
    assert_same_grid(blue, red, nir)
    require_calibration([blue, red, nir], calibration_confirmed)
    nodata = shared_nodata([blue, red, nir])
    raw = call(
        "evi",
        nir=_prepare(nir, nodata, scale, offset),
        red=_prepare(red, nodata, scale, offset),
        blue=_prepare(blue, nodata, scale, offset),
        nodata=float("nan"),
        g=g,
        c1=c1,
        c2=c2,
        soil_l=soil_l,
    )
    return _write_index(blue, _publish(raw, output_nodata), output_path, output_nodata, "EVI")


def compute_savi(
    red_path: str,
    nir_path: str,
    output_path: str,
    soil_l: float = 0.5,
    scale: float = 1.0,
    offset: float = 0.0,
    calibration_confirmed: bool = False,
    red_band: int = 1,
    nir_band: int = 1,
    output_nodata: float = -9999.0,
) -> str:
    """计算 SAVI，并写出 GeoTIFF。

    整数影像必须先确认辐射定标。土壤调节系数 L 默认 0.5。

    Args:
        red_path: 红光波段路径。
        nir_path: 近红外波段路径。
        output_path: 输出路径。
        soil_l: 土壤调节系数 L。
        scale: 定标增益。
        offset: 定标偏移。
        calibration_confirmed: 整数影像必须为 True。
        red_band: 红光波段号。
        nir_band: 近红外波段号。
        output_nodata: 写出的 NoData。

    Returns:
        输出栅格路径。
    """
    _check_scale(scale, offset, output_nodata)
    red = read_band(red_path, red_band)
    nir = read_band(nir_path, nir_band)
    assert_same_grid(red, nir)
    require_calibration([red, nir], calibration_confirmed)
    nodata = shared_nodata([red, nir])
    raw = call(
        "savi",
        nir=_prepare(nir, nodata, scale, offset),
        red=_prepare(red, nodata, scale, offset),
        nodata=float("nan"),
        soil_l=soil_l,
    )
    return _write_index(red, _publish(raw, output_nodata), output_path, output_nodata, "SAVI")
