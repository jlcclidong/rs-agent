"""与桌面大气校正、正射和配准对照的测试。不调用大模型。"""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import rasterio
from rasterio.crs import CRS
from rasterio.rpc import RPC
from rasterio.transform import Affine

from rs_algorithms.matching import reference_matching
from rs_algorithms.refinement import apply_bias, fit_bias
from rs_algorithms.scene_metadata import (
    gaofen_srf,
    gaofen_wavelength,
    landsat_atmos_mode,
    parse_gaofen_xml,
    parse_landsat_mtl,
    parse_sentinel_xml,
)
from rs_agent.tools.scene import (
    atmospheric_correction_gf,
    atmospheric_correction_landsat8,
    atmospheric_correction_sentinel2,
    orthorectify,
    orthorectify_and_register,
    refine_with_gcps,
)
from tests.raster_factory import CRS_UTM, TRANSFORM, write_tif

import json


def test_陆地卫星元数据解析太阳天顶角和大气模式() -> None:
    text = """
    DATE_ACQUIRED = 2020-07-23
    SUN_ELEVATION = 55.0
    SUN_AZIMUTH = 120.5
    RADIANCE_MULT_BAND_4 = 0.01
    RADIANCE_ADD_BAND_4 = 0.2
    CORNER_UL_LAT_PRODUCT = 20.0
    CORNER_UR_LAT_PRODUCT = 22.0
    """
    meta = parse_landsat_mtl(text)
    assert meta["month"] == 7
    assert meta["day"] == 23
    assert meta["sza"] == 35.0
    assert meta["saz"] == 120.5
    assert meta["lat"] == 21.0
    assert meta["rad_gain"][4] == 0.01
    assert meta["rad_bias"][4] == 0.2
    assert meta["aot"] == 0.14497
    assert meta["mean_dem"] == 0.496
    assert meta["atmos_mode"] == landsat_atmos_mode(21.0, 7) == 2
    assert landsat_atmos_mode(10.0, 1) == 1
    assert landsat_atmos_mode(50.0, 1) == 5
    assert landsat_atmos_mode(70.0, 7) == 3


def test_哨兵元数据只读取成像时间和太阳角() -> None:
    text = """
    <SENSING_TIME>2020-01-15T03:00:00Z</SENSING_TIME>
    <Mean_Sun_Angle>
      <ZENITH_ANGLE>28.5</ZENITH_ANGLE>
      <AZIMUTH_ANGLE>140.0</AZIMUTH_ANGLE>
    </Mean_Sun_Angle>
    """
    meta = parse_sentinel_xml(text)
    assert meta["loaded"] is True
    assert meta["month"] == 1
    assert meta["day"] == 15
    assert meta["sza"] == 28.5
    assert meta["saz"] == 140.0
    assert meta["atmos_mode"] == 3
    assert meta["aot"] == 0.144970
    assert meta["altitude"] == 1.2
    assert parse_sentinel_xml("<root></root>")["loaded"] is False


def test_高分波长和光谱响应样本数与桌面步长一致() -> None:
    xml = """
    <root>
      <SatelliteID>GF1</SatelliteID>
      <SensorID>WFV1</SensorID>
      <SolarZenith>30</SolarZenith>
      <SolarAzimuth>100</SolarAzimuth>
      <CenterTime>2020-07-23T00:00:00</CenterTime>
      <Band1Gain>1.5</Band1Gain>
    </root>
    """
    meta = parse_gaofen_xml(xml, 1)
    assert meta["solar_z"] == 30
    assert meta["gains"][1] == 1.5
    config = json.loads(
        Path("src/rs_algorithms/vendor/radiometry/RadiometricCorrectionParameter.json").read_text(encoding="utf-8")
    )
    start, end = gaofen_wavelength(config, "GF1", "WFV1", 1)
    assert (start, end) == (0.45, 0.52)
    response = gaofen_srf(config, "GF1", "WFV1", 1, start, end)
    assert len(response) == 29


