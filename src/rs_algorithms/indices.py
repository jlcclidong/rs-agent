"""NDVI, NDWI, EVI and SAVI.

Pixel formulas match the static functions in
``BuildTools/RemoteSensing/RSIndexCalculator.cpp``. ``compute_ndvi`` also
follows the command-line block path: scale and mask against an internal NaN,
then publish the caller-facing NoData.
"""

from __future__ import annotations

import math

import numpy as np

from .numeric import (
    f32,
    f32_array,
    is_index_nodata,
    is_index_nodata_array,
    prepare_band,
)

_DENOM_EPSILON = 1e-10


def _pair(left, right, nodata: float, formula) -> list[float]:
    if len(left) != len(right):
        raise ValueError("input bands must have the same length")
    sentinel = f32(nodata)
    out: list[float] = []
    for a, b in zip(left, right):
        first = f32(a)
        second = f32(b)
        if is_index_nodata(first, sentinel) or is_index_nodata(second, sentinel):
            out.append(sentinel)
            continue
        out.append(formula(first, second, sentinel))
    return out


def calc_ndvi_list(nir, red, nodata: float) -> list[float]:
    """向量化前的逐像元对照内核；公式与取整位置保持原样。"""
    def formula(near, visible, sentinel):
        denominator = f32(near + visible)
        if f32(abs(denominator)) < f32(_DENOM_EPSILON):
            return sentinel
        return f32(f32(near - visible) / denominator)

    return _pair(nir, red, nodata, formula)


def calc_ndwi_list(green, nir, nodata: float) -> list[float]:
    """向量化前的逐像元对照内核；公式与取整位置保持原样。"""
    def formula(visible, near, sentinel):
        denominator = f32(visible + near)
        if f32(abs(denominator)) < f32(_DENOM_EPSILON):
            return sentinel
        return f32(f32(visible - near) / denominator)

    return _pair(green, nir, nodata, formula)


def calc_evi_list(nir, red, blue, nodata: float, g=2.5, c1=6.0, c2=7.5, soil_l=1.0) -> list[float]:
    """向量化前的逐像元对照内核；公式与取整位置保持原样。"""
    if not (len(nir) == len(red) == len(blue)):
        raise ValueError("nir, red and blue must have the same length")
    sentinel = f32(nodata)
    gain = float(g)
    coef1 = float(c1)
    coef2 = float(c2)
    soil = float(soil_l)
    out: list[float] = []
    for near_value, red_value, blue_value in zip(nir, red, blue):
        near = f32(near_value)
        visible = f32(red_value)
        blue_band = f32(blue_value)
        if (
            is_index_nodata(near, sentinel)
            or is_index_nodata(visible, sentinel)
            or is_index_nodata(blue_band, sentinel)
        ):
            out.append(sentinel)
            continue
        denominator = f32(near + coef1 * visible - coef2 * blue_band + soil)
        if f32(abs(denominator)) < f32(0.05):
            out.append(sentinel)
            continue
        value = f32(gain * f32(near - visible) / denominator)
        if value > 1.0:
            value = f32(1.0)
        elif value < -1.0:
            value = f32(-1.0)
        out.append(value)
    return out


def calc_savi_list(nir, red, nodata: float, soil_l: float = 0.5) -> list[float]:
    """向量化前的逐像元对照内核；公式与取整位置保持原样。"""
    soil = float(soil_l)

    def formula(near, visible, sentinel):
        denominator = f32(near + visible + soil)
        if f32(abs(denominator)) < f32(_DENOM_EPSILON):
            return sentinel
        # C++ ``CalcSAVI`` 先做 float 除法取整，再乘 double ``(1.0 + L)``，
        # 最后转回 float；这里保持同一取整位置。
        ratio = f32(f32(near - visible) / denominator)
        return f32(ratio * (1.0 + soil))

    return _pair(nir, red, nodata, formula)


def _return_index(values: np.ndarray, inputs) -> list[float] | np.ndarray:
    """列表输入保持列表返回；numpy 数组输入直接返回 float32 数组。"""
    if any(isinstance(item, np.ndarray) for item in inputs):
        return values
    return values.tolist()


def _filled_result(shape, sentinel: float, bad: np.ndarray, value: np.ndarray) -> np.ndarray:
    result = np.full(shape, sentinel, dtype=np.float32)
    result[~bad] = value[~bad]
    return result


def calc_ndvi(nir, red, nodata: float) -> list[float] | np.ndarray:
    """NDVI 的向量化版本，逐步复现逐像元内核的 f32 取整。"""
    near = f32_array(nir)
    visible = f32_array(red)
    if near.shape != visible.shape:
        raise ValueError("input bands must have the same length")
    sentinel = f32(nodata)
    bad = is_index_nodata_array(near, sentinel) | is_index_nodata_array(visible, sentinel)
    with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
        denominator = f32_array(near + visible)
        bad |= f32_array(np.abs(denominator)) < f32(_DENOM_EPSILON)
        value = f32_array(f32_array(near - visible) / denominator)
    return _return_index(_filled_result(near.shape, sentinel, bad, value), (nir, red))


