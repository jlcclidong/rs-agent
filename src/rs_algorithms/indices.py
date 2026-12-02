"""NDVI, NDWI, EVI and SAVI.

Pixel formulas match the static functions in
``BuildTools/RemoteSensing/RSIndexCalculator.cpp``. ``compute_ndvi`` also
follows the command-line block path: scale and mask against an internal NaN,
then publish the caller-facing NoData.
"""

from __future__ import annotations

import math

from .numeric import f32, is_index_nodata, prepare_band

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


def calc_ndvi(nir, red, nodata: float) -> list[float]:
    def formula(near, visible, sentinel):
        denominator = f32(near + visible)
        if f32(abs(denominator)) < f32(_DENOM_EPSILON):
            return sentinel
        return f32(f32(near - visible) / denominator)

    return _pair(nir, red, nodata, formula)


def calc_ndwi(green, nir, nodata: float) -> list[float]:
    def formula(visible, near, sentinel):
        denominator = f32(visible + near)
        if f32(abs(denominator)) < f32(_DENOM_EPSILON):
            return sentinel
        return f32(f32(visible - near) / denominator)

    return _pair(green, nir, nodata, formula)


def calc_evi(nir, red, blue, nodata: float, g=2.5, c1=6.0, c2=7.5, soil_l=1.0) -> list[float]:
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


def calc_savi(nir, red, nodata: float, soil_l: float = 0.5) -> list[float]:
    soil = float(soil_l)

    def formula(near, visible, sentinel):
        denominator = f32(near + visible + soil)
        if f32(abs(denominator)) < f32(_DENOM_EPSILON):
            return sentinel
        return f32(f32(near - visible) / denominator * (1.0 + soil))

    return _pair(nir, red, nodata, formula)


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
