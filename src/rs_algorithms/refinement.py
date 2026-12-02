"""RPC 偏差模型、GCP CSV 和只改正地理参考的纠偏。

平移、相似和仿射都对齐 RPCRefinement.cpp。相似和仿射使用 OpenCV RANSAC，
并先减去点集中心，再把局部平移换回全局六参数。
"""

from __future__ import annotations

import csv
import math
import shutil
from pathlib import Path

import numpy as np
import rasterio
from rasterio.transform import Affine
from rasterio.warp import transform as warp_transform


def _median(values: list[float]) -> float:
    if not values:
        raise ValueError("无法计算空数组的中位数")
    ordered = sorted(values)
    middle = len(ordered) // 2
    if len(ordered) % 2 == 0:
        return (ordered[middle - 1] + ordered[middle]) / 2.0
    return ordered[middle]


def _percentile(values: list[float], probability: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    position = probability * (len(ordered) - 1)
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    fraction = position - lower
    return ordered[lower] * (1.0 - fraction) + ordered[upper] * fraction


def parse_role(value: str) -> str:
    text = value.strip().lower()
    if text in {"adjustment", "adjust", "a"}:
        return "adjustment"
    if text in {"independent", "check", "i"}:
        return "independent"
    raise ValueError(f"未知 GCP role：{value}")


def load_gcp_csv(path: str) -> list[dict]:
    """读取 id,name,role,ortho_pixel,ortho_line,reference_pixel,reference_line,score。"""
    with Path(path).open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None:
            raise ValueError("GCP CSV 是空文件")
        fields = {name.strip().lower(): name for name in reader.fieldnames}
        required = ["id", "name", "role", "ortho_pixel", "ortho_line", "reference_pixel", "reference_line"]
        for name in required:
            if name not in fields:
                raise ValueError(f"GCP CSV 缺少字段：{name}")
        points = []
        for row in reader:
            if not row or str(next(iter(row.values())) or "").strip().startswith("#"):
                continue
            if not any((value or "").strip() for value in row.values()):
                continue
            point = {
                "id": int(row[fields["id"]].strip()),
                "name": row[fields["name"]].strip(),
                "role": parse_role(row[fields["role"]]),
                "ortho_pixel": float(row[fields["ortho_pixel"]].strip()),
                "ortho_line": float(row[fields["ortho_line"]].strip()),
                "reference_pixel": float(row[fields["reference_pixel"]].strip()),
                "reference_line": float(row[fields["reference_line"]].strip()),
                "score": 1.0,
                "inlier": True,
            }
            if "score" in fields and row[fields["score"]].strip():
                point["score"] = float(row[fields["score"]].strip())
            points.append(point)
    if not points:
        raise ValueError("GCP CSV 没有任何有效控制点")
    return points


def pixel_to_map(transform: Affine, pixel: float, line: float) -> tuple[float, float]:
    """像元索引 0 表示第一个像元中心，因此先加 0.5 再套仿射变换。"""
    return transform @ (pixel + 0.5, line + 0.5)


def map_to_pixel(transform: Affine, map_x: float, map_y: float) -> tuple[float, float]:
    column, row = (~transform) @ (map_x, map_y)
    return column - 0.5, row - 0.5


def fit_bias(points: list[dict], model: str, threshold: float, confidence: float = 0.99, maximum_iterations: int = 3000) -> list[float]:
    """拟合六参数。threshold 的单位是地图坐标。"""
    if model not in {"translation", "similarity", "affine"}:
        raise ValueError("偏差模型只能是 translation、similarity 或 affine")
    adjustment = [point for point in points if point.get("role", "adjustment") == "adjustment"]
    minimum = 1 if model == "translation" else 3
    if len(adjustment) < minimum:
        raise ValueError("参与拟合的 adjustment GCP 数量不足")
    if model == "translation":
        delta_x = [point["reference_x"] - point["ortho_x"] for point in adjustment]
        delta_y = [point["reference_y"] - point["ortho_y"] for point in adjustment]
        shift_x = _median(delta_x)
        shift_y = _median(delta_y)
        for point, dx, dy in zip(adjustment, delta_x, delta_y):
            point["inlier"] = math.hypot(dx - shift_x, dy - shift_y) <= threshold
        inliers = [point for point in adjustment if point["inlier"]]
        if not inliers:
            raise ValueError("平移模型没有通过阈值检查的 adjustment GCP")
        return [
            _median([point["reference_x"] - point["ortho_x"] for point in inliers]),
            1.0,
            0.0,
            _median([point["reference_y"] - point["ortho_y"] for point in inliers]),
            0.0,
            1.0,
        ]
    import cv2

    count = float(len(adjustment))
    source_center_x = sum(point["ortho_x"] for point in adjustment) / count
    source_center_y = sum(point["ortho_y"] for point in adjustment) / count
    target_center_x = sum(point["reference_x"] for point in adjustment) / count
    target_center_y = sum(point["reference_y"] for point in adjustment) / count
    source = np.array(
        [[point["ortho_x"] - source_center_x, point["ortho_y"] - source_center_y] for point in adjustment],
        dtype=np.float64,
    )
    target = np.array(
        [[point["reference_x"] - target_center_x, point["reference_y"] - target_center_y] for point in adjustment],
        dtype=np.float64,
    )
    estimator = cv2.estimateAffinePartial2D if model == "similarity" else cv2.estimateAffine2D
    matrix, inlier_mask = estimator(
        source,
        target,
        method=cv2.RANSAC,
        ransacReprojThreshold=float(threshold),
        maxIters=int(maximum_iterations),
        confidence=float(confidence),
        refineIters=10,
    )
    if matrix is None or matrix.shape != (2, 3):
        raise ValueError("RANSAC 无法求解稳定的相似或仿射模型")
    matrix = np.asarray(matrix, dtype=np.float64)
    global_x = target_center_x + matrix[0, 2] - matrix[0, 0] * source_center_x - matrix[0, 1] * source_center_y
    global_y = target_center_y + matrix[1, 2] - matrix[1, 0] * source_center_x - matrix[1, 1] * source_center_y
    if inlier_mask is None:
        flags = [True] * len(adjustment)
    else:
        flags = [bool(inlier_mask[index, 0]) for index in range(len(adjustment))]
    for point, flag in zip(adjustment, flags):
        point["inlier"] = flag
    return [float(global_x), float(matrix[0, 0]), float(matrix[0, 1]), float(global_y), float(matrix[1, 0]), float(matrix[1, 1])]


def apply_bias(parameters: list[float], x_value: float, y_value: float) -> tuple[float, float]:
    if len(parameters) != 6 or not math.isfinite(x_value) or not math.isfinite(y_value):
        raise ValueError("偏差模型需要六个有限参数")
    out_x = parameters[0] + parameters[1] * x_value + parameters[2] * y_value
    out_y = parameters[3] + parameters[4] * x_value + parameters[5] * y_value
    if not math.isfinite(out_x) or not math.isfinite(out_y):
        raise ValueError("偏差模型结果不是有限数")
    return out_x, out_y


def accuracy_metrics(errors_x: list[float], errors_y: list[float]) -> dict:
    if not errors_x or len(errors_x) != len(errors_y):
        raise ValueError("独立检查点数量为 0，无法计算精度")
    count = float(len(errors_x))
    sum_x = sum(errors_x)
    sum_y = sum(errors_y)
    sum_square_x = sum(value * value for value in errors_x)
    sum_square_y = sum(value * value for value in errors_y)
    magnitudes = [math.hypot(x_value, y_value) for x_value, y_value in zip(errors_x, errors_y)]
    return {
        "point_count": len(errors_x),
        "mean_error_x": sum_x / count,
        "mean_error_y": sum_y / count,
        "rmse_x": math.sqrt(sum_square_x / count),
        "rmse_y": math.sqrt(sum_square_y / count),
        "rmse_2d": math.sqrt((sum_square_x + sum_square_y) / count),
        "maximum_error": max(magnitudes),
        "ce90": _percentile(magnitudes, 0.90),
        "ce95": _percentile(magnitudes, 0.95),
    }


def _project_points(points: list[dict], baseline_path: str, reference_path: str) -> None:
    with rasterio.open(baseline_path) as baseline, rasterio.open(reference_path) as reference:
        if baseline.crs is None or reference.crs is None:
            raise ValueError("正射结果或参考影像缺少坐标系")
        for point in points:
            if not (0 <= point["ortho_pixel"] <= baseline.width - 1 and 0 <= point["ortho_line"] <= baseline.height - 1):
                raise ValueError(f"GCP 超出第一阶段正射影像范围，ID={point['id']}")
            if not (
                0 <= point["reference_pixel"] <= reference.width - 1
                and 0 <= point["reference_line"] <= reference.height - 1
            ):
                raise ValueError(f"GCP 超出参考影像范围，ID={point['id']}")
            point["ortho_x"], point["ortho_y"] = pixel_to_map(baseline.transform, point["ortho_pixel"], point["ortho_line"])
            reference_x, reference_y = pixel_to_map(
                reference.transform, point["reference_pixel"], point["reference_line"]
            )
            if baseline.crs != reference.crs:
                transformed_x, transformed_y = warp_transform(
                    reference.crs, baseline.crs, [reference_x], [reference_y]
                )
                reference_x, reference_y = transformed_x[0], transformed_y[0]
            point["reference_x"] = float(reference_x)
            point["reference_y"] = float(reference_y)


def _corrected_transform(transform: Affine, parameters: list[float]) -> Affine:
    origin_x, origin_y = apply_bias(parameters, transform.c, transform.f)
    column_x, column_y = apply_bias(parameters, transform.c + transform.a, transform.f + transform.d)
    row_x, row_y = apply_bias(parameters, transform.c + transform.b, transform.f + transform.e)
    return Affine(
        column_x - origin_x,
        row_x - origin_x,
        origin_x,
        column_y - origin_y,
        row_y - origin_y,
        origin_y,
    )


def rpc_refinement(
    baseline_path: str,
    reference_path: str,
    output_path: str,
    gcp_csv: str = "",
    points: list[dict] | None = None,
    model: str = "translation",
    ransac_threshold_pixels: float = 2.0,
    ransac_confidence: float = 0.99,
    ransac_maximum_iterations: int = 3000,
    minimum_adjustment_points: int = 6,
    minimum_independent_points: int = 5,
    resample_corrected_image: bool = False,
) -> dict:
    """用 GCP 改正第一阶段正射结果的地理参考。默认不第二次重采样。"""
    if Path(output_path).exists():
        raise ValueError(f"纠偏输出已经存在：{output_path}")
    if not Path(baseline_path).is_file():
        raise ValueError(f"第一阶段正射结果不存在：{baseline_path}")
    if not Path(reference_path).is_file():
        raise ValueError(f"参考影像不存在：{reference_path}")
    control = load_gcp_csv(gcp_csv) if gcp_csv else [dict(point) for point in (points or [])]
    if not control:
        raise ValueError("没有控制点")
    _project_points(control, baseline_path, reference_path)
    adjustment_count = sum(point["role"] == "adjustment" for point in control)
    independent_count = sum(point["role"] == "independent" for point in control)
    if adjustment_count < minimum_adjustment_points:
        raise ValueError(f"Adjustment GCP 数量不足，至少需要 {minimum_adjustment_points}")
    if independent_count < minimum_independent_points:
        raise ValueError(f"Independent GCP 数量不足，至少需要 {minimum_independent_points}")
    with rasterio.open(baseline_path) as baseline:
        resolution = (
            math.hypot(baseline.transform.a, baseline.transform.d)
            + math.hypot(baseline.transform.b, baseline.transform.e)
        ) / 2.0
    parameters = fit_bias(
        control,
        model,
        ransac_threshold_pixels * resolution,
        ransac_confidence,
        ransac_maximum_iterations,
    )
    inlier_count = sum(point["role"] == "adjustment" and point.get("inlier", False) for point in control)
    minimum_model = {"translation": 3, "similarity": 4, "affine": 6}[model]
    minimum_robust = max(minimum_model, math.ceil(adjustment_count * 0.5))
    if inlier_count < minimum_robust:
        raise ValueError(f"有效 Adjustment GCP 过少：{inlier_count}，至少需要 {minimum_robust}")
    for point in control:
        point["baseline_residual_x"] = point["ortho_x"] - point["reference_x"]
        point["baseline_residual_y"] = point["ortho_y"] - point["reference_y"]
        corrected_x, corrected_y = apply_bias(parameters, point["ortho_x"], point["ortho_y"])
        point["corrected_x"] = corrected_x
        point["corrected_y"] = corrected_y
        point["corrected_residual_x"] = corrected_x - point["reference_x"]
        point["corrected_residual_y"] = corrected_y - point["reference_y"]
    independent = [point for point in control if point["role"] == "independent"]
    baseline_accuracy = accuracy_metrics(
        [point["baseline_residual_x"] for point in independent],
        [point["baseline_residual_y"] for point in independent],
    )
    refined_accuracy = accuracy_metrics(
        [point["corrected_residual_x"] for point in independent],
        [point["corrected_residual_y"] for point in independent],
    )
    if resample_corrected_image:
        raise ValueError("当前只实现桌面默认的地理参考改正，不进行第二次重采样")
    shutil.copyfile(baseline_path, output_path)
    with rasterio.open(output_path, "r+") as dataset:
        dataset.transform = _corrected_transform(dataset.transform, parameters)
    return {
        "success": True,
        "baseline_image": baseline_path,
        "refined_image": output_path,
        "model": model,
        "parameters": parameters,
        "adjustment_point_count": adjustment_count,
        "adjustment_inlier_count": inlier_count,
        "independent_point_count": independent_count,
        "baseline_accuracy": baseline_accuracy,
        "refined_accuracy": refined_accuracy,
    }
