"""参考影像自动匹配：SIFT、比例检验、双向一致、RANSAC 和空间网格。

默认参数来自 AutomaticMatchingOptions。桌面把这条流程限制在 Win64，
是因为当时只有那里链接了 OpenCV；算法本身在这里用同一套 OpenCV 调用。
"""

from __future__ import annotations

import math

import cv2
import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.warp import reproject, transform as warp_transform

from .refinement import map_to_pixel, pixel_to_map

DEFAULT_MATCHING = {
    "baseline_band": 1,
    "reference_band": 1,
    "maximum_features": 8000,
    "maximum_matching_dimension": 4000,
    "ratio_threshold": 0.75,
    "random_seed": 20260804,
    "geometric_ransac_threshold_pixels": 3.0,
    "geometric_ransac_confidence": 0.995,
    "geometric_ransac_maximum_iterations": 5000,
    "grid_rows": 5,
    "grid_columns": 5,
    "maximum_points_per_grid": 3,
    "minimum_occupied_grid_cells": 8,
    "minimum_matches_after_filtering": 20,
    "minimum_ransac_inlier_ratio": 0.35,
    "independent_fraction": 0.25,
    "minimum_adjustment_points": 10,
    "minimum_independent_points": 5,
    "create_internal_holdout": True,
}


def reference_matching(baseline_path: str, reference_path: str, **options) -> dict:
    """把参考影像对齐到 baseline 的匹配网格后提取同名点。"""
    settings = dict(DEFAULT_MATCHING)
    settings.update({key: value for key, value in options.items() if value is not None})
    _validate_options(settings)
    cv2.setRNGSeed(int(settings["random_seed"]))
    with rasterio.open(baseline_path) as baseline, rasterio.open(reference_path) as reference:
        if settings["baseline_band"] > baseline.count or settings["reference_band"] > reference.count:
            raise ValueError("自动匹配波段不存在")
        if baseline.crs is None or reference.crs is None:
            raise ValueError("baseline 或参考影像缺少坐标系")
        width, height, scale_x, scale_y, matching_transform = _matching_geometry(
            baseline, int(settings["maximum_matching_dimension"])
        )
        baseline_values = _read_resampled(baseline, int(settings["baseline_band"]), height, width)
        reference_values = _aligned_reference(
            reference, baseline, int(settings["reference_band"]), width, height, matching_transform
        )
        baseline_byte, baseline_mask = _stretch(baseline_values, baseline.nodata)
        reference_byte, reference_mask = _stretch(reference_values, float("nan"))
        sift = cv2.SIFT_create(nfeatures=int(settings["maximum_features"]))
        baseline_points, baseline_desc = sift.detectAndCompute(baseline_byte, baseline_mask)
        reference_points, reference_desc = sift.detectAndCompute(reference_byte, reference_mask)
        if baseline_desc is None or reference_desc is None or len(baseline_desc) == 0 or len(reference_desc) == 0:
            raise ValueError("SIFT 未能提取有效描述子")
        forward = _ratio_matches(baseline_desc, reference_desc, float(settings["ratio_threshold"]))
        reverse = _ratio_matches(reference_desc, baseline_desc, float(settings["ratio_threshold"]))
        mutual = _mutual(forward, reverse)
        if len(mutual) < 3:
            raise ValueError("比例检验和双向匹配后同名点不足")
        matching_scale = (scale_x + scale_y) / 2.0
        threshold = max(1.5, float(settings["geometric_ransac_threshold_pixels"]) / matching_scale)
        inliers = _ransac(
            mutual,
            baseline_points,
            reference_points,
            threshold,
            int(settings["geometric_ransac_maximum_iterations"]),
            float(settings["geometric_ransac_confidence"]),
        )
        ratio = 0.0 if not mutual else len(inliers) / len(mutual)
        if ratio < float(settings["minimum_ransac_inlier_ratio"]):
            raise ValueError("自动匹配 RANSAC 内点比例过低")
        selected, occupied = _spatial_filter(inliers, baseline_points, width, height, settings)
        if occupied < int(settings["minimum_occupied_grid_cells"]):
            raise ValueError("自动匹配点空间覆盖不足")
        if len(selected) < int(settings["minimum_matches_after_filtering"]):
            raise ValueError("空间筛选后的自动匹配点数量不足")
        points = _to_refinement_points(
            selected, baseline_points, reference_points, scale_x, scale_y,
            matching_transform, baseline, reference,
        )
        if len(points) < int(settings["minimum_matches_after_filtering"]):
            raise ValueError("坐标转换后的自动匹配点数量不足")
        if settings["create_internal_holdout"]:
            _assign_roles(points, settings)
        else:
            if len(points) < int(settings["minimum_adjustment_points"]):
                raise ValueError("自动匹配 Adjustment 点数量不足")
            for point in points:
                point["role"] = "adjustment"
    adjustment = sum(point["role"] == "adjustment" for point in points)
    independent = len(points) - adjustment
    return {
        "points": points,
        "baseline_keypoint_count": len(baseline_points),
        "reference_keypoint_count": len(reference_points),
        "forward_ratio_match_count": len(forward),
        "mutual_match_count": len(mutual),
        "ransac_inlier_count": len(inliers),
        "ransac_inlier_ratio": ratio,
        "occupied_grid_cell_count": occupied,
        "final_point_count": len(points),
        "adjustment_point_count": adjustment,
        "independent_point_count": independent,
    }


