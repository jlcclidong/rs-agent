"""遥感工具函数。

这里只放普通 Python 函数。不要在本包中导入 Agent 或 pydantic_ai。
"""

from rs_agent.tools.atmosphere import (
    apply_landsat8_atmosphere,
    apply_reflectance_atmosphere,
    atmospheric_landsat8_scene,
    run_sixs,
    run_sixs_landsat8,
)
from rs_agent.tools.bandmath import band_math
from rs_agent.tools.catalog import list_algorithms
from rs_agent.tools.classify import (
    evaluate_accuracy_pairs,
    evaluate_accuracy_rasters,
    isodata_classify,
    kmeans_classify,
    majority_filter,
    mlc_predict,
    mlc_train,
    mlc_train_from_labels,
    remove_small_patches,
    svm_predict_raster,
    svm_standardize,
    svm_train,
)
from rs_agent.tools.geometry import (
    landsat_band_role,
    point_in_polygon,
    rpc_apply_bias,
    rpc_fit_translation,
)
from rs_agent.tools.indices import compute_evi, compute_ndvi, compute_ndwi, compute_savi
from rs_agent.tools.radiometry import radiometric_calibration
from rs_agent.tools.raster_ops import (
    clip_raster,
    color_stretch,
    feather_rasters,
    mosaic_rasters,
    raster_histogram,
    raster_percentile,
    raster_stats,
    select_raster_bands,
)
from rs_agent.tools.scene import (
    atmospheric_correction_gf,
    atmospheric_correction_landsat8,
    atmospheric_correction_sentinel2,
    match_reference_image,
    orthorectify,
    orthorectify_and_register,
    refine_with_gcps,
)

TOOLS = [
    compute_ndvi,
    compute_ndwi,
    compute_evi,
    compute_savi,
    radiometric_calibration,
    band_math,
    mlc_train,
    mlc_train_from_labels,
    mlc_predict,
    kmeans_classify,
    isodata_classify,
    majority_filter,
    remove_small_patches,
    evaluate_accuracy_rasters,
    evaluate_accuracy_pairs,
    svm_standardize,
    svm_train,
    svm_predict_raster,
    mosaic_rasters,
    feather_rasters,
    clip_raster,
    select_raster_bands,
    raster_stats,
    raster_percentile,
    raster_histogram,
    color_stretch,
    run_sixs,
    run_sixs_landsat8,
    apply_landsat8_atmosphere,
    apply_reflectance_atmosphere,
    atmospheric_landsat8_scene,
    landsat_band_role,
    point_in_polygon,
    rpc_fit_translation,
    rpc_apply_bias,
    atmospheric_correction_landsat8,
    atmospheric_correction_sentinel2,
    atmospheric_correction_gf,
    orthorectify,
    match_reference_image,
    refine_with_gcps,
    orthorectify_and_register,
    list_algorithms,
]

__all__ = [tool.__name__ for tool in TOOLS] + ["TOOLS"]
