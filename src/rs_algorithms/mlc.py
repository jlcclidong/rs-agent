"""Maximum-likelihood classification.

The score is the one in ``MLCClassifier::Discriminant``::

    -0.5 * (x - mean)^T * inv(cov) * (x - mean) - 0.5 * log(det(cov))

Training uses the unbiased covariance and the same diagonal regularization
schedule (start at 1e-6, multiply by 10, at most 8 attempts, determinant must
exceed 1e-12). The original inverse comes from Eigen LDLT; this port uses
Gaussian elimination, which is the same linear solve for a stabilized
covariance of typical band counts.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

MIN_DETERMINANT = 1e-12
MAX_ATTEMPTS = 8
REGULARIZATION_MULTIPLIER = 10.0


@dataclass
class ClassSignature:
    class_id: int
    mean: list[float]
    covariance: list[list[float]]
    inverse: list[list[float]]
    determinant: float
    sample_count: int


def _invert(matrix: list[list[float]]) -> tuple[list[list[float]], float] | None:
    size = len(matrix)
    augmented = [row[:] + [1.0 if i == j else 0.0 for j in range(size)] for i, row in enumerate(matrix)]
    determinant = 1.0
    for column in range(size):
        pivot = max(range(column, size), key=lambda row: abs(augmented[row][column]))
        if abs(augmented[pivot][column]) <= 1e-15:
            return None
        if pivot != column:
            augmented[column], augmented[pivot] = augmented[pivot], augmented[column]
            determinant = -determinant
        determinant *= augmented[column][column]
        scale = augmented[column][column]
        for index in range(column, 2 * size):
            augmented[column][index] /= scale
        for row in range(size):
            if row == column:
                continue
            factor = augmented[row][column]
            if factor == 0.0:
                continue
            for index in range(column, 2 * size):
                augmented[row][index] -= factor * augmented[column][index]
    if not math.isfinite(determinant) or determinant <= MIN_DETERMINANT:
        return None
    inverse = [row[size:] for row in augmented]
    if any(not math.isfinite(value) for row in inverse for value in row):
        return None
    return inverse, determinant


def _add_ridge(covariance: list[list[float]], ridge: float) -> list[list[float]]:
    return [
        [value + (ridge if i == j else 0.0) for j, value in enumerate(row)]
        for i, row in enumerate(covariance)
    ]


def train(samples: list[tuple[int, list[float]]], regularization: float = 1e-6) -> list[ClassSignature]:
    """Train one signature per class. Each class needs at least two samples."""
    if regularization <= 0.0:
        regularization = 1e-6
    grouped: dict[int, list[list[float]]] = {}
    for class_id, features in samples:
        grouped.setdefault(class_id, []).append(list(features))
    if not grouped:
        raise ValueError("no training samples")
    width = len(next(iter(grouped.values()))[0])
    signatures: list[ClassSignature] = []
    for class_id in sorted(grouped):
        rows = grouped[class_id]
        if any(len(row) != width for row in rows):
            raise ValueError("feature width differs inside a class")
        if len(rows) < 2:
            raise ValueError(f"class {class_id} needs at least two samples")
        mean = [sum(row[dim] for row in rows) / len(rows) for dim in range(width)]
        covariance = [[0.0 for _ in range(width)] for _ in range(width)]
        for row in rows:
            delta = [row[dim] - mean[dim] for dim in range(width)]
            for i in range(width):
                for j in range(width):
                    covariance[i][j] += delta[i] * delta[j]
        scale = float(len(rows) - 1)
        covariance = [[value / scale for value in row] for row in covariance]
        ridge = regularization
        solved = None
        for _ in range(MAX_ATTEMPTS):
            solved = _invert(_add_ridge(covariance, ridge))
            if solved is not None:
                break
            ridge *= REGULARIZATION_MULTIPLIER
        if solved is None:
            raise ValueError(f"unable to stabilize covariance for class {class_id}")
        inverse, determinant = solved
        signatures.append(ClassSignature(
            class_id=class_id, mean=mean, covariance=_add_ridge(covariance, ridge),
            inverse=inverse, determinant=determinant, sample_count=len(rows),
        ))
    return signatures


def discriminant(features: list[float], signature: ClassSignature) -> float:
    if len(features) != len(signature.mean):
        return float("-inf")
    if any(not math.isfinite(value) for value in features):
        return float("-inf")
    if not math.isfinite(signature.determinant) or signature.determinant <= 0.0:
        return float("-inf")
    diff = [features[i] - signature.mean[i] for i in range(len(features))]
    mahalanobis = 0.0
    for i, value in enumerate(diff):
        projected = sum(signature.inverse[i][j] * diff[j] for j in range(len(diff)))
        mahalanobis += value * projected
    score = -0.5 * mahalanobis - 0.5 * math.log(signature.determinant)
    return score if math.isfinite(score) else float("-inf")


def predict_pixel(features: list[float], signatures: list[ClassSignature], nodata: int = 0) -> int:
    best_id = nodata
    best_score = float("-inf")
    found = False
    for signature in signatures:
        score = discriminant(features, signature)
        if not math.isfinite(score):
            continue
        if not found or score > best_score:
            best_score = score
            best_id = signature.class_id
            found = True
    return best_id if found else nodata


def predict(pixels: list[list[float]], signatures: list[ClassSignature], nodata: int = 0) -> list[int]:
    return [predict_pixel(pixel, signatures, nodata) for pixel in pixels]
