"""Float32 helpers shared by the extracted remote-sensing kernels.

Index NoData follows ``IsNoData(float, float)`` in
``BuildTools/RemoteSensing/RSIndexCalculator.cpp``.
"""

from __future__ import annotations

import math
import struct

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
