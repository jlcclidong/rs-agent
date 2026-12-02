"""Point-in-polygon test shared by ROI sampling and accuracy evaluation.

This is the even-odd ray test in ``GeometryUtils.h``. Horizontal edges are
skipped when their vertical span is within 1e-12.
"""

from __future__ import annotations


def point_in_polygon(x: float, y: float, polygon: list[tuple[float, float]]) -> bool:
    if len(polygon) < 3:
        return False
    inside = False
    previous = len(polygon) - 1
    for current, (xi, yi) in enumerate(polygon):
        xj, yj = polygon[previous]
        delta_y = yj - yi
        if abs(delta_y) <= 1e-12:
            previous = current
            continue
        crosses = ((yi > y) != (yj > y)) and (x < xi + (y - yi) * (xj - xi) / delta_y)
        if crosses:
            inside = not inside
        previous = current
    return inside
