"""IndexService 的反射率、元数据、网格与分块行为测试。"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
import rasterio
from rasterio.crs import CRS
from rasterio.transform import Affine

from rs_agent.desktop.raster_metadata import read_raster_metadata
from rs_agent.io.raster import assert_same_grid, read_band, read_raster_header
from rs_agent.services.indices import (
    BandInput,
    IndexService,
    NeedsInput,
    SceneMetadata,
)
from rs_agent.tools.indices import compute_ndvi
from rs_algorithms.indices import calc_evi, calc_ndvi, calc_ndwi, calc_savi
from rs_algorithms.numeric import prepare_band
from rs_algorithms.radiometry import LANDSAT_C2_SR_GAIN, LANDSAT_C2_SR_OFFSET
from rs_algorithms.scene_metadata import parse_landsat_mtl, parse_sentinel_xml
from tests.raster_factory import CRS_UTM, TRANSFORM, write_tif

NAN = float("nan")


def _set_scales(path: str, scales: tuple[float, ...], offsets: tuple[float, ...]) -> None:
    with rasterio.open(path, "r+") as dataset:
        dataset.scales = scales
        dataset.offsets = offsets


def _read(path: str) -> np.ndarray:
    with rasterio.open(path) as dataset:
        return dataset.read(1)


def _prepared(values: np.ndarray, *, scale: float = 1.0, offset: float = 0.0) -> list[float]:
    return prepare_band(
        values.reshape(-1).tolist(),
        input_nodata=NAN,
        output_nodata=NAN,
        scale=scale,
        offset=offset,
    )


def _as_array(values: list[float]) -> np.ndarray:
    array = np.asarray(values, dtype=np.float32)
    array[~np.isfinite(array)] = np.float32(-9999.0)
    return array


def _float_bands(tmp_path: Path) -> dict[str, str]:
    return {
        "blue": write_tif(tmp_path / "blue.tif", np.array([[0.1, 0.2]], dtype=np.float32)),
        "green": write_tif(tmp_path / "green.tif", np.array([[0.2, 0.3]], dtype=np.float32)),
        "red": write_tif(tmp_path / "red.tif", np.array([[0.2, 0.4]], dtype=np.float32)),
        "nir": write_tif(tmp_path / "nir.tif", np.array([[0.6, 0.5]], dtype=np.float32)),
    }


def test_four_indices_match_calc_kernels(tmp_path: Path) -> None:
    """四个指数的 Service 输出应与现有 calc_* 内核一致。"""
    paths = _float_bands(tmp_path)
    service = IndexService()
    cases = {
        "ndvi": (
            {"red": paths["red"], "nir": paths["nir"]},
            calc_ndvi(_prepared(np.array([[0.6, 0.5]])), _prepared(np.array([[0.2, 0.4]])), NAN),
        ),
        "ndwi": (
            {"green": paths["green"], "nir": paths["nir"]},
            calc_ndwi(_prepared(np.array([[0.2, 0.3]])), _prepared(np.array([[0.6, 0.5]])), NAN),
        ),
        "evi": (
            {"blue": paths["blue"], "red": paths["red"], "nir": paths["nir"]},
            calc_evi(
                _prepared(np.array([[0.6, 0.5]])),
                _prepared(np.array([[0.2, 0.4]])),
                _prepared(np.array([[0.1, 0.2]])),
                NAN,
            ),
        ),
        "savi": (
            {"red": paths["red"], "nir": paths["nir"]},
            calc_savi(
                _prepared(np.array([[0.6, 0.5]])),
                _prepared(np.array([[0.2, 0.4]])),
                NAN,
                soil_l=0.5,
            ),
        ),
    }
    for name, (bands, expected) in cases.items():
        outcome = service.compute(
            name,
            bands,
            output_path=str(tmp_path / f"{name}.tif"),
            roles_confirmed=True,
        )
        assert not isinstance(outcome, NeedsInput)
        assert outcome.index == name.upper()
        assert outcome.cloud_mask == "not_applied"
        assert any("未做云掩膜" in note for note in outcome.notes)
        np.testing.assert_allclose(
            _read(outcome.output_path).reshape(-1), _as_array(expected), rtol=0, atol=0
        )
        with rasterio.open(outcome.output_path) as dataset:
            assert dataset.dtypes[0] == "float32"
            assert dataset.nodata == pytest.approx(-9999.0)
            assert dataset.descriptions[0] == name.upper()
            assert dataset.tags()["CLOUD_MASK"] == "not_applied"
            assert "未做云掩膜" in dataset.tags()["NOTES"]


def test_integer_dn_defaults_to_scale_one_offset_zero(tmp_path: Path) -> None:
    """整数 DN 未写系数时按 openrs 菜单默认 scale=1、offset=0 直接算。"""
    red_dn = np.array([[8000, 0]], dtype=np.uint16)
    nir_dn = np.array([[12000, 0]], dtype=np.uint16)
    red = write_tif(tmp_path / "red_dn.tif", red_dn, nodata=0)
    nir = write_tif(tmp_path / "nir_dn.tif", nir_dn, nodata=0)
    service = IndexService()
    defaulted = service.compute(
        "ndvi", {"red": red, "nir": nir}, output_path=str(tmp_path / "a.tif"), roles_confirmed=True
    )
    assert not isinstance(defaulted, NeedsInput)
    assert defaulted.reflectance["red"]["scale"] == pytest.approx(1.0)
    assert defaulted.reflectance["red"]["offset"] == pytest.approx(0.0)
    assert defaulted.reflectance["red"]["source"] == "integer_dn_scale_one"
    assert defaulted.reflectance["nir"]["scale"] == pytest.approx(1.0)
    assert defaulted.reflectance["nir"]["offset"] == pytest.approx(0.0)
    expected_default = calc_ndvi(
        _prepared(nir_dn, scale=1.0, offset=0.0),
        _prepared(red_dn, scale=1.0, offset=0.0),
        NAN,
    )
    np.testing.assert_allclose(
        _read(defaulted.output_path).reshape(-1),
        _as_array(expected_default),
        rtol=0,
        atol=0,
    )

    unconfirmed = service.compute(
        "ndvi",
        {
            "red": BandInput("red", red, scale=LANDSAT_C2_SR_GAIN, offset=LANDSAT_C2_SR_OFFSET),
            "nir": BandInput("nir", nir, scale=LANDSAT_C2_SR_GAIN, offset=LANDSAT_C2_SR_OFFSET),
        },
        output_path=str(tmp_path / "b.tif"),
        roles_confirmed=True,
    )
    assert isinstance(unconfirmed, NeedsInput)
    assert unconfirmed.reason == "calibration_not_confirmed"
    assert "辐射定标" in unconfirmed.message

    confirmed = service.compute(
        "ndvi",
        {
            "red": BandInput("red", red, scale=LANDSAT_C2_SR_GAIN, offset=LANDSAT_C2_SR_OFFSET),
            "nir": BandInput("nir", nir, scale=LANDSAT_C2_SR_GAIN, offset=LANDSAT_C2_SR_OFFSET),
        },
        output_path=str(tmp_path / "c.tif"),
        roles_confirmed=True,
        calibration_confirmed=True,
    )
    assert not isinstance(confirmed, NeedsInput)
    expected = calc_ndvi(
        _prepared(np.array([[12000, 0]], dtype=np.uint16), scale=LANDSAT_C2_SR_GAIN, offset=LANDSAT_C2_SR_OFFSET),
        _prepared(np.array([[8000, 0]], dtype=np.uint16), scale=LANDSAT_C2_SR_GAIN, offset=LANDSAT_C2_SR_OFFSET),
        NAN,
    )
    np.testing.assert_allclose(
        _read(confirmed.output_path).reshape(-1), _as_array(expected), rtol=0, atol=0
    )


def test_integer_dn_with_identity_scale_computes_as_raw_dn(tmp_path: Path) -> None:
    red = write_tif(tmp_path / "red_dn.tif", np.array([[8000]], dtype=np.uint16), nodata=0)
    nir = write_tif(tmp_path / "nir_dn.tif", np.array([[12000]], dtype=np.uint16), nodata=0)
    outcome = IndexService().compute(
        "ndvi",
        {"red": red, "nir": nir},
        output_path=str(tmp_path / "ndvi.tif"),
        roles_confirmed=True,
        calibration_confirmed=True,
        params=None,
    )
    assert not isinstance(outcome, NeedsInput)
    assert outcome.reflectance["red"]["scale"] == pytest.approx(1.0)
    assert outcome.reflectance["red"]["offset"] == pytest.approx(0.0)
    expected = calc_ndvi(
        _prepared(np.array([[12000]], dtype=np.uint16)),
        _prepared(np.array([[8000]], dtype=np.uint16)),
        NAN,
    )
    np.testing.assert_allclose(
        _read(outcome.output_path).reshape(-1), _as_array(expected), rtol=0, atol=0
    )


def test_zero_fill_without_declared_nodata_is_nodata_for_vegetation_indices(
    tmp_path: Path,
) -> None:
    """源影像未声明 NoData 时，各角色全 0 的像元在 EVI/SAVI 也写成 NoData。"""
    shape = (2, 2)
    # 左上全 0；右上只有红光为 0；其余是有效反射率。
    red_dn = np.array([[0, 0], [2000, 3000]], dtype=np.uint16)
    nir_dn = np.array([[0, 5000], [6000, 5000]], dtype=np.uint16)
    blue_dn = np.array([[0, 1000], [1200, 1500]], dtype=np.uint16)
    red = write_tif(tmp_path / "red_zero.tif", red_dn)
    nir = write_tif(tmp_path / "nir_zero.tif", nir_dn)
    blue = write_tif(tmp_path / "blue_zero.tif", blue_dn)
    service = IndexService()

    evi = service.compute(
        "evi",
        {"red": red, "nir": nir, "blue": blue},
        output_path=str(tmp_path / "evi_zero.tif"),
        roles_confirmed=True,
    )
    assert not isinstance(evi, NeedsInput)
    evi_values = _read(evi.output_path)
    assert evi_values[0, 0] == pytest.approx(-9999.0), "三波段全 0 应写成 NoData"
    assert evi_values[0, 1] != pytest.approx(-9999.0), "只有红光为 0 的像元要按公式计算"

    savi = service.compute(
        "savi",
        {"red": red, "nir": nir},
        output_path=str(tmp_path / "savi_zero.tif"),
        roles_confirmed=True,
    )
    assert not isinstance(savi, NeedsInput)
    savi_values = _read(savi.output_path)
    assert savi_values[0, 0] == pytest.approx(-9999.0), "两波段全 0 应写成 NoData"
    assert savi_values[0, 1] != pytest.approx(-9999.0), "只有红光为 0 的像元要按公式计算"


def test_declared_nodata_keeps_its_own_sentinel(tmp_path: Path) -> None:
    """源影像已声明 NoData=0 时仍按声明掩膜，不把有效 0 值再解释成填充。"""
    red = write_tif(tmp_path / "red_declared.tif", np.array([[0, 2000]], dtype=np.uint16), nodata=0)
    nir = write_tif(tmp_path / "nir_declared.tif", np.array([[0, 6000]], dtype=np.uint16), nodata=0)
    outcome = IndexService().compute(
        "savi",
        {"red": red, "nir": nir},
        output_path=str(tmp_path / "savi_declared.tif"),
        roles_confirmed=True,
    )
    assert not isinstance(outcome, NeedsInput)
    values = _read(outcome.output_path)
    assert values[0, 0] == pytest.approx(-9999.0)


def test_sentinel_quantification_and_per_band_offsets(tmp_path: Path) -> None:
    """哨兵反射率 = (DN + BOA_ADD_OFFSET) / QUANTIFICATION_VALUE。"""
    red_dn = np.array([[8000, 12000]], dtype=np.uint16)
    nir_dn = np.array([[12000, 10000]], dtype=np.uint16)
    red = write_tif(tmp_path / "B04.tif", red_dn, nodata=0)
    nir = write_tif(tmp_path / "B08.tif", nir_dn, nodata=0)
    xml = tmp_path / "MTD.xml"
    xml.write_text(
        "<root>"
        "<QUANTIFICATION_VALUE>10000</QUANTIFICATION_VALUE>"
        '<BOA_ADD_OFFSET band_id="4">-1000</BOA_ADD_OFFSET>'
        '<BOA_ADD_OFFSET band_id="8">-500</BOA_ADD_OFFSET>'
        "</root>",
        encoding="utf-8",
    )
    parsed = parse_sentinel_xml(xml.read_text(encoding="utf-8"))
    assert parsed["quantification_value"] == 10000.0
    assert parsed["boa_add_offset"] == {4: -1000.0, 8: -500.0}

    outcome = IndexService().compute(
        "ndvi",
        {
            "red": BandInput("red", red, metadata_band=4),
            "nir": BandInput("nir", nir, metadata_band=8),
        },
        output_path=str(tmp_path / "ndvi.tif"),
        roles_confirmed=True,
        metadata=SceneMetadata(product="sentinel2_l2a", sentinel_xml=str(xml)),
    )
    assert not isinstance(outcome, NeedsInput)
    assert outcome.reflectance["red"]["scale"] == pytest.approx(0.0001)
    assert outcome.reflectance["red"]["offset"] == pytest.approx(-0.1)
    assert outcome.reflectance["nir"]["scale"] == pytest.approx(0.0001)
    assert outcome.reflectance["nir"]["offset"] == pytest.approx(-0.05)
    expected = calc_ndvi(
        _prepared(nir_dn, scale=0.0001, offset=-0.05),
        _prepared(red_dn, scale=0.0001, offset=-0.1),
        NAN,
    )
    np.testing.assert_allclose(
            _read(outcome.output_path).reshape(-1), _as_array(expected), rtol=0, atol=0
        )


def test_sentinel_missing_boa_offset_stops_instead_of_zero(tmp_path: Path) -> None:
    red = write_tif(tmp_path / "red.tif", np.array([[8000]], dtype=np.uint16), nodata=0)
    nir = write_tif(tmp_path / "nir.tif", np.array([[12000]], dtype=np.uint16), nodata=0)
    xml = tmp_path / "old.xml"
    xml.write_text("<QUANTIFICATION_VALUE>10000</QUANTIFICATION_VALUE>", encoding="utf-8")
    outcome = IndexService().compute(
        "ndvi",
        {"red": red, "nir": nir},
        output_path=str(tmp_path / "ndvi.tif"),
        roles_confirmed=True,
        metadata=SceneMetadata(product="sentinel2_l2a", sentinel_xml=str(xml)),
    )
    assert isinstance(outcome, NeedsInput)
    assert outcome.reason == "sentinel_boa_add_offset_missing"
    assert not (tmp_path / "ndvi.tif").exists()


def test_sentinel_l1c_and_missing_xml_stop(tmp_path: Path) -> None:
    red = write_tif(tmp_path / "red.tif", np.array([[8000]], dtype=np.uint16), nodata=0)
    nir = write_tif(tmp_path / "nir.tif", np.array([[12000]], dtype=np.uint16), nodata=0)
    service = IndexService()
    l1c = service.compute(
        "ndvi",
        {"red": red, "nir": nir},
        output_path=str(tmp_path / "l1c.tif"),
        roles_confirmed=True,
        metadata=SceneMetadata(product="sentinel2_l1c"),
    )
    assert isinstance(l1c, NeedsInput)
    assert l1c.reason == "sentinel_l1c_not_reflectance"
    missing = service.compute(
        "ndvi",
        {"red": red, "nir": nir},
        output_path=str(tmp_path / "missing.tif"),
        roles_confirmed=True,
        metadata=SceneMetadata(product="sentinel2_l2a", sentinel_xml=str(tmp_path / "absent.xml")),
    )
    assert isinstance(missing, NeedsInput)
    assert missing.reason == "sentinel_metadata_missing"


def test_geotiff_scales_offsets_are_read_and_conflict_stops(tmp_path: Path) -> None:
    red = write_tif(tmp_path / "red.tif", np.array([[8000, 0]], dtype=np.uint16), nodata=0)
    nir = write_tif(tmp_path / "nir.tif", np.array([[12000, 0]], dtype=np.uint16), nodata=0)
    _set_scales(red, (0.0001,), (-0.1,))
    _set_scales(nir, (0.0001,), (-0.05,))

    header = read_raster_header(red)
    assert header.band_scales == (0.0001,)
    assert header.band_offsets == (-0.1,)
    metadata = read_raster_metadata(red)
    assert metadata.band_scales == (0.0001,)
    assert metadata.band_offsets == (-0.1,)

    service = IndexService()
    ok = service.compute(
        "ndvi",
        {"red": red, "nir": nir},
        output_path=str(tmp_path / "ok.tif"),
        roles_confirmed=True,
    )
    assert not isinstance(ok, NeedsInput)
    assert ok.reflectance["red"]["source"] == "geotiff"
    assert ok.reflectance["nir"]["offset"] == pytest.approx(-0.05)

    xml = tmp_path / "MTD.xml"
    xml.write_text(
        "<QUANTIFICATION_VALUE>10000</QUANTIFICATION_VALUE>"
        '<BOA_ADD_OFFSET band_id="1">-1000</BOA_ADD_OFFSET>',
        encoding="utf-8",
    )
    conflict = service.compute(
        "ndvi",
        {"red": red, "nir": nir},
        output_path=str(tmp_path / "conflict.tif"),
        roles_confirmed=True,
        metadata=SceneMetadata(product="sentinel2_l2a", sentinel_xml=str(xml)),
    )
    assert isinstance(conflict, NeedsInput)
    assert conflict.reason == "coefficient_conflict"
    assert not (tmp_path / "conflict.tif").exists()


def test_landsat_c2_sr_constants_and_non_sr_stop(tmp_path: Path) -> None:
    red = write_tif(tmp_path / "red.tif", np.array([[8000, 0]], dtype=np.uint16), nodata=0)
    nir = write_tif(tmp_path / "nir.tif", np.array([[12000, 0]], dtype=np.uint16), nodata=0)
    service = IndexService()
    c2 = service.compute(
        "ndvi",
        {"red": red, "nir": nir},
        output_path=str(tmp_path / "c2.tif"),
        roles_confirmed=True,
        metadata=SceneMetadata(product="landsat_c2_sr"),
    )
    assert not isinstance(c2, NeedsInput)
    assert c2.reflectance["red"]["scale"] == pytest.approx(LANDSAT_C2_SR_GAIN)
    assert c2.reflectance["red"]["offset"] == pytest.approx(LANDSAT_C2_SR_OFFSET)
    expected = calc_ndvi(
        _prepared(np.array([[12000, 0]], dtype=np.uint16), scale=LANDSAT_C2_SR_GAIN, offset=LANDSAT_C2_SR_OFFSET),
        _prepared(np.array([[8000, 0]], dtype=np.uint16), scale=LANDSAT_C2_SR_GAIN, offset=LANDSAT_C2_SR_OFFSET),
        NAN,
    )
    np.testing.assert_allclose(
        _read(c2.output_path).reshape(-1), _as_array(expected), rtol=0, atol=0
    )

    c1 = service.compute(
        "ndvi",
        {"red": red, "nir": nir},
        output_path=str(tmp_path / "c1.tif"),
        roles_confirmed=True,
        metadata=SceneMetadata(product="landsat_c1_sr"),
    )
    assert isinstance(c1, NeedsInput)
    assert c1.reason == "landsat_not_c2_sr"

    mtl = tmp_path / "MTL.txt"
    mtl.write_text(
        "COLLECTION_NUMBER = 1\n"
        "PROCESSING_LEVEL = L2SP\n"
        "RADIANCE_MULT_BAND_4 = 0.01\n"
        "RADIANCE_ADD_BAND_4 = 0.2\n",
        encoding="utf-8",
    )
    parsed = parse_landsat_mtl(mtl.read_text(encoding="utf-8"))
    assert parsed["collection_number"] == 1
    assert parsed["processing_level"] == "L2SP"
    c1_mtl = service.compute(
        "ndvi",
        {"red": red, "nir": nir},
        output_path=str(tmp_path / "c1_mtl.tif"),
        roles_confirmed=True,
        metadata=SceneMetadata(landsat_mtl=str(mtl)),
    )
    assert isinstance(c1_mtl, NeedsInput)
    assert c1_mtl.reason == "landsat_not_c2_sr"


def test_landsat_radiance_and_conflicting_reflectance_stop(tmp_path: Path) -> None:
    red = write_tif(tmp_path / "red.tif", np.array([[8000]], dtype=np.uint16), nodata=0)
    nir = write_tif(tmp_path / "nir.tif", np.array([[12000]], dtype=np.uint16), nodata=0)
    service = IndexService()
    radiance = tmp_path / "radiance.txt"
    radiance.write_text(
        "RADIANCE_MULT_BAND_4 = 0.01\nRADIANCE_ADD_BAND_4 = 0.2\n", encoding="utf-8"
    )
    outcome = service.compute(
        "ndvi",
        {"red": red, "nir": nir},
        output_path=str(tmp_path / "radiance.tif"),
        roles_confirmed=True,
        metadata=SceneMetadata(landsat_mtl=str(radiance)),
    )
    assert isinstance(outcome, NeedsInput)
    assert outcome.reason == "landsat_radiance_not_reflectance"

    conflict = tmp_path / "conflict.txt"
    conflict.write_text(
        "COLLECTION_NUMBER = 2\n"
        "PROCESSING_LEVEL = L2SP\n"
        "REFLECTANCE_MULT_BAND_4 = 0.00003\n"
        "REFLECTANCE_ADD_BAND_4 = -0.1\n"
        "REFLECTANCE_MULT_BAND_5 = 0.00003\n"
        "REFLECTANCE_ADD_BAND_5 = -0.1\n",
        encoding="utf-8",
    )
    outcome = service.compute(
        "ndvi",
        {
            "red": BandInput("red", red, metadata_band=4),
            "nir": BandInput("nir", nir, metadata_band=5),
        },
        output_path=str(tmp_path / "conflict.tif"),
        roles_confirmed=True,
        metadata=SceneMetadata(landsat_mtl=str(conflict)),
    )
    assert isinstance(outcome, NeedsInput)
    assert outcome.reason == "landsat_reflectance_conflict"


def test_band_roles_and_evi_blue_must_be_confirmed(tmp_path: Path) -> None:
    paths = _float_bands(tmp_path)
    service = IndexService()
    unconfirmed = service.compute(
        "ndvi", {"red": paths["red"], "nir": paths["nir"]}, output_path=str(tmp_path / "a.tif")
    )
    assert isinstance(unconfirmed, NeedsInput)
    assert unconfirmed.reason == "band_roles_unconfirmed"

    missing_blue = service.compute(
        "evi",
        {"red": paths["red"], "nir": paths["nir"]},
        output_path=str(tmp_path / "evi.tif"),
        roles_confirmed=True,
    )
    assert isinstance(missing_blue, NeedsInput)
    assert missing_blue.reason == "evi_missing_blue"
    assert not (tmp_path / "evi.tif").exists()


def test_different_crs_stops_without_reprojection(tmp_path: Path) -> None:
    red = write_tif(tmp_path / "red.tif", np.array([[0.2]], dtype=np.float32))
    nir = write_tif(
        tmp_path / "nir.tif", np.array([[0.6]], dtype=np.float32), crs=CRS.from_epsg(4326)
    )
    outcome = IndexService().compute(
        "ndvi",
        {"red": red, "nir": nir},
        output_path=str(tmp_path / "ndvi.tif"),
        roles_confirmed=True,
    )
    assert isinstance(outcome, NeedsInput)
    assert outcome.reason == "crs_mismatch"
    assert not (tmp_path / "ndvi.tif").exists()


def test_same_crs_grid_mismatch_resamples_to_finer_reference(tmp_path: Path) -> None:
    red = write_tif(tmp_path / "red.tif", np.full((4, 4), 0.2, dtype=np.float32))
    coarse_transform = TRANSFORM @ Affine.scale(2.0)
    nir = write_tif(
        tmp_path / "nir.tif",
        np.full((2, 2), 0.6, dtype=np.float32),
        transform=coarse_transform,
    )
    outcome = IndexService().compute(
        "ndvi",
        {"red": red, "nir": nir},
        output_path=str(tmp_path / "ndvi.tif"),
        roles_confirmed=True,
        chunk_size=2,
    )
    assert not isinstance(outcome, NeedsInput)
    assert outcome.grid["resampled"] is True
    assert outcome.grid["reference_role"] == "red"
    assert outcome.grid["method"] == "bilinear"
    assert any("重采样" in note for note in outcome.notes)
    with rasterio.open(outcome.output_path) as dataset:
        assert dataset.width == 4
        assert dataset.height == 4
        assert dataset.transform == TRANSFORM
        np.testing.assert_allclose(dataset.read(1), np.full((4, 4), 0.5, dtype=np.float32), rtol=1e-6)

    # 非指数路径仍保持 assert_same_grid 的硬错误语义。
    with pytest.raises(ValueError, match="行列数不一致"):
        assert_same_grid(read_band(red), read_band(nir))


def test_chunked_output_matches_single_chunk_and_volume_limit(tmp_path: Path) -> None:
    paths = _float_bands(tmp_path)
    service = IndexService()
    whole = service.compute(
        "ndvi",
        {"red": paths["red"], "nir": paths["nir"]},
        output_path=str(tmp_path / "whole.tif"),
        roles_confirmed=True,
        chunk_size=512,
    )
    chunked = service.compute(
        "ndvi",
        {"red": paths["red"], "nir": paths["nir"]},
        output_path=str(tmp_path / "chunked.tif"),
        roles_confirmed=True,
        chunk_size=1,
    )
    assert not isinstance(whole, NeedsInput) and not isinstance(chunked, NeedsInput)
    assert whole.chunk_count == 1
    assert chunked.chunk_count == 2
    np.testing.assert_array_equal(_read(whole.output_path), _read(chunked.output_path))

    limited = IndexService(max_pixels=1).compute(
        "ndvi",
        {"red": paths["red"], "nir": paths["nir"]},
        output_path=str(tmp_path / "limited.tif"),
        roles_confirmed=True,
    )
    assert isinstance(limited, NeedsInput)
    assert limited.reason == "volume_limit_exceeded"
    assert not (tmp_path / "limited.tif").exists()


def test_output_is_new_layer_and_default_results_are_unique(tmp_path: Path) -> None:
    paths = _float_bands(tmp_path)
    before = Path(paths["red"]).read_bytes()
    refused = IndexService().compute(
        "ndvi",
        {"red": paths["red"], "nir": paths["nir"]},
        output_path=paths["red"],
        roles_confirmed=True,
    )
    assert isinstance(refused, NeedsInput)
    assert refused.reason == "output_overwrites_input"
    assert Path(paths["red"]).read_bytes() == before

    service = IndexService(results_dir=tmp_path / "results")
    first = service.compute(
        "ndvi", {"red": paths["red"], "nir": paths["nir"]}, roles_confirmed=True
    )
    second = service.compute(
        "ndvi", {"red": paths["red"], "nir": paths["nir"]}, roles_confirmed=True
    )
    assert not isinstance(first, NeedsInput) and not isinstance(second, NeedsInput)
    assert Path(first.output_path).parent == tmp_path / "results"
    assert Path(second.output_path).parent == tmp_path / "results"
    assert first.output_path != second.output_path
    assert Path(first.output_path).resolve() not in {
        Path(paths["red"]).resolve(),
        Path(paths["nir"]).resolve(),
    }


def test_tool_wrapper_uses_service_and_resamples_grid(tmp_path: Path) -> None:
    """旧 compute_ndvi 入口也走 Service：同 CRS 网格不一致时重采样并写出。"""
    red = write_tif(tmp_path / "red.tif", np.full((4, 4), 0.2, dtype=np.float32))
    nir = write_tif(
        tmp_path / "nir.tif",
        np.full((2, 2), 0.6, dtype=np.float32),
        transform=TRANSFORM @ Affine.scale(2.0),
    )
    output = compute_ndvi(red, nir, str(tmp_path / "ndvi.tif"))
    with rasterio.open(output) as dataset:
        assert dataset.width == 4
        assert dataset.height == 4
        np.testing.assert_allclose(dataset.read(1), np.full((4, 4), 0.5, dtype=np.float32), rtol=1e-6)


def test_needs_input_is_json_serializable(tmp_path: Path) -> None:
    paths = _float_bands(tmp_path)
    outcome = IndexService().compute(
        "evi",
        {"red": paths["red"], "nir": paths["nir"]},
        output_path=str(tmp_path / "evi.tif"),
        roles_confirmed=True,
    )
    assert isinstance(outcome, NeedsInput)
    payload = json.loads(json.dumps(outcome.to_dict(), ensure_ascii=False))
    assert payload["needs_input"] is True
    assert payload["reason"] == "evi_missing_blue"