def test_平移相似仿射偏差模型与桌面合成试验一致() -> None:
    def run(model: str, truth: list[float]) -> None:
        points = []
        for row in range(4):
            for column in range(4):
                point_id = row * 4 + column + 1
                ortho_x = 500000.0 + column * 1000.0
                ortho_y = 5100000.0 + row * 1000.0
                points.append({
                    "id": point_id,
                    "role": "independent" if point_id % 5 == 0 else "adjustment",
                    "ortho_x": ortho_x,
                    "ortho_y": ortho_y,
                    "reference_x": truth[0] + truth[1] * ortho_x + truth[2] * ortho_y,
                    "reference_y": truth[3] + truth[4] * ortho_x + truth[5] * ortho_y,
                })
        parameters = fit_bias(points, model, 0.01, 0.99, 3000)
        errors_x = []
        errors_y = []
        for point in points:
            if point["role"] != "independent":
                continue
            corrected_x, corrected_y = apply_bias(parameters, point["ortho_x"], point["ortho_y"])
            errors_x.append(corrected_x - point["reference_x"])
            errors_y.append(corrected_y - point["reference_y"])
        rmse = math.sqrt(sum(x * x + y * y for x, y in zip(errors_x, errors_y)) / len(errors_x))
        # OpenCV 4.14 的 RANSAC 精化在这个仿射样本上残差约 3e-5 米，仍远小于一个像元。
        assert rmse < 1e-4

    run("translation", [12.5, 1.0, 0.0, -8.25, 0.0, 1.0])
    angle = 0.0002
    run("similarity", [5.0, math.cos(angle), -math.sin(angle), -3.0, math.sin(angle), math.cos(angle)])
    run("affine", [6.0, 1.0001, 0.0002, -4.0, -0.0001, 0.9999])


def test_陆地卫星目录大气校正写出整型和叠加结果(tmp_path: Path) -> None:
    product = tmp_path / "LC08"
    product.mkdir()
    (product / "LC08_MTL.txt").write_text(
        "\n".join([
            "DATE_ACQUIRED = 2020-07-23",
            "SUN_ELEVATION = 50.0",
            "SUN_AZIMUTH = 100.0",
            "RADIANCE_MULT_BAND_4 = 1.0",
            "RADIANCE_ADD_BAND_4 = 0.0",
            "CORNER_UL_LAT_PRODUCT = 30.0",
        ]),
        encoding="utf-8",
    )
    write_tif(product / "LC08_B4.TIF", np.array([[100, 0]], dtype=np.uint16))
    output = tmp_path / "out"
    result = atmospheric_correction_landsat8(str(product), str(output))
    assert result["sza"] == 40.0
    assert result["atmos_mode"] == 2
    assert result["aot"] == 0.14497
    with rasterio.open(output / "Band4_SR.tif") as dataset:
        assert dataset.nodata == -9999
        assert dataset.crs == CRS_UTM
        values = dataset.read(1)[0]
    assert values[1] == -9999
    assert 0 <= int(values[0]) <= 10000
    with rasterio.open(result["stacked"]) as stacked:
        assert stacked.count == 1
        assert stacked.dtypes[0] == "int16"


def test_哨兵目录按光谱响应校正并叠加(tmp_path: Path) -> None:
    tile = tmp_path / "tile" / "IMG_DATA"
    tile.mkdir(parents=True)
    array = np.array([[10000, 0]], dtype=np.uint16)
    for name in ("B02", "B03", "B04", "B05", "B06", "B07", "B08", "B8A", "B11", "B12"):
        path = tile / f"T11_{name}.jp2"
        with rasterio.open(
            path, "w", driver="JP2OpenJPEG", height=1, width=2, count=1, dtype="uint16",
            crs=CRS_UTM, transform=TRANSFORM,
        ) as dataset:
            dataset.write(array, 1)
    xml = tmp_path / "MTD.xml"
    xml.write_text(
        "\n".join([
            "<SENSING_TIME>2020-06-01T00:00:00</SENSING_TIME>",
            "<Mean_Sun_Angle>",
            "<ZENITH_ANGLE>30</ZENITH_ANGLE>",
            "<AZIMUTH_ANGLE>120</AZIMUTH_ANGLE>",
            "</Mean_Sun_Angle>",
        ]),
        encoding="utf-8",
    )
    output = tmp_path / "s2"
    result = atmospheric_correction_sentinel2(str(tmp_path / "tile"), str(xml), str(output))
    assert (output / "B04_SR.tif").is_file()
    with rasterio.open(result["stacked"]) as dataset:
        assert dataset.count == 10
        assert dataset.nodata == -9999
        assert math.isfinite(float(dataset.read(1)[0, 0]))


def test_高分同名影像和参数文件可校正(tmp_path: Path) -> None:
    image = tmp_path / "GF1_WFV1.tiff"
    write_tif(image, np.array([[10000]], dtype=np.uint16))
    xml = tmp_path / "GF1_WFV1.xml"
    xml.write_text(
        "<root><SatelliteID>GF1</SatelliteID><SensorID>WFV1</SensorID>"
        "<SolarZenith>30</SolarZenith><SolarAzimuth>110</SolarAzimuth>"
        "<CenterTime>2020-07-23T00:00:00</CenterTime></root>",
        encoding="utf-8",
    )
    output = atmospheric_correction_gf(str(image), str(xml), str(tmp_path / "GF1_WFV1_corrected.tiff"))
    with rasterio.open(output) as dataset:
        assert dataset.nodata == -9999
        assert math.isfinite(float(dataset.read(1)[0, 0]))


