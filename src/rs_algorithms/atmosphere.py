"""Apply 6S coefficients already computed by the 6S program.

The desktop code writes a 6S input file, runs ``sixsV1.1``, then applies
``xa, xb, xc`` to each pixel. Running 6S and parsing satellite metadata stay
outside this module. These functions are the pixel formulas in
``AtmosphericCorrection_Landsat8.cpp``, ``AtmosphericCorrection_Sentinel.cpp``,
and ``AtmosphericCorrection_GF.cpp``.
"""

from __future__ import annotations

import math

NODATA = -9999.0


def _surface(measurement: float, xa: float, xb: float, xc: float) -> float | None:
    y = xa * measurement - xb
    denominator = 1.0 + xc * y
    if abs(denominator) < 1e-10:
        return None
    corrected = y / denominator
    if not math.isfinite(corrected):
        return None
    return corrected


def apply_landsat8(samples, xa: float, xb: float, xc: float, gain: float, bias: float) -> list[int]:
    """DN to scaled surface reflectance. Output is reflectance times 10000, Int16."""
    output: list[int] = []
    for sample in samples:
        raw = float(sample)
        if raw <= 0.0:
            output.append(-9999)
            continue
        radiance = gain * raw + bias
        corrected = _surface(radiance, xa, xb, xc)
        if corrected is None:
            output.append(-9999)
            continue
        if corrected < 0.0:
            corrected = 0.0
        if corrected > 1.0:
            corrected = 1.0
        output.append(int(corrected * 10000.0))
    return output


def apply_reflectance(samples, xa: float, xb: float, xc: float, *, scale: float = 10000.0,
                      input_nodata: float | None = None) -> list[float]:
    """Sentinel-2 and GF path: stored value divided by ``scale`` is TOA reflectance."""
    output: list[float] = []
    for sample in samples:
        raw = float(sample)
        if not math.isfinite(raw) or (input_nodata is not None and raw == float(input_nodata)):
            output.append(NODATA)
            continue
        corrected = _surface(raw / scale, xa, xb, xc)
        output.append(NODATA if corrected is None else corrected)
    return output
