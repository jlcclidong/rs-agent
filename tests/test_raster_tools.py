"""栅格读写和算法工具测试。不调用大模型。"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
import rasterio
from rasterio.transform import Affine
from rasterio.windows import Window
from rasterio.windows import transform as window_transform

from rs_algorithms import CATALOG, call
from rs_algorithms.radiometry import LANDSAT_C2_SR_GAIN, LANDSAT_C2_SR_OFFSET
from rs_agent.io.jsondata import dump_json
from rs_agent.io.raster import assert_same_grid, read_band
from rs_agent.tools.atmosphere import (
    apply_landsat8_atmosphere,
    apply_reflectance_atmosphere,
    atmospheric_landsat8_scene,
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
from rs_agent.tools.geometry import landsat_band_role, point_in_polygon, rpc_apply_bias, rpc_fit_translation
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
from tests.raster_factory import CRS_UTM, TRANSFORM, write_tif


def test_float_ndvi_matches_algorithm_and_keeps_georeference(tmp_path: Path) -> None:
    red = np.array([[0.2, 0.0], [0.4, np.nan]], dtype=np.float32)
    nir = np.array([[0.6, 0.1], [0.4, 0.2]], dtype=np.float32)
    red_path = write_tif(tmp_path / "red.tif", red)
    nir_path = write_tif(tmp_path / "nir.tif", nir)
    output = compute_ndvi(red_path, nir_path, str(tmp_path / "ndvi.tif"))
    expected = call(
        "ndvi",
        red=red.reshape(-1).tolist(),
        nir=nir.reshape(-1).tolist(),
        input_nodata=float("nan"),
        output_nodata=-9999.0,
    )
    with rasterio.open(output) as dataset:
        assert dataset.crs == CRS_UTM
        assert dataset.transform == TRANSFORM
        assert dataset.nodata == pytest.approx(-9999.0)
        assert dataset.descriptions[0] == "NDVI"
        actual = dataset.read(1)
    np.testing.assert_allclose(actual.reshape(-1), np.asarray(expected, dtype=np.float32), rtol=0, atol=0)


def test_integer_index_requires_calibration_confirmation(tmp_path: Path) -> None:
    red = write_tif(tmp_path / "red.tif", np.array([[8000, 0]], dtype=np.uint16), nodata=0)
    nir = write_tif(tmp_path / "nir.tif", np.array([[12000, 0]], dtype=np.uint16), nodata=0)
    with pytest.raises(ValueError, match="辐射定标"):
        compute_ndvi(red, nir, str(tmp_path / "ndvi.tif"))


def test_integer_ndvi_uses_confirmed_scale_and_offset(tmp_path: Path) -> None:
    red_values = np.array([[8000, 0]], dtype=np.uint16)
    nir_values = np.array([[12000, 0]], dtype=np.uint16)
    red = write_tif(tmp_path / "red.tif", red_values, nodata=0)
    nir = write_tif(tmp_path / "nir.tif", nir_values, nodata=0)
    output = compute_ndvi(
        red,
        nir,
        str(tmp_path / "ndvi.tif"),
        scale=LANDSAT_C2_SR_GAIN,
        offset=LANDSAT_C2_SR_OFFSET,
        calibration_confirmed=True,
    )
    expected = call(
        "ndvi",
        red=[8000.0, 0.0],
        nir=[12000.0, 0.0],
        scale=LANDSAT_C2_SR_GAIN,
        offset=LANDSAT_C2_SR_OFFSET,
        input_nodata=0.0,
        output_nodata=-9999.0,
    )
    with rasterio.open(output) as dataset:
        actual = dataset.read(1).reshape(-1)
    np.testing.assert_allclose(actual, np.asarray(expected, dtype=np.float32), rtol=0, atol=0)
    assert actual[1] == np.float32(-9999.0)


def test_other_indices_write_georeferenced_results(tmp_path: Path) -> None:
    blue = write_tif(tmp_path / "blue.tif", np.array([[0.1, 0.2]], dtype=np.float32))
    green = write_tif(tmp_path / "green.tif", np.array([[0.2, 0.3]], dtype=np.float32))
    red = write_tif(tmp_path / "red.tif", np.array([[0.2, 0.4]], dtype=np.float32))
    nir = write_tif(tmp_path / "nir.tif", np.array([[0.6, 0.5]], dtype=np.float32))
    ndwi = compute_ndwi(green, nir, str(tmp_path / "ndwi.tif"))
    evi = compute_evi(blue, red, nir, str(tmp_path / "evi.tif"))
    savi = compute_savi(red, nir, str(tmp_path / "savi.tif"), soil_l=0.5)
    expected = {
        ndwi: call("ndwi", green=[0.2, 0.3], nir=[0.6, 0.5], nodata=float("nan")),
        evi: call(
            "evi",
            nir=[0.6, 0.5],
            red=[0.2, 0.4],
            blue=[0.1, 0.2],
            nodata=float("nan"),
        ),
        savi: call("savi", nir=[0.6, 0.5], red=[0.2, 0.4], nodata=float("nan"), soil_l=0.5),
    }
    for path, name in ((ndwi, "NDWI"), (evi, "EVI"), (savi, "SAVI")):
        with rasterio.open(path) as dataset:
            assert dataset.crs == CRS_UTM
            assert dataset.transform == TRANSFORM
            assert dataset.nodata == pytest.approx(-9999.0)
            assert dataset.descriptions[0] == name
            actual = dataset.read(1).reshape(-1)
        np.testing.assert_allclose(actual, np.asarray(expected[path], dtype=np.float32), rtol=0, atol=0)


def test_radiometric_calibration_roundtrip(tmp_path: Path) -> None:
    source = write_tif(tmp_path / "dn.tif", np.array([[10000, 0]], dtype=np.uint16), nodata=0)
    output = radiometric_calibration(
        source,
        str(tmp_path / "sr.tif"),
        gain=LANDSAT_C2_SR_GAIN,
        offset=LANDSAT_C2_SR_OFFSET,
    )
    expected = call(
        "radiometric_calibration",
        samples=[10000.0, 0.0],
        gain=LANDSAT_C2_SR_GAIN,
        offset=LANDSAT_C2_SR_OFFSET,
        input_nodata=0.0,
    )
    with rasterio.open(output) as dataset:
        assert dataset.crs == CRS_UTM
        assert dataset.transform == TRANSFORM
        assert dataset.nodata == pytest.approx(-9999.0)
        actual = dataset.read(1).reshape(-1)
    assert actual[0] == np.float32(expected[0])
    assert actual[1] == np.float32(-9999.0)


def test_calibration_then_ndvi_does_not_need_second_confirmation(tmp_path: Path) -> None:
    red = radiometric_calibration(
        write_tif(tmp_path / "red_dn.tif", np.array([[8000]], dtype=np.uint16)),
        str(tmp_path / "red.tif"),
        gain=LANDSAT_C2_SR_GAIN,
        offset=LANDSAT_C2_SR_OFFSET,
    )
    nir = radiometric_calibration(
        write_tif(tmp_path / "nir_dn.tif", np.array([[12000]], dtype=np.uint16)),
        str(tmp_path / "nir.tif"),
        gain=LANDSAT_C2_SR_GAIN,
        offset=LANDSAT_C2_SR_OFFSET,
    )
    output = compute_ndvi(red, nir, str(tmp_path / "ndvi.tif"))
    with rasterio.open(output) as dataset:
        assert np.isfinite(dataset.read(1)[0, 0])


def test_band_math_matches_ndvi_expression(tmp_path: Path) -> None:
    stack = np.stack(
        [
            np.array([[0.25, -9999.0]], dtype=np.float32),
            np.array([[0.50, 0.20]], dtype=np.float32),
        ]
    )
    image = write_tif(tmp_path / "stack.tif", stack, nodata=-9999.0)
    output = band_math(image, "(B2-B1)/(B2+B1)", str(tmp_path / "math.tif"))
    expected = call(
        "band_math",
        expression="(B2-B1)/(B2+B1)",
        bands={1: [0.25, -9999.0], 2: [0.50, 0.20]},
        nodata=-9999.0,
    )
    with rasterio.open(output) as dataset:
        actual = dataset.read(1).reshape(-1)
    np.testing.assert_allclose(actual, np.asarray(expected, dtype=np.float32), rtol=0, atol=0)


def test_clip_updates_transform(tmp_path: Path) -> None:
    image = write_tif(tmp_path / "src.tif", np.arange(12, dtype=np.uint16).reshape(3, 4), nodata=0)
    output = clip_raster(image, str(tmp_path / "clip.tif"), x=1, y=0, clip_width=2, clip_height=2)
    with rasterio.open(image) as source, rasterio.open(output) as clipped:
        expected_transform = window_transform(Window(1, 0, 2, 2), source.transform)
        assert clipped.transform == expected_transform
        assert clipped.crs == source.crs
        assert clipped.nodata == 0
        np.testing.assert_array_equal(clipped.read(1), source.read(1)[0:2, 1:3])


def test_select_bands_reorders(tmp_path: Path) -> None:
    stack = np.stack([np.full((1, 1), index, dtype=np.float32) for index in (1, 2, 3)])
    image = write_tif(tmp_path / "stack.tif", stack)
    output = select_raster_bands(image, str(tmp_path / "order.tif"), [3, 1])
    with rasterio.open(output) as dataset:
        assert dataset.count == 2
        assert dataset.transform == TRANSFORM
        np.testing.assert_array_equal(dataset.read(1), np.array([[3]], dtype=np.float32))
        np.testing.assert_array_equal(dataset.read(2), np.array([[1]], dtype=np.float32))


def test_stats_percentile_and_histogram(tmp_path: Path) -> None:
    image = write_tif(tmp_path / "values.tif", np.array([[1.0, 3.0], [-9999.0, 5.0]], dtype=np.float32), nodata=-9999)
    summary = raster_stats(image)
    assert summary["count"] == 3
    assert summary["min"] == 1.0
    assert summary["max"] == 5.0
    assert summary["mean"] == pytest.approx(3.0)
    assert raster_percentile(image, 50) == pytest.approx(3.0)
    histogram = raster_histogram(image, bin_count=2)
    assert histogram["bin_count"] == 2
    assert sum(histogram["bins"]) == 3


def test_mosaic_average_and_feather(tmp_path: Path) -> None:
    base = write_tif(tmp_path / "base.tif", np.array([[1.0, -9999.0]], dtype=np.float32), nodata=-9999)
    incoming = write_tif(tmp_path / "incoming.tif", np.array([[3.0, 4.0]], dtype=np.float32), nodata=-9999)
    averaged = mosaic_rasters([base, incoming], str(tmp_path / "avg.tif"), mode="average")
    with rasterio.open(averaged) as dataset:
        assert dataset.crs == CRS_UTM
        values = dataset.read(1)[0]
    assert values[0] == pytest.approx(2.0)
    assert values[1] == pytest.approx(4.0)
    feathered = feather_rasters(base, incoming, str(tmp_path / "feather.tif"))
    with rasterio.open(feathered) as dataset:
        feather_values = dataset.read(1)[0]
    assert feather_values[1] == pytest.approx(4.0)
    assert 1.0 <= float(feather_values[0]) <= 3.0


def test_mismatched_grid_is_resampled_on_index_path(tmp_path: Path) -> None:
    """指数工具走 IndexService：同 CRS 网格不一致时重采样到更细参考波段。"""
    left = write_tif(tmp_path / "left.tif", np.full((4, 4), 0.2, dtype=np.float32))
    right = write_tif(
        tmp_path / "right.tif",
        np.full((2, 2), 0.6, dtype=np.float32),
        transform=TRANSFORM @ Affine.scale(2.0),
    )
    output = compute_ndvi(left, right, str(tmp_path / "ndvi.tif"))
    with rasterio.open(output) as dataset:
        assert dataset.width == 4
        assert dataset.height == 4
        assert dataset.transform == TRANSFORM
        np.testing.assert_allclose(
            dataset.read(1), np.full((4, 4), 0.5, dtype=np.float32), rtol=1e-6
        )

    # 非指数路径仍保持 assert_same_grid 的硬错误语义，没有被改成静默重采样。
    with pytest.raises(ValueError, match="行列数不一致"):
        assert_same_grid(read_band(left), read_band(right))


def test_kmeans_and_isodata_separate_groups(tmp_path: Path) -> None:
    image = write_tif(
        tmp_path / "groups.tif",
        np.array([[0.0, 0.1, 10.0, 10.2]], dtype=np.float32),
    )
    kmeans = kmeans_classify(image, str(tmp_path / "kmeans.tif"), classes=2, seed=1)
    with rasterio.open(kmeans) as dataset:
        assert dataset.nodata == 0
        labels = dataset.read(1)[0]
    assert len(set(int(value) for value in labels)) == 2
    assert labels[0] == labels[1]
    assert labels[0] != labels[2]
    isodata = isodata_classify(
        image,
        str(tmp_path / "isodata.tif"),
        initial_classes=2,
        max_classes=2,
        min_cluster_size=1,
        seed=1,
    )
    with rasterio.open(isodata) as dataset:
        assert dataset.crs == CRS_UTM
        assert set(int(value) for value in dataset.read(1).reshape(-1)) <= {0, 1, 2}


def test_mlc_train_predict_and_labels(tmp_path: Path) -> None:
    samples = tmp_path / "samples.json"
    samples.write_text(
        json.dumps(
            [
                {"class_id": 1, "features": [0.0]},
                {"class_id": 1, "features": [0.1]},
                {"class_id": 1, "features": [-0.1]},
                {"class_id": 2, "features": [5.0]},
                {"class_id": 2, "features": [5.2]},
                {"class_id": 2, "features": [4.8]},
            ]
        ),
        encoding="utf-8",
    )
    signatures = mlc_train(str(samples), str(tmp_path / "sig.json"))
    image = write_tif(tmp_path / "pixels.tif", np.array([[0.0, 5.0]], dtype=np.float32))
    predicted = mlc_predict(image, signatures, str(tmp_path / "mlc.tif"))
    with rasterio.open(predicted) as dataset:
        assert dataset.read(1).reshape(-1).tolist() == [1, 2]
    label = write_tif(tmp_path / "labels.tif", np.array([[1, 1, 2, 2]], dtype=np.int16), nodata=0)
    features = write_tif(tmp_path / "features.tif", np.array([[0.0, 0.2, 5.0, 5.1]], dtype=np.float32))
    from_labels = mlc_train_from_labels(features, label, str(tmp_path / "from_labels.json"))
    again = mlc_predict(image, from_labels, str(tmp_path / "mlc2.tif"))
    with rasterio.open(again) as dataset:
        assert set(dataset.read(1).reshape(-1).tolist()) == {1, 2}


def test_postprocess_and_accuracy(tmp_path: Path) -> None:
    grid = write_tif(tmp_path / "classes.tif", np.array([[1, 1, 1], [1, 2, 1], [1, 1, 1]], dtype=np.int16))
    filtered = majority_filter(grid, str(tmp_path / "majority.tif"), kernel_size=3)
    with rasterio.open(filtered) as dataset:
        assert int(dataset.read(1)[1, 1]) == 1
    cleaned = remove_small_patches(grid, str(tmp_path / "patches.tif"), min_pixels=2)
    with rasterio.open(cleaned) as dataset:
        assert int(dataset.read(1)[1, 1]) == 1
    truth = write_tif(tmp_path / "truth.tif", np.array([[0, 1]], dtype=np.uint8))
    perfect = write_tif(tmp_path / "pred.tif", np.array([[0, 1]], dtype=np.uint8))
    metric = evaluate_accuracy_rasters(truth, perfect, 2)
    assert metric["overall"] == 1.0
    assert metric["kappa"] == 1.0
    pairs = dump_json(str(tmp_path / "pairs.json"), [[0, 0], [1, 1], [0, 0]])
    assert evaluate_accuracy_pairs(pairs, 2)["overall"] == 1.0


def test_color_stretch_writes_rgb(tmp_path: Path) -> None:
    image = write_tif(tmp_path / "gray.tif", np.array([[0.0, 1.0], [2.0, -9999.0]], dtype=np.float32), nodata=-9999)
    output = color_stretch(image, str(tmp_path / "rgb.tif"), mode="minmax", ramp="grayscale")
    with rasterio.open(output) as dataset:
        assert dataset.count == 3
        assert dataset.dtypes[0] == "uint8"
        assert dataset.crs == CRS_UTM
        rgb = dataset.read()
    assert tuple(int(item) for item in rgb[:, 1, 1]) == (0, 0, 0)
    assert int(rgb[0, 0, 0]) < int(rgb[0, 0, 1])


def test_svm_standardize_train_and_predict(tmp_path: Path) -> None:
    rows = [[0.0, 0.0], [0.1, -0.1], [-0.1, 0.2], [5.0, 5.0], [5.2, 4.8], [4.7, 5.1]]
    labels = [1, 1, 1, 2, 2, 2]
    samples = dump_json(str(tmp_path / "svm.json"), {"rows": rows, "labels": labels})
    standardized = svm_standardize(samples, str(tmp_path / "scale.json"))
    payload = json.loads(Path(standardized).read_text(encoding="utf-8"))
    assert len(payload["mean"]) == 2
    model = svm_train(samples, str(tmp_path / "model.xml"), str(tmp_path / "train_scale.json"))
    image = write_tif(
        tmp_path / "image.tif",
        np.stack(
            [
                np.array([[0.0, 5.0]], dtype=np.float32),
                np.array([[0.0, 5.0]], dtype=np.float32),
            ]
        ),
    )
    predicted = svm_predict_raster(image, model, str(tmp_path / "svm.tif"), str(tmp_path / "train_scale.json"))
    with rasterio.open(predicted) as dataset:
        assert dataset.read(1).reshape(-1).tolist() == [1, 2]


def test_geometry_tools() -> None:
    assert landsat_band_role(8, 5) == "nir"
    assert point_in_polygon(0.5, 0.5, [[0, 0], [1, 0], [1, 1], [0, 1]])
    model = rpc_fit_translation(
        [
            {"ortho_x": 0.0, "ortho_y": 0.0, "reference_x": 2.0, "reference_y": -1.0},
            {"ortho_x": 10.0, "ortho_y": 5.0, "reference_x": 12.0, "reference_y": 4.0},
        ],
        threshold=1.0,
    )
    assert rpc_apply_bias(model["parameters"], 3.0, 4.0) == {"x": 5.0, "y": 3.0}


def test_atmosphere_coefficient_files(tmp_path: Path) -> None:
    landsat = write_tif(tmp_path / "dn.tif", np.array([[100.0, 0.0]], dtype=np.float32))
    output = apply_landsat8_atmosphere(landsat, str(tmp_path / "sr.tif"), xa=0.01, xb=0.0, xc=0.0, gain=1.0, bias=0.0)
    with rasterio.open(output) as dataset:
        assert dataset.nodata == -9999
        assert dataset.read(1).reshape(-1).tolist() == [10000, -9999]
    reflectance = write_tif(tmp_path / "toa.tif", np.array([[10000.0]], dtype=np.float32))
    corrected = apply_reflectance_atmosphere(reflectance, str(tmp_path / "surf.tif"), xa=1.0, xb=0.0, xc=0.0)
    with rasterio.open(corrected) as dataset:
        assert dataset.read(1)[0, 0] == pytest.approx(1.0)


def test_landsat8_scene_runs_sixs_and_writes(tmp_path: Path) -> None:
    from rs_algorithms.sixs import resolve_executable

    resolve_executable()
    source = write_tif(tmp_path / "b4.tif", np.array([[100.0, 0.0]], dtype=np.float32), nodata=0)
    output = atmospheric_landsat8_scene(
        source,
        str(tmp_path / "sr.tif"),
        band=4,
        gain=1.0,
        bias=0.0,
        sza=40.0,
        saz=100.0,
        month=7,
        day=23,
        atmos_mode=3,
    )
    with rasterio.open(output) as dataset:
        assert dataset.crs == CRS_UTM
        assert dataset.transform == TRANSFORM
        values = dataset.read(1)[0]
    assert values[1] == -9999
    assert 0 <= int(values[0]) <= 10000


def test_整景算法已可调用() -> None:
    described = {item["name"]: item["status"] for item in list_algorithms()}
    for name in (
        "ndvi",
        "radiometric_calibration",
        "atmospheric_landsat8",
        "atmospheric_sentinel2",
        "atmospheric_gf",
        "ortho_correction",
        "reference_matching",
        "rpc_refinement",
    ):
        assert described[name] == "ready"
        assert CATALOG[name]["run"] is not None