def _rpc() -> RPC:
    zeros = [0.0] * 20
    line_num = zeros.copy()
    line_num[2] = 1.0
    sample_num = zeros.copy()
    sample_num[1] = 1.0
    line_den = zeros.copy()
    line_den[0] = 1.0
    sample_den = zeros.copy()
    sample_den[0] = 1.0
    return RPC(
        height_off=100, height_scale=50,
        lat_off=30, lat_scale=0.01,
        long_off=120, long_scale=0.01,
        line_off=5, line_scale=5,
        samp_off=5, samp_scale=5,
        line_num_coeff=line_num, line_den_coeff=line_den,
        samp_num_coeff=sample_num, samp_den_coeff=sample_den,
    )


def test_合成rpc和dem可以正射(tmp_path: Path) -> None:
    source = tmp_path / "rpc.tif"
    image = np.full((11, 11), 20, dtype=np.uint8)
    with rasterio.open(
        source, "w", driver="GTiff", height=11, width=11, count=1, dtype="uint8", nodata=0,
        crs=CRS.from_epsg(4326), transform=Affine.identity(),
    ) as dataset:
        dataset.write(image, 1)
        dataset.rpcs = _rpc()
    dem = tmp_path / "dem.tif"
    dem_transform = Affine(0.004, 0, 119.96, 0, -0.004, 30.04)
    write_tif(dem, np.full((20, 20), 100, dtype=np.float32), transform=dem_transform, crs=CRS.from_epsg(4326), nodata=-9999)
    output = tmp_path / "ortho.tif"
    orthorectify(str(source), str(dem), str(output), resolution=200, remove_black_edge=True)
    with rasterio.open(output) as dataset:
        assert dataset.crs.to_epsg() == 32651
        assert dataset.transform.a == 200
        assert int((dataset.read(1) > 0).sum()) > 0
    plain = tmp_path / "plain.tif"
    write_tif(plain, image)
    try:
        orthorectify(str(plain), str(dem), str(tmp_path / "bad.tif"), resolution=200)
    except ValueError as exc:
        assert "RPC" in str(exc)
    else:
        raise AssertionError("没有 RPC 的影像不应该完成正射")


def test_自动配准没有参考影像时直接失败(tmp_path: Path) -> None:
    try:
        orthorectify_and_register("input.tif", "dem.tif", "", str(tmp_path / "out.tif"))
    except ValueError as exc:
        assert "参考影像" in str(exc)
    else:
        raise AssertionError("没有参考影像时不应开始自动配准")


def test_同网格纹理影像可以完成sift匹配(tmp_path: Path) -> None:
    rng = np.random.default_rng(7)
    texture = rng.integers(0, 255, size=(128, 128), dtype=np.uint8)
    baseline = write_tif(tmp_path / "base.tif", texture)
    reference = write_tif(tmp_path / "ref.tif", texture)
    matched = reference_matching(
        baseline,
        reference,
        grid_rows=2,
        grid_columns=2,
        minimum_occupied_grid_cells=1,
        minimum_matches_after_filtering=4,
        minimum_ransac_inlier_ratio=0.1,
        minimum_adjustment_points=3,
        minimum_independent_points=3,
        create_internal_holdout=False,
    )
    assert matched["final_point_count"] >= 4
    assert matched["mutual_match_count"] >= 3


def test_gcp_csv平移只改正地理参考(tmp_path: Path) -> None:
    image = np.arange(16, dtype=np.uint8).reshape(4, 4)
    baseline = write_tif(tmp_path / "base.tif", image)
    reference = write_tif(tmp_path / "ref.tif", image)
    csv_path = tmp_path / "gcp.csv"
    rows = ["id,name,role,ortho_pixel,ortho_line,reference_pixel,reference_line,score"]
    for index in range(12):
        row, column = divmod(index, 3)
        role = "independent" if index < 5 else "adjustment"
        rows.append(f"{index + 1},P{index},{role},{column},{row},{column + 1},{row},1")
    csv_path.write_text("\n".join(rows) + "\n", encoding="utf-8")
    output = tmp_path / "refined.tif"
    result = refine_with_gcps(baseline, reference, str(output), str(csv_path), model="translation")
    assert result["success"] is True
    with rasterio.open(baseline) as before, rasterio.open(output) as after:
        np.testing.assert_array_equal(before.read(1), after.read(1))
        assert after.transform.c != before.transform.c or after.transform.f != before.transform.f
