"""Color stretch used by the result viewer.

Ranges and ramps match ``RSColorStretch.cpp``. NoData is an exact equality,
the same rule as ``RSStats``.
"""

from __future__ import annotations

from .stats import calculate, percentile


def stretch_range(samples, nodata: float = -9999.0, mode: str = "minmax") -> tuple[float, float]:
    summary = calculate(samples, nodata)
    if not summary["valid"]:
        return 0.0, 1.0
    if mode == "minmax":
        low, high = summary["min"], summary["max"]
    elif mode == "percent":
        low = percentile(samples, 2.0, nodata)
        high = percentile(samples, 98.0, nodata)
    elif mode == "stddev":
        low = max(summary["min"], summary["mean"] - 2 * summary["stddev"])
        high = min(summary["max"], summary["mean"] + 2 * summary["stddev"])
    elif mode == "none":
        low, high = 0.0, 255.0
    else:
        raise ValueError("mode must be minmax, percent, stddev, or none")
    if high <= low:
        high = low + 1
    return low, high


def ramp_color(ramp: str, position: float) -> tuple[int, int, int]:
    position = min(1.0, max(0.0, position))
    if ramp == "grayscale":
        level = int(position * 255)
        return level, level, level
    if ramp == "vegetation":
        return (
            int(139 + (0 - 139) * position),
            int(90 + (200 - 90) * position),
            int(43 + (0 - 43) * position),
        )
    if ramp == "water":
        return (
            int(255 + (0 - 255) * position),
            int(255 + (0 - 255) * position),
            int(255 + (200 - 255) * position),
        )
    if ramp == "heat":
        return (int(255 * position), 0, int(255 + (0 - 255) * position))
    raise ValueError("ramp must be grayscale, vegetation, water, or heat")


def stretch_rgb(samples, nodata: float = -9999.0, mode: str = "minmax", ramp: str = "grayscale",
                low: float | None = None, high: float | None = None) -> list[tuple[int, int, int]]:
    if low is None or high is None:
        low, high = stretch_range(samples, nodata, mode)
    colors = []
    for sample in samples:
        value = float(sample)
        if value == float(nodata):
            colors.append((0, 0, 0))
            continue
        if mode == "none" and low == 0 and high == 255:
            rounded = int(round(value))
            colors.append((min(255, max(0, rounded)),) * 3)
            continue
        normalized = 0.0 if high <= low else (value - low) / (high - low)
        colors.append(ramp_color(ramp, normalized))
    return colors
