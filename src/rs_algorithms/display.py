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


# RdYlGn 的停靠点来自 ColorBrewer：物理值 → 颜色。对外仍用 position∈[0,1]，
# 因此先把物理值按 [RDYLGN_VMIN, RDYLGN_VMAX] 归一到相对位置。
RDYLGN_VMIN = -0.2
RDYLGN_VMAX = 0.8
RDYLGN_STOPS = (
    (-0.2, (165, 0, 38)),      # #a50026
    (0.0, (244, 109, 67)),     # #f46d43
    (0.2, (254, 224, 139)),    # #fee08b
    (0.4, (166, 217, 106)),    # #a6d96a
    (0.6, (26, 152, 80)),      # #1a9850
    (0.8, (0, 104, 55)),       # #006837
)


def _rdylgn_color(position: float) -> tuple[int, int, int]:
    """在 RdYlGn 停靠点上做分段线性插值。"""
    span = RDYLGN_VMAX - RDYLGN_VMIN
    value = RDYLGN_VMIN + min(1.0, max(0.0, position)) * span
    for (low_value, low_color), (high_value, high_color) in zip(
        RDYLGN_STOPS, RDYLGN_STOPS[1:]
    ):
        if value <= high_value:
            ratio = 0.0 if high_value <= low_value else (value - low_value) / (
                high_value - low_value
            )
            return tuple(
                int(low + (high - low) * ratio)
                for low, high in zip(low_color, high_color)
            )
    return RDYLGN_STOPS[-1][1]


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
    if ramp == "rdylgn":
        return _rdylgn_color(position)
    raise ValueError("ramp must be grayscale, vegetation, water, heat, or rdylgn")


def ramp_value_color(
    ramp: str,
    value: float,
    vmin: float = RDYLGN_VMIN,
    vmax: float = RDYLGN_VMAX,
) -> tuple[int, int, int]:
    """按物理值查色；默认值域就是 RdYlGn 的 [-0.2, 0.8]。"""
    if not vmax > vmin:
        raise ValueError("vmax must be greater than vmin")
    return ramp_color(ramp, (float(value) - vmin) / (vmax - vmin))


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
