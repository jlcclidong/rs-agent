"""Raster statistics used by the result viewer.

``calculate`` and ``percentile`` follow ``RSStats.cpp``. NoData is an exact
float equality, and the standard deviation divides by the valid count rather
than count minus one.
"""

from __future__ import annotations

import math


def calculate(samples, nodata: float = -9999.0) -> dict:
    data = [float(value) for value in samples]
    values = [value for value in data if value != float(nodata)]
    if not values:
        return {"valid": False, "mean": 0.0, "stddev": 0.0, "min": 0.0, "max": 0.0,
                "count": 0, "total_count": len(data)}
    total = len(data)
    mean = sum(values) / len(values)
    variance = sum((value - mean) ** 2 for value in values) / len(values)
    return {
        "valid": True,
        "mean": mean,
        "stddev": math.sqrt(variance) if variance > 0 else 0.0,
        "min": min(values),
        "max": max(values),
        "count": len(values),
        "total_count": total,
    }


def percentile(samples, rank: float, nodata: float = -9999.0) -> float:
    values = sorted(float(value) for value in samples if float(value) != float(nodata))
    if not values:
        return 0.0
    position = rank / 100.0 * (len(values) - 1)
    low = math.floor(position)
    high = math.ceil(position)
    if low == high:
        return values[low]
    fraction = position - low
    return values[low] * (1.0 - fraction) + values[high] * fraction


def histogram(samples, bin_count: int = 256, nodata: float = -9999.0,
              range_min: float = 0.0, range_max: float = 0.0) -> dict:
    if bin_count <= 0:
        return {"bins": [], "bin_edges": [], "min": 0.0, "max": 0.0, "bin_count": 0}
    if range_min == 0 and range_max == 0:
        summary = calculate(samples, nodata)
        if not summary["valid"]:
            return {"bins": [], "bin_edges": [], "min": 0.0, "max": 0.0, "bin_count": 0}
        range_min = summary["min"]
        range_max = summary["max"]
    if range_max <= range_min:
        range_max = range_min + 1
    width = (range_max - range_min) / bin_count
    edges = [range_min + index * width for index in range(bin_count + 1)]
    bins = [0] * bin_count
    for value in samples:
        number = float(value)
        if number == float(nodata):
            continue
        index = int((number - range_min) / width)
        if index < 0:
            index = 0
        if index >= bin_count:
            index = bin_count - 1
        bins[index] += 1
    return {"bins": bins, "bin_edges": edges, "min": range_min, "max": range_max, "bin_count": bin_count}
