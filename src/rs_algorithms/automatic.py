"""先做基准正射，再自动匹配并改正地理参考。

对应 OrthoCorrection::RunWithAutomaticRefinement。桌面在非 Win64 构建里直接拒绝，
这里在 Linux 上执行同一套步骤。没有外部检查点时，独立点精度只作内部质量控制。
"""

from __future__ import annotations

import math
from pathlib import Path

from .matching import reference_matching
from .ortho import ortho_correction
from .refinement import rpc_refinement


def automatic_refinement(
    input_path: str,
    reference_path: str,
    dem_path: str,
    output_path: str,
    resolution: float = 0.0,
    resample: str = "bilinear",
    dem_height_datum: str = "ellipsoidal",
    model: str = "translation",
    keep_baseline: bool = True,
    require_improvement: bool = True,
    minimum_improvement_percent: float = 1.0,
    **matching_options,
) -> dict:
    """正射后用参考影像自动配准。改进不足时删除未通过检查的结果。"""
    if not reference_path or not Path(reference_path).is_file():
        raise ValueError("自动配准需要有效的参考影像")
    destination = Path(output_path)
    if destination.exists():
        raise ValueError(f"自动配准输出已经存在：{output_path}")
    baseline = destination.with_name(f"{destination.stem}_auto_baseline.tif")
    if baseline.exists():
        baseline.unlink()
    ortho_correction(
        input_path,
        dem_path,
        str(baseline),
        resolution=resolution,
        reference_path=reference_path,
        resample=resample,
        dem_height_datum=dem_height_datum,
        remove_black_edge=False,
    )
    try:
        matched = reference_matching(str(baseline), reference_path, **matching_options)
        minimum_adjustment = max(
            6,
            int(matching_options.get("minimum_adjustment_points", 10)),
        )
        minimum_independent = max(
            5,
            int(matching_options.get("minimum_independent_points", 5)),
        )
        refined = rpc_refinement(
            str(baseline),
            reference_path,
            output_path,
            points=matched["points"],
            model=model,
            minimum_adjustment_points=minimum_adjustment,
            minimum_independent_points=minimum_independent,
        )
        baseline_rmse = refined["baseline_accuracy"]["rmse_2d"]
        refined_rmse = refined["refined_accuracy"]["rmse_2d"]
        if not math.isfinite(baseline_rmse) or not math.isfinite(refined_rmse) or baseline_rmse <= 0:
            destination.unlink(missing_ok=True)
            raise ValueError("自动配准精度无效")
        if refined_rmse >= baseline_rmse:
            destination.unlink(missing_ok=True)
            raise ValueError(
                f"自动配准没有改善独立点精度：基准 {baseline_rmse}，改正后 {refined_rmse}"
            )
        improvement = (baseline_rmse - refined_rmse) / baseline_rmse * 100.0
        if require_improvement and improvement < minimum_improvement_percent:
            destination.unlink(missing_ok=True)
            raise ValueError(f"独立点精度改善不足：{improvement:.3f}%")
        refined["matching"] = {key: value for key, value in matched.items() if key != "points"}
        refined["improvement_percent"] = improvement
        refined["internal_check_only"] = True
    except Exception:
        destination.unlink(missing_ok=True)
        if not keep_baseline:
            baseline.unlink(missing_ok=True)
        raise
    if not keep_baseline:
        baseline.unlink(missing_ok=True)
        refined["baseline_image"] = ""
    return refined