def calc_ndwi(green, nir, nodata: float) -> list[float] | np.ndarray:
    """NDWI 的向量化版本，逐步复现逐像元内核的 f32 取整。"""
    visible = f32_array(green)
    near = f32_array(nir)
    if visible.shape != near.shape:
        raise ValueError("input bands must have the same length")
    sentinel = f32(nodata)
    bad = is_index_nodata_array(visible, sentinel) | is_index_nodata_array(near, sentinel)
    with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
        denominator = f32_array(visible + near)
        bad |= f32_array(np.abs(denominator)) < f32(_DENOM_EPSILON)
        value = f32_array(f32_array(visible - near) / denominator)
    return _return_index(_filled_result(visible.shape, sentinel, bad, value), (green, nir))


def calc_evi(nir, red, blue, nodata: float, g=2.5, c1=6.0, c2=7.5, soil_l=1.0) -> list[float] | np.ndarray:
    """EVI 的向量化版本，逐步复现逐像元内核的 f32 取整。"""
    near = f32_array(nir)
    visible = f32_array(red)
    blue_band = f32_array(blue)
    if not (near.shape == visible.shape == blue_band.shape):
        raise ValueError("nir, red and blue must have the same length")
    sentinel = f32(nodata)
    gain = float(g)
    coef1 = float(c1)
    coef2 = float(c2)
    soil = float(soil_l)
    bad = (
        is_index_nodata_array(near, sentinel)
        | is_index_nodata_array(visible, sentinel)
        | is_index_nodata_array(blue_band, sentinel)
    )
    with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
        denominator = f32_array(near + coef1 * visible - coef2 * blue_band + soil)
        bad |= f32_array(np.abs(denominator)) < f32(0.05)
        value = f32_array(gain * f32_array(near - visible) / denominator)
        value = np.where(
            value > 1.0,
            np.float64(f32(1.0)),
            np.where(value < -1.0, np.float64(f32(-1.0)), value),
        )
    return _return_index(
        _filled_result(near.shape, sentinel, bad, value), (nir, red, blue)
    )


def calc_savi(nir, red, nodata: float, soil_l: float = 0.5) -> list[float] | np.ndarray:
    """SAVI 的向量化版本，逐步复现逐像元内核的 f32 取整。"""
    near = f32_array(nir)
    visible = f32_array(red)
    if near.shape != visible.shape:
        raise ValueError("input bands must have the same length")
    sentinel = f32(nodata)
    soil = float(soil_l)
    bad = is_index_nodata_array(near, sentinel) | is_index_nodata_array(visible, sentinel)
    with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
        denominator = f32_array(near + visible + soil)
        bad |= f32_array(np.abs(denominator)) < f32(_DENOM_EPSILON)
        # 与 C++ 一致：先按 float 除法取整，再乘 double (1+L)，最后转回 float。
        ratio = f32_array(f32_array(near - visible) / denominator)
        value = f32_array(ratio * (1.0 + soil))
    return _return_index(_filled_result(near.shape, sentinel, bad, value), (nir, red))


def compute_ndvi(
    red,
    nir,
    *,
    scale: float = 1.0,
    offset: float = 0.0,
    input_nodata: float = float("nan"),
    output_nodata: float = -9999.0,
) -> list[float]:
    """NDVI block used by ``geoda_index_cli`` after the pixels have been read."""
    red_samples = list(red)
    nir_samples = list(nir)
    internal = f32(float("nan"))
    red_ready = prepare_band(
        red_samples, input_nodata=input_nodata, output_nodata=internal, scale=scale, offset=offset,
    )
    nir_ready = prepare_band(
        nir_samples, input_nodata=input_nodata, output_nodata=internal, scale=scale, offset=offset,
    )
    raw = calc_ndvi(nir_ready, red_ready, internal)
    published = f32(output_nodata)
    return [published if not math.isfinite(value) else value for value in raw]


def compute_index(name: str, bands: dict, nodata: float = -9999.0, **params) -> list[float]:
    """Dispatch one index. ``bands`` keys are red, nir, green, blue."""
    key = name.upper()
    if key == "NDVI":
        return calc_ndvi(bands["nir"], bands["red"], nodata)
    if key == "NDWI":
        return calc_ndwi(bands["green"], bands["nir"], nodata)
    if key == "EVI":
        return calc_evi(
            bands["nir"], bands["red"], bands["blue"], nodata,
            g=params.get("g", 2.5), c1=params.get("c1", 6.0),
            c2=params.get("c2", 7.5), soil_l=params.get("soil_l", 1.0),
        )
    if key == "SAVI":
        return calc_savi(bands["nir"], bands["red"], nodata, soil_l=params.get("soil_l", 0.5))
    raise KeyError(f"unknown index: {name}")
