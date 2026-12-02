"""K-means and ISODATA on already extracted feature rows.

The steps match ``UnsupervisedClassification.cpp``: z-score using the sample
standard deviation, k-means++ seeding, mean updates, empty-cluster replacement,
and ISODATA split/merge in standardized space. Output class ids are 1-based;
0 means no class, which is how the raster writer stores them.

The random sequence uses Python's Mersenne Twister. C++ ``std::mt19937`` plus
``std::uniform_int_distribution`` does not produce the same draws, so the same
seed can choose different initial centers. The update, split, and merge rules
are the ones in the C++ source.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass


@dataclass
class ClusterModel:
    method: str
    centers: list[list[float]]
    mean: list[float]
    stdev: list[float]
    iterations: int

    def predict_row(self, features: list[float]) -> int:
        scaled = _scale_row(features, self.mean, self.stdev)
        return _nearest(scaled, self.centers) + 1

    def predict(self, rows: list[list[float]]) -> list[int]:
        return [self.predict_row(row) for row in rows]


def _scale(rows: list[list[float]]) -> tuple[list[list[float]], list[float], list[float]]:
    count = len(rows)
    dim = len(rows[0])
    mean = [sum(row[d] for row in rows) / max(1, count) for d in range(dim)]
    stdev = []
    for d in range(dim):
        variance = sum((row[d] - mean[d]) ** 2 for row in rows) / max(1, count - 1)
        value = math.sqrt(variance)
        stdev.append(1.0 if value < 1e-12 else value)
    scaled = [[(row[d] - mean[d]) / stdev[d] for d in range(dim)] for row in rows]
    return scaled, mean, stdev


def _scale_row(features: list[float], mean: list[float], stdev: list[float]) -> list[float]:
    return [(features[d] - mean[d]) / stdev[d] for d in range(len(features))]


def _distance2(left: list[float], right: list[float]) -> float:
    return sum((a - b) ** 2 for a, b in zip(left, right))


def _nearest(sample: list[float], centers: list[list[float]]) -> int:
    best = 0
    best_distance = float("inf")
    for index, center in enumerate(centers):
        distance = _distance2(sample, center)
        if distance < best_distance:
            best_distance = distance
            best = index
    return best


def _kmeans_pp(rows: list[list[float]], k: int, rng: random.Random) -> list[list[float]]:
    count = len(rows)
    first = rng.randrange(count)
    centers = [rows[first][:]]
    distances = [float("inf")] * count
    while len(centers) < k:
        total = 0.0
        for index, row in enumerate(rows):
            distances[index] = min(distances[index], _distance2(row, centers[-1]))
            total += distances[index]
        choice = first
        if total > 0.0:
            threshold = rng.random() * total
            for index, distance in enumerate(distances):
                threshold -= distance
                if threshold <= 0.0:
                    choice = index
                    break
        centers.append(rows[choice][:])
    return centers


def _fit_kmeans(rows, k, iterations, change_threshold, rng: random.Random) -> tuple[list[list[float]], int]:
    if len(rows) < k:
        raise ValueError("sample count is smaller than class count")
    centers = _kmeans_pp(rows, k, rng)
    labels = [-1] * len(rows)
    used = 0
    for iteration in range(iterations):
        changed = 0
        for index, row in enumerate(rows):
            label = _nearest(row, centers)
            if labels[index] != label:
                labels[index] = label
                changed += 1
        totals = [[0.0] * len(rows[0]) for _ in range(k)]
        counts = [0] * k
        for row, label in zip(rows, labels):
            counts[label] += 1
            for dim, value in enumerate(row):
                totals[label][dim] += value
        for label in range(k):
            if counts[label] == 0:
                centers[label] = rows[rng.randrange(len(rows))][:]
            else:
                centers[label] = [value / counts[label] for value in totals[label]]
        used = iteration + 1
        if changed / max(1, len(rows)) <= change_threshold:
            break
    return centers, used


def _remove_small(rows, centers, labels, minimum: int) -> tuple[list[list[float]], list[int]]:
    counts = [0] * len(centers)
    for label in labels:
        if 0 <= label < len(centers):
            counts[label] += 1
    mapping = []
    next_id = 0
    for count in counts:
        if count >= minimum:
            mapping.append(next_id)
            next_id += 1
        else:
            mapping.append(-1)
    if next_id == len(centers):
        return centers, labels
    if next_id == 0:
        return [], [-1] * len(labels)
    kept = [centers[index][:] for index, target in enumerate(mapping) if target >= 0]
    relabeled = [mapping[label] if 0 <= label < len(mapping) else -1 for label in labels]
    for index, label in enumerate(relabeled):
        if label < 0:
            relabeled[index] = _nearest(rows[index], kept)
    return kept, relabeled


def _recompute(rows, centers, labels) -> list[list[float]]:
    dim = len(rows[0])
    totals = [[0.0] * dim for _ in centers]
    counts = [0] * len(centers)
    for row, label in zip(rows, labels):
        if label < 0:
            label = _nearest(row, centers)
        counts[label] += 1
        for dim_index, value in enumerate(row):
            totals[label][dim_index] += value
    updated = []
    for index, center in enumerate(centers):
        if counts[index] == 0:
            updated.append(center[:])
        else:
            updated.append([value / counts[index] for value in totals[index]])
    return updated


def _split(rows, centers, labels, max_classes, split_std) -> list[list[float]]:
    if len(centers) >= max_classes:
        return centers
    dim = len(rows[0])
    counts = [0] * len(centers)
    variance = [[0.0] * dim for _ in centers]
    for row, label in zip(rows, labels):
        if label < 0 or label >= len(centers):
            continue
        counts[label] += 1
        for d in range(dim):
            diff = row[d] - centers[label][d]
            variance[label][d] += diff * diff
    expanded = [center[:] for center in centers]
    for label, center in enumerate(centers):
        if len(expanded) >= max_classes or counts[label] < 2:
            continue
        split_dim = 0
        largest = 0.0
        for d in range(dim):
            stddev = math.sqrt(variance[label][d] / (counts[label] - 1))
            if stddev > largest:
                largest = stddev
                split_dim = d
        if largest < split_std:
            continue
        delta = 0.5 * largest
        newborn = center[:]
        expanded[label][split_dim] -= delta
        newborn[split_dim] += delta
        expanded.append(newborn)
    return expanded


def _merge(centers, merge_distance, minimum_classes) -> list[list[float]]:
    current = [center[:] for center in centers]
    merged = True
    while merged:
        merged = False
        if len(current) <= minimum_classes:
            break
        for left in range(len(current)):
            for right in range(left + 1, len(current)):
                if _distance2(current[left], current[right]) > merge_distance * merge_distance:
                    continue
                current[left] = [
                    0.5 * (a + b) for a, b in zip(current[left], current[right])
                ]
                del current[right]
                merged = True
                break
            if merged:
                break
    return current


def fit_kmeans(
    rows: list[list[float]],
    classes: int = 5,
    *,
    max_iterations: int = 50,
    change_threshold: float = 0.001,
    seed: int = 12345,
) -> ClusterModel:
    scaled, mean, stdev = _scale(rows)
    centers, iterations = _fit_kmeans(
        scaled, classes, max_iterations, change_threshold, random.Random(seed),
    )
    return ClusterModel("kmeans", centers, mean, stdev, iterations)


def fit_isodata(
    rows: list[list[float]],
    *,
    initial_classes: int = 5,
    max_classes: int = 10,
    max_iterations: int = 50,
    min_cluster_size: int = 20,
    change_threshold: float = 0.001,
    merge_distance: float = 1.0,
    split_std: float = 1.0,
    seed: int = 12345,
) -> ClusterModel:
    if split_std <= 0 or merge_distance <= 0:
        raise ValueError("split standard deviation and merge distance must be positive")
    scaled, mean, stdev = _scale(rows)
    warmup = max(1, min(5, max_iterations))
    centers, _ = _fit_kmeans(
        scaled, initial_classes, warmup, change_threshold, random.Random(seed),
    )
    labels = [-1] * len(scaled)
    previous_changed = len(scaled)
    iterations = 0
    for iteration in range(max_iterations):
        changed = 0
        for index, row in enumerate(scaled):
            label = _nearest(row, centers)
            if labels[index] != label:
                labels[index] = label
                changed += 1
        centers, labels = _remove_small(scaled, centers, labels, min_cluster_size)
        if not centers:
            raise ValueError("all ISODATA classes were removed as too small")
        centers = _recompute(scaled, centers, labels)
        if iteration % 2 == 0:
            centers = _split(scaled, centers, labels, max_classes, split_std)
        else:
            centers = _merge(centers, merge_distance, 2)
        iterations = iteration + 1
        ratio = changed / max(1, len(scaled))
        if ratio <= change_threshold and previous_changed == changed:
            break
        previous_changed = changed
    return ClusterModel("isodata", centers, mean, stdev, iterations)
