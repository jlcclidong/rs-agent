"""Translation part of the RPC bias model.

``RPCBiasModel::Fit`` solves a translation with the median residual, then
keeps points inside the threshold and takes the median again. Similarity and
affine fits call OpenCV ``estimateAffinePartial2D`` / ``estimateAffine2D``;
those solvers are not reimplemented. ``Apply`` is the six-parameter mapping
used for every model type.
"""

from __future__ import annotations

import math


def _median(values: list[float]) -> float:
    if not values:
        raise ValueError("cannot compute a median of an empty list")
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2 == 0:
        return (ordered[middle - 1] + ordered[middle]) / 2.0
    return ordered[middle]


def fit_translation(points: list[dict], threshold: float) -> dict:
    """Fit ``reference = ortho + translation``. Each point has ortho_x/y and reference_x/y."""
    if not points:
        raise ValueError("translation model needs at least one GCP")
    delta_x = [point["reference_x"] - point["ortho_x"] for point in points]
    delta_y = [point["reference_y"] - point["ortho_y"] for point in points]
    shift_x = _median(delta_x)
    shift_y = _median(delta_y)
    inliers = []
    for point, dx, dy in zip(points, delta_x, delta_y):
        if math.hypot(dx - shift_x, dy - shift_y) <= threshold:
            inliers.append(point)
    if not inliers:
        raise ValueError("no adjustment GCP passed the translation threshold")
    tx = _median([point["reference_x"] - point["ortho_x"] for point in inliers])
    ty = _median([point["reference_y"] - point["ortho_y"] for point in inliers])
    return {"parameters": [tx, 1.0, 0.0, ty, 0.0, 1.0], "inlier_count": len(inliers)}


def apply_bias(parameters: list[float], x: float, y: float) -> tuple[float, float]:
    if len(parameters) != 6 or not math.isfinite(x) or not math.isfinite(y):
        raise ValueError("bias apply needs six finite parameters and a finite point")
    out_x = parameters[0] + parameters[1] * x + parameters[2] * y
    out_y = parameters[3] + parameters[4] * x + parameters[5] * y
    if not math.isfinite(out_x) or not math.isfinite(out_y):
        raise ValueError("bias apply produced a non-finite coordinate")
    return out_x, out_y
