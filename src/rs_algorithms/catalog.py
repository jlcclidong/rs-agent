"""Inventory of the remote-sensing operations found in this repository.

``ready`` operations are implemented in this package. Array formulas run on
Linux, macOS, and Windows. ``sixs`` runs the bundled Linux x86_64 6SV program,
or ``sixsV1.1`` from ``PATH`` on another system. ``external`` operations call
GDAL or OpenCV inside the desktop program. Re-coding those libraries here
would be a different algorithm.
"""

from __future__ import annotations

from . import (
    accuracy, atmosphere, bandmath, display, geometry, indices, landsat, mlc,
    mosaic, postprocess, radiometry, raster_ops, rpc_bias, sixs, stats, svm, unsupervised,
)


class AlgorithmUnavailable(RuntimeError):
    def __init__(self, name: str, reason: str, source: str):
        super().__init__(f"{name} 不能从这套可移植算法里直接调用：{reason}")
        self.name = name
        self.reason = reason
        self.source = source


def _external(name: str, reason: str, source: str) -> dict:
    return {"name": name, "status": "external", "reason": reason, "source": source, "run": None}


def _ready(name: str, summary: str, source: str, run) -> dict:
    return {"name": name, "status": "ready", "summary": summary, "source": source, "run": run}


CATALOG: dict[str, dict] = {
    "ndvi": _ready("ndvi", "NDVI block, including scale, offset, and the internal NaN sentinel",
                   "BuildTools/RemoteSensing/RSIndexCalculator.cpp", indices.compute_ndvi),
    "ndwi": _ready("ndwi", "NDWI = (Green - NIR) / (Green + NIR)",
                   "BuildTools/RemoteSensing/RSIndexCalculator.cpp",
                   lambda green, nir, nodata=-9999.0: indices.calc_ndwi(green, nir, nodata)),
    "evi": _ready("evi", "EVI with the desktop default coefficients",
                  "BuildTools/RemoteSensing/RSIndexCalculator.cpp", indices.calc_evi),
    "savi": _ready("savi", "SAVI with soil factor L",
                   "BuildTools/RemoteSensing/RSIndexCalculator.cpp", indices.calc_savi),
    "band_math": _ready("band_math", "Expression parser and per-pixel evaluation",
                        "BuildTools/RemoteSensing/BandMathParser.cpp", bandmath.evaluate),
    "radiometric_calibration": _ready(
        "radiometric_calibration", "DN * gain + offset, output NoData -9999",
        "BuildTools/RemoteSensing/RadiometricCalibration.cpp", radiometry.calibrate_band),
    "mlc_train": _ready("mlc_train", "Class mean, unbiased covariance, ridge, discriminant",
                        "BuildTools/RemoteSensing/MLCClassifier.cpp", mlc.train),
    "mlc_predict": _ready("mlc_predict", "Assign each pixel to the class with the largest discriminant",
                          "BuildTools/RemoteSensing/MLCClassifier.cpp", mlc.predict),
    "majority_filter": _ready("majority_filter", "Odd kernel majority filter, smaller class id wins ties",
                              "BuildTools/RemoteSensing/PostProcessing.cpp", postprocess.majority_filter),
    "remove_small_patches": _ready(
        "remove_small_patches", "Merge 4-connected patches below the size threshold into a neighbor class",
        "BuildTools/RemoteSensing/PostProcessing.cpp", postprocess.remove_small_patches),
    "accuracy": _ready("accuracy", "Confusion matrix, overall accuracy, kappa, user and producer accuracy",
                       "BuildTools/RemoteSensing/AccuracyEvaluation.cpp", accuracy.evaluate),
    "mosaic": _ready("mosaic", "Overwrite, average, maximum, and minimum on a shared grid",
                     "BuildTools/RemoteSensing/ImageMosaic.cpp", mosaic.blend),
    "feather": _ready("feather", "Distance-weighted blend; distances are city-block to invalid pixels",
                      "BuildTools/RemoteSensing/ImageMosaic.cpp", mosaic.blend_feather),
    "kmeans": _ready("kmeans", "Standardized k-means++",
                     "BuildTools/RemoteSensing/UnsupervisedClassification.cpp", unsupervised.fit_kmeans),
    "isodata": _ready("isodata", "ISODATA split and merge in standardized feature space",
                      "BuildTools/RemoteSensing/UnsupervisedClassification.cpp", unsupervised.fit_isodata),
    "stats": _ready("stats", "Mean, population standard deviation, min, max",
                    "BuildTools/RemoteSensing/RSStats.cpp", stats.calculate),
    "percentile": _ready("percentile", "Linear-interpolation percentile",
                         "BuildTools/RemoteSensing/RSStats.cpp", stats.percentile),
    "histogram": _ready("histogram", "Equal-width histogram",
                        "BuildTools/RemoteSensing/RSStats.cpp", stats.histogram),
    "clip": _ready("clip", "Pixel-window copy",
                   "BuildTools/RemoteSensing/ImageClip.h", raster_ops.clip_pixels),
    "select_bands": _ready("select_bands", "Reorder bands for composite output",
                           "BuildTools/RemoteSensing/BandProcessing.cpp", raster_ops.select_bands),
    "svm_standardize": _ready("svm_standardize", "OpenCV-style per-column mean and population standard deviation",
                              "BuildTools/RemoteSensing/SVMClassifier.cpp", svm.fit_standardization),
    "svm_train": _ready("svm_train", "OpenCV C_SVC when opencv-python is installed",
                        "BuildTools/RemoteSensing/SVMClassifier.cpp", svm.train),
    "atmospheric_landsat8_apply": _ready(
        "atmospheric_landsat8_apply",
        "Landsat-8: radiance = DN*gain+bias, then surface = (xa*L-xb)/(1+xc*y), scaled by 10000",
        "BuildTools/RemoteSensing/AtmosphericCorrection_Landsat8.cpp",
        atmosphere.apply_landsat8,
    ),
    "atmospheric_reflectance_apply": _ready(
        "atmospheric_reflectance_apply",
        "Sentinel-2 and GF: TOA = DN/10000, then the same xa/xb/xc surface formula",
        "BuildTools/RemoteSensing/AtmosphericCorrection_Sentinel.cpp",
        atmosphere.apply_reflectance,
    ),
    "sixs": _ready(
        "sixs",
        "Run 6SV 1.1 on one input text and return xa, xb, xc",
        "BuildTools/RemoteSensing/AtmosphericCorrection_Landsat8.cpp",
        sixs.run,
    ),
    "sixs_landsat8": _ready(
        "sixs_landsat8",
        "Landsat-8 spectral response and the desktop 6S input, then xa, xb, xc",
        "BuildTools/RemoteSensing/AtmosphericCorrection_Landsat8.cpp",
        sixs.landsat8,
    ),
    "atmospheric_landsat8": _external(
        "atmospheric_landsat8",
        "整景读写仍在桌面程序里。6S 系数用 sixs_landsat8，像元公式用 atmospheric_landsat8_apply。",
        "BuildTools/RemoteSensing/AtmosphericCorrection_Landsat8.cpp",
    ),
    "atmospheric_sentinel2": _external(
        "atmospheric_sentinel2",
        "整景读写仍在桌面程序里。把哨兵的 6S 输入文本交给 sixs，像元公式用 atmospheric_reflectance_apply。",
        "BuildTools/RemoteSensing/AtmosphericCorrection_Sentinel.cpp",
    ),
    "atmospheric_gf": _external(
        "atmospheric_gf",
        "整景读写仍在桌面程序里。高分的光谱响应来自外部配置，算完系数后用 atmospheric_reflectance_apply。",
        "BuildTools/RemoteSensing/AtmosphericCorrection_GF.cpp",
    ),
    "ortho_correction": _external(
        "ortho_correction",
        "正射使用 GDAL RPC/DEM 重采样，并可选参考影像匹配。几何模型在 GDAL 里。",
        "BuildTools/RemoteSensing/OrthoCorrection.cpp",
    ),
    "rpc_translation": _ready(
        "rpc_translation",
        "RPC bias translation: median residual, then median of inliers",
        "BuildTools/RemoteSensing/RPCRefinement.cpp",
        rpc_bias.fit_translation,
    ),
    "rpc_apply": _ready(
        "rpc_apply",
        "Apply the six-parameter bias: x' = a0 + a1*x + a2*y",
        "BuildTools/RemoteSensing/RPCRefinement.cpp",
        rpc_bias.apply_bias,
    ),
    "color_stretch": _ready(
        "color_stretch",
        "Min-max, 2-98 percent, and 2-stddev stretch with the four display ramps",
        "BuildTools/RemoteSensing/RSColorStretch.cpp",
        display.stretch_rgb,
    ),
    "point_in_polygon": _ready(
        "point_in_polygon",
        "Even-odd point-in-polygon test used by ROI sampling",
        "BuildTools/RemoteSensing/GeometryUtils.h",
        geometry.point_in_polygon,
    ),
    "landsat_band_role": _ready(
        "landsat_band_role",
        "Landsat 5/7/8/9 band number to spectral role",
        "BuildTools/RemoteSensing/LandsatMTL.cpp",
        landsat.band_role,
    ),
    "rpc_refinement": _external(
        "rpc_refinement",
        "相似变换和仿射变换调用 OpenCV RANSAC。平移模型已抽出为 rpc_translation。正射重采样仍在 GDAL。",
        "BuildTools/RemoteSensing/RPCRefinement.cpp",
    ),
    "reference_matching": _external(
        "reference_matching",
        "特征匹配和 RANSAC 参数写在 ReferenceImageMatcher 里，检测器来自 OpenCV。",
        "BuildTools/RemoteSensing/ReferenceImageMatcher.cpp",
    ),
}


def call(name: str, **kwargs):
    """Run one catalogued algorithm. External tools raise AlgorithmUnavailable."""
    try:
        entry = CATALOG[name]
    except KeyError as exc:
        known = ", ".join(sorted(CATALOG))
        raise KeyError(f"unknown algorithm {name}. Known: {known}") from exc
    if entry["status"] != "ready":
        raise AlgorithmUnavailable(name, entry["reason"], entry["source"])
    return entry["run"](**kwargs)


def describe() -> list[dict]:
    rows = []
    for entry in CATALOG.values():
        rows.append({
            "name": entry["name"],
            "status": entry["status"],
            "source": entry["source"],
            "summary": entry.get("summary") or entry.get("reason"),
        })
    return rows
