"""Float32 helpers shared by the extracted remote-sensing kernels.

Index NoData follows ``IsNoData(float, float)`` in
``BuildTools/RemoteSensing/RSIndexCalculator.cpp``.
"""

from __future__ import annotations

import math
import struct

import numpy as np

FLT_EPSILON = 1.1920928955078125e-07


def f32(value: float) -> float:
    """Round one value to IEEE binary32."""
    return struct.unpack("<f", struct.pack("<f", float(value)))[0]


def is_index_nodata(value: float, nodata: float) -> bool:
    pixel = f32(value)
    sentinel = f32(nodata)
    if not math.isfinite(pixel):
        return True
    scaled = f32(f32(abs(sentinel) * FLT_EPSILON) * 4.0)
    tolerance = f32(1e-6 if math.isnan(scaled) else max(1e-6, scaled))
    return f32(abs(f32(pixel - sentinel))) <= tolerance


def prepare_band(
    samples,
    *,
    input_nodata: float,
    output_nodata: float,
    scale: float = 1.0,
    offset: float = 0.0,
) -> list[float]:
    """Match ``PrepareBandBuffer``: mask first, then ``value * scale + offset``."""
    in_nd = f32(input_nodata)
    out_nd = f32(output_nodata)
    band_scale = f32(scale)
    band_offset = f32(offset)
    need_scale = band_scale != 1.0 or band_offset != 0.0
    prepared: list[float] = []
    for sample in samples:
        pixel = f32(sample)
        if is_index_nodata(pixel, in_nd):
            prepared.append(out_nd)
            continue
        if need_scale:
            scaled = f32(f32(pixel * band_scale) + band_offset)
            if not math.isfinite(scaled):
                prepared.append(out_nd)
                continue
            if scaled < 0.0:
                scaled = f32(0.0)
            elif scaled > 1.0:
                scaled = f32(1.0)
            pixel = scaled
        prepared.append(pixel)
    return prepared


def f32_array(values) -> np.ndarray:
    """向量化 ``f32``：先按 float64 计算，再圆整到 binary32。

    返回 float64 数组，但每个值都是精确的 binary32 值，便于后续继续用
    float64 逐步运算，复现逐像元 ``f32()`` 的取整位置。
    """
    return np.asarray(values, dtype=np.float64).astype(np.float32).astype(np.float64)


def _nodata_tolerance(sentinel: float) -> float:
    scaled = f32(f32(abs(sentinel) * FLT_EPSILON) * 4.0)
    return f32(1e-6 if math.isnan(scaled) else max(1e-6, scaled))


def is_index_nodata_array(values, nodata: float) -> np.ndarray:
    """``is_index_nodata`` 的逐元素向量化版本，比较结果与标量版一致。"""
    pixel = f32_array(values)
    sentinel = f32(nodata)
    tolerance = _nodata_tolerance(sentinel)
    with np.errstate(invalid="ignore"):
        difference = f32_array(np.abs(f32_array(pixel - sentinel)))
        close = difference <= tolerance
    return (~np.isfinite(pixel)) | close


def prepare_band_array(
    samples,
    *,
    input_nodata: float,
    output_nodata: float,
    scale: float = 1.0,
    offset: float = 0.0,
) -> np.ndarray:
    """``prepare_band`` 的向量化版本，保持相同的掩膜、裁剪与逐步 f32。"""
    pixel = f32_array(samples)
    in_nd = f32(input_nodata)
    out_nd = f32(output_nodata)
    band_scale = f32(scale)
    band_offset = f32(offset)
    need_scale = band_scale != 1.0 or band_offset != 0.0
    masked = is_index_nodata_array(pixel, in_nd)
    if not need_scale:
        prepared = np.where(masked, np.float64(out_nd), pixel)
        return prepared.astype(np.float32)
    with np.errstate(over="ignore", invalid="ignore"):
        scaled = f32_array(f32_array(pixel * band_scale) + band_offset)
        nonfinite = ~np.isfinite(scaled)
        clipped = np.where(
            scaled < 0.0,
            np.float64(f32(0.0)),
            np.where(scaled > 1.0, np.float64(f32(1.0)), scaled),
        )
    prepared = np.where(masked | nonfinite, np.float64(out_nd), clipped)
    return prepared.astype(np.float32)
