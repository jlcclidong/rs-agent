"""Overlap rules for images that are already on the same grid.

These match the pixel decisions in ``ImageMosaic.cpp``. Reprojection onto that
grid stays with GDAL and is not reimplemented here. NoData comparison follows
``RasterUtils.h``: non-finite values are empty, and a finite sentinel is
compared after a float32 round-trip.
"""

from __future__ import annotations

import math
import struct


def is_empty(value: float, nodata: float | None) -> bool:
    if not math.isfinite(value):
        return True
    if nodata is None:
        return False
    rounded = struct.unpack("<f", struct.pack("<f", float(nodata)))[0]
    return float(value) == float(rounded)


def blend_overwrite(base, incoming, nodata: float | None = None) -> list[float]:
    if len(base) != len(incoming):
        raise ValueError("rasters must have the same length")
    output = list(base)
    for index, value in enumerate(incoming):
        if not is_empty(float(value), nodata):
            output[index] = value
    return output


def blend_extrema(base, incoming, mode: str, nodata: float | None = None) -> list[float]:
    if mode not in {"maximum", "minimum"}:
        raise ValueError("mode must be maximum or minimum")
    if len(base) != len(incoming):
        raise ValueError("rasters must have the same length")
    output = list(base)
    choose_greater = mode == "maximum"
    for index, value in enumerate(incoming):
        if is_empty(float(value), nodata):
            continue
        current = output[index]
        if is_empty(float(current), nodata) or (value > current if choose_greater else value < current):
            output[index] = value
    return output


def blend_average(layers: list[list[float]], nodata: float | None = None) -> list[float]:
    """Running mean, ignoring empty pixels. Overlap counts stop at 65535."""
    if not layers:
        return []
    length = len(layers[0])
    mean = [float("nan")] * length
    count = [0] * length
    for layer in layers:
        if len(layer) != length:
            raise ValueError("rasters must have the same length")
        for index, value in enumerate(layer):
            if is_empty(float(value), nodata):
                continue
            previous = count[index]
            if previous == 0:
                mean[index] = float(value)
                count[index] = 1
            elif previous < 65535:
                mean[index] = (mean[index] * previous + float(value)) / (previous + 1)
                count[index] = previous + 1
    return mean


def cityblock_distance(valid: list[int], width: int) -> list[int]:
    """Two-pass city-block distance to the nearest invalid pixel."""
    height = len(valid) // width
    inf = 2**31
    distance = [0] * (width * height)
    for y in range(height):
        for x in range(width):
            index = y * width + x
            if valid[index] == 0:
                distance[index] = 0
                continue
            value = inf
            if x > 0:
                value = min(value, distance[index - 1] + 1)
            if y > 0:
                value = min(value, distance[index - width] + 1)
            distance[index] = value
    for y in range(height - 1, -1, -1):
        for x in range(width - 1, -1, -1):
            index = y * width + x
            if valid[index] == 0:
                continue
            value = distance[index]
            if x + 1 < width:
                value = min(value, distance[index + 1] + 1)
            if y + 1 < height:
                value = min(value, distance[index + width] + 1)
            distance[index] = value
    return distance


def blend_feather(
    base,
    incoming,
    base_distance: list[int],
    incoming_distance: list[int],
    nodata: float | None = None,
) -> list[float]:
    """Weight each side by its distance from invalid data."""
    if not (len(base) == len(incoming) == len(base_distance) == len(incoming_distance)):
        raise ValueError("feather inputs must have the same length")
    output = list(base)
    for index, value in enumerate(incoming):
        source_valid = not is_empty(float(value), nodata)
        destination_valid = not is_empty(float(output[index]), nodata)
        if source_valid and not destination_valid:
            output[index] = value
        elif source_valid and destination_valid:
            source_weight = float(incoming_distance[index])
            destination_weight = float(base_distance[index])
            denom = source_weight + destination_weight
            if denom <= 0.0:
                output[index] = 0.5 * (float(output[index]) + float(value))
            else:
                output[index] = (
                    float(output[index]) * destination_weight + float(value) * source_weight
                ) / denom
    return output


def blend(mode: str, layers: list[list[float]], nodata: float | None = None) -> list[float]:
    if mode == "overwrite":
        output = list(layers[0])
        for layer in layers[1:]:
            output = blend_overwrite(output, layer, nodata)
        return output
    if mode == "average":
        return blend_average(layers, nodata)
    if mode in {"maximum", "minimum"}:
        output = list(layers[0])
        for layer in layers[1:]:
            output = blend_extrema(output, layer, mode, nodata)
        return output
    raise ValueError("mode must be overwrite, average, maximum, or minimum; feather needs distance maps")