def _validate_options(options: dict) -> None:
    if not 0.0 < float(options["ratio_threshold"]) < 1.0:
        raise ValueError("ratio_threshold 必须在 0 和 1 之间")
    if int(options["grid_rows"]) < 2 or int(options["grid_columns"]) < 2:
        raise ValueError("空间网格至少为 2 行 2 列")
    if int(options["minimum_independent_points"]) < 3 and options["create_internal_holdout"]:
        raise ValueError("Independent 最少点数过小")


def _matching_geometry(dataset, maximum_dimension: int):
    reduction = max(1.0, max(dataset.width, dataset.height) / maximum_dimension)
    width = max(1, int(round(dataset.width / reduction)))
    height = max(1, int(round(dataset.height / reduction)))
    scale_x = dataset.width / width
    scale_y = dataset.height / height
    transform = dataset.transform
    matching = rasterio.Affine(
        transform.a * scale_x,
        transform.b * scale_y,
        transform.c,
        transform.d * scale_x,
        transform.e * scale_y,
        transform.f,
    )
    return width, height, scale_x, scale_y, matching


def _read_resampled(dataset, band: int, height: int, width: int) -> np.ndarray:
    return dataset.read(band, out_shape=(height, width), resampling=Resampling.nearest).astype(np.float32)


def _aligned_reference(reference, baseline, band: int, width: int, height: int, matching_transform) -> np.ndarray:
    destination = np.full((height, width), np.nan, dtype=np.float32)
    reproject(
        source=rasterio.band(reference, band),
        destination=destination,
        src_transform=reference.transform,
        src_crs=reference.crs,
        dst_transform=matching_transform,
        dst_crs=baseline.crs,
        src_nodata=reference.nodata,
        dst_nodata=np.nan,
        resampling=Resampling.bilinear,
        num_threads=2,
    )
    return destination


