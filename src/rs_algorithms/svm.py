"""SVM preprocessing, with an optional OpenCV training backend.

``SVMClassifier.cpp`` standardizes each column with OpenCV ``meanStdDev``
(divide by N, not N-1) and replaces a standard deviation below 1e-6 with 1.
The classifier itself is OpenCV ``cv::ml::SVM`` C_SVC. A pure-Python SMO
solver would be a different algorithm, so training is available only when the
cross-platform ``cv2`` package is installed. Defaults match
``ClassificationParams``: C=10, RBF gamma=0.5, degree=3, coef0=0,
1000 iterations, epsilon 1e-6.
"""

from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass
class Standardization:
    mean: list[float]
    stdev: list[float]

    def apply(self, rows: list[list[float]]) -> list[list[float]]:
        output = []
        for row in rows:
            output.append([(row[index] - self.mean[index]) / self.stdev[index] for index in range(len(row))])
        return output


def fit_standardization(rows: list[list[float]]) -> Standardization:
    if not rows:
        raise ValueError("no samples")
    width = len(rows[0])
    mean: list[float] = []
    stdev: list[float] = []
    count = len(rows)
    for column in range(width):
        values = [row[column] for row in rows]
        center = sum(values) / count
        deviation = math.sqrt(sum((value - center) ** 2 for value in values) / count)
        if abs(deviation) < 1e-6:
            deviation = 1.0
        mean.append(center)
        stdev.append(deviation)
    return Standardization(mean, stdev)


def train(rows: list[list[float]], labels: list[int], *, kernel: str = "rbf",
          c: float = 10.0, gamma: float = 0.5, degree: float = 3.0, coef0: float = 0.0,
          max_iterations: int = 1000, epsilon: float = 1e-6, standardize: bool = True):
    """Train OpenCV C_SVC when ``cv2`` is installed. Returns ``(model, standardization)``."""
    try:
        import cv2
        import numpy as np
    except ImportError as exc:
        raise RuntimeError(
            "SVM training uses OpenCV cv::ml::SVM (C_SVC). Install the cross-platform "
            "opencv-python package to call it; the numeric standardization is available "
            "without OpenCV via fit_standardization()."
        ) from exc
    if kernel == "poly" and degree <= 0:
        raise ValueError("polynomial degree must be positive")
    scaler = fit_standardization(rows) if standardize else None
    features = scaler.apply(rows) if scaler is not None else rows
    matrix = np.asarray(features, dtype=np.float32)
    label_column = np.asarray(labels, dtype=np.int32)
    model = cv2.ml.SVM_create()
    model.setType(cv2.ml.SVM_C_SVC)
    model.setC(float(c))
    kernels = {"linear": cv2.ml.SVM_LINEAR, "rbf": cv2.ml.SVM_RBF, "poly": cv2.ml.SVM_POLY}
    model.setKernel(kernels[kernel])
    if kernel in {"rbf", "poly"}:
        model.setGamma(float(gamma))
    if kernel == "poly":
        model.setDegree(float(degree))
        model.setCoef0(float(coef0))
    model.setTermCriteria((cv2.TERM_CRITERIA_MAX_ITER + cv2.TERM_CRITERIA_EPS, int(max_iterations), float(epsilon)))
    model.train(matrix, cv2.ml.ROW_SAMPLE, label_column)
    return model, scaler
