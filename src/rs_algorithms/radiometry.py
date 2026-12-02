"""Per-pixel radiometric calibration.

Matches the block loop in ``RadiometricCalibration.cpp``:
``calibrated = DN * gain + offset``. Non-finite input and the source NoData
become -9999. A gain whose absolute value is at most double epsilon is rejected,
as the original processor does before writing.
"""

from __future__ import annotations

import math

OUTPUT_NODATA = -9999.0
LANDSAT_C2_SR_GAIN = 0.0000275
LANDSAT_C2_SR_OFFSET = -0.2
LANDSAT_C2_ST_GAIN = 0.00341802
LANDSAT_C2_ST_OFFSET = 149.0


def calibrate_band(
    samples,
    gain: float,
    offset: float,
    *,
    input_nodata: float | None = None,
    output_nodata: float = OUTPUT_NODATA,
) -> list[float]:
    if not math.isfinite(gain) or not math.isfinite(offset) or abs(gain) <= 2.220446049250313e-16:
        raise ValueError("gain and offset must be finite, and gain must be non-zero")
    output: list[float] = []
    for sample in samples:
        value = float(sample)
        matches = False
        if input_nodata is not None:
            sentinel = float(input_nodata)
            matches = math.isnan(value) if math.isnan(sentinel) else value == sentinel
        if not math.isfinite(value) or matches:
            output.append(float(output_nodata))
            continue
        calibrated = value * gain + offset
        output.append(float(calibrated) if math.isfinite(calibrated) else float(output_nodata))
    return output