def _stretch(values: np.ndarray, nodata) -> tuple[np.ndarray, np.ndarray]:
    flat = values.reshape(-1).astype(np.float64)
    has_nodata = nodata is not None and not (isinstance(nodata, float) and math.isnan(float(nodata)))
    sentinel = float(nodata) if has_nodata else None
    step = max(1, flat.size // 1_000_000)
    valid = []
    for value in flat[::step]:
        if math.isfinite(value) and not (has_nodata and value == sentinel):
            valid.append(float(value))
    if len(valid) < 100:
        raise ValueError("匹配影像有效像元过少")
    low = _nth(valid, 0.02)
    high = _nth(valid, 0.98)
    if not high > low:
        raise ValueError("匹配影像灰度范围无效")
    image = np.zeros(flat.shape, dtype=np.uint8)
    mask = np.zeros(flat.shape, dtype=np.uint8)
    for index, value in enumerate(flat):
        finite = math.isfinite(value) and not (has_nodata and value == sentinel)
        if not finite:
            continue
        normalized = min(1.0, max(0.0, (value - low) / (high - low)))
        image[index] = int(round(normalized * 255.0))
        mask[index] = 255
    return image.reshape(values.shape), mask.reshape(values.shape)


def _nth(values: list[float], probability: float) -> float:
    index = min(len(values) - 1, int(probability * (len(values) - 1)))
    return float(np.partition(np.asarray(values, dtype=np.float64), index)[index])


def _ratio_matches(query, train, threshold: float) -> list[dict]:
    matcher = cv2.BFMatcher(cv2.NORM_L2, crossCheck=False)
    pairs = matcher.knnMatch(query, train, k=2)
    result = []
    for neighbours in pairs:
        if len(neighbours) < 2 or neighbours[1].distance <= 0:
            continue
        ratio = neighbours[0].distance / neighbours[1].distance
        if ratio < threshold:
            result.append({
                "query": neighbours[0].queryIdx,
                "train": neighbours[0].trainIdx,
                "ratio": float(ratio),
            })
    return result


def _mutual(forward: list[dict], reverse: list[dict]) -> list[dict]:
    lookup = {(item["train"], item["query"]): item["ratio"] for item in reverse}
    result = []
    for item in forward:
        key = (item["query"], item["train"])
        if key in lookup:
            result.append({**item, "ratio": max(item["ratio"], lookup[key])})
    return result


def _ransac(matches, baseline_points, reference_points, threshold, iterations, confidence) -> list[dict]:
    if len(matches) < 3:
        return []
    source = np.array([baseline_points[item["query"]].pt for item in matches], dtype=np.float64)
    target = np.array([reference_points[item["train"]].pt for item in matches], dtype=np.float64)
    _matrix, mask = cv2.estimateAffinePartial2D(
        source,
        target,
        method=cv2.RANSAC,
        ransacReprojThreshold=threshold,
        maxIters=iterations,
        confidence=confidence,
        refineIters=10,
    )
    if mask is None:
        return []
    return [item for item, flag in zip(matches, mask.reshape(-1)) if flag]


def _spatial_filter(matches, keypoints, width, height, options) -> tuple[list[dict], int]:
    cells: dict[int, list[dict]] = {}
    columns = int(options["grid_columns"])
    rows = int(options["grid_rows"])
    for item in matches:
        point = keypoints[item["query"]].pt
        column = min(columns - 1, max(0, int(point[0] / max(1, width) * columns)))
        row = min(rows - 1, max(0, int(point[1] / max(1, height) * rows)))
        cell = row * columns + column
        item = {**item, "cell": cell}
        cells.setdefault(cell, []).append(item)
    selected = []
    keep = int(options["maximum_points_per_grid"])
    for cell_matches in cells.values():
        ordered = sorted(cell_matches, key=lambda candidate: candidate["ratio"])
        selected.extend(ordered[:keep])
    selected.sort(key=lambda candidate: (candidate["cell"], candidate["ratio"]))
    return selected, len(cells)


def _to_refinement_points(matches, baseline_points, reference_points, scale_x, scale_y, matching_transform, baseline, reference):
    points = []
    for index, item in enumerate(matches, start=1):
        baseline_point = baseline_points[item["query"]].pt
        reference_point = reference_points[item["train"]].pt
        map_x, map_y = pixel_to_map(matching_transform, float(reference_point[0]), float(reference_point[1]))
        if baseline.crs != reference.crs:
            transformed_x, transformed_y = warp_transform(baseline.crs, reference.crs, [map_x], [map_y])
            map_x, map_y = float(transformed_x[0]), float(transformed_y[0])
        reference_pixel, reference_line = map_to_pixel(reference.transform, map_x, map_y)
        if (
            reference_pixel < 0
            or reference_line < 0
            or reference_pixel > reference.width - 1
            or reference_line > reference.height - 1
        ):
            continue
        points.append({
            "id": index,
            "name": f"AUTO_{index}",
            "role": "adjustment",
            "ortho_pixel": (float(baseline_point[0]) + 0.5) * scale_x - 0.5,
            "ortho_line": (float(baseline_point[1]) + 0.5) * scale_y - 0.5,
            "reference_pixel": float(reference_pixel),
            "reference_line": float(reference_line),
            "score": 1.0 - float(item["ratio"]),
            "inlier": True,
        })
    return points


def _assign_roles(points: list[dict], options: dict) -> None:
    total = len(points)
    independent_count = max(
        int(options["minimum_independent_points"]),
        int(round(total * float(options["independent_fraction"]))),
    )
    independent_count = min(independent_count, total - int(options["minimum_adjustment_points"]))
    if independent_count < int(options["minimum_independent_points"]):
        raise ValueError("自动匹配点不足以划分 Adjustment/Independent")
    chosen = set()
    for index in range(independent_count):
        chosen.add(min(total - 1, int(math.floor((index + 0.5) * total / independent_count))))
    for index, point in enumerate(points):
        point["role"] = "independent" if index in chosen else "adjustment"
