"""快视图降采样、拉伸与 NoData 处理测试。"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
import rasterio
from rasterio.enums import Resampling
from rasterio.io import DatasetReader

from rs_agent.desktop import (
    PreviewError,
    build_preview,
    composition_options,
    infer_true_color_bands,
    read_raster_metadata,
    write_preview_geotiff,
)
from tests.raster_factory import write_tif


def _install_read_guard(
    monkeypatch: pytest.MonkeyPatch,
) -> list[dict[str, object]]:
    """禁止不带 out_shape/window 的整幅读取，并记录实际读取参数。"""
    calls: list[dict[str, object]] = []
    original = DatasetReader.read

    def guarded(self: DatasetReader, *args: object, **kwargs: object) -> object:
        out_shape = kwargs.get("out_shape")
        window = kwargs.get("window")
        if out_shape is None and window is None:
            raise AssertionError("快视图不得调用未指定 out_shape/window 的整幅 read()")
        calls.append(
            {
                "out_shape": out_shape,
                "window": window,
                "indexes": kwargs.get("indexes"),
            }
        )
        return original(self, *args, **kwargs)

    monkeypatch.setattr(DatasetReader, "read", guarded)
    return calls


def test_preview_downsample_does_not_read_full_raster(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """大图快视图应明显小于原图，且每次 read 都带 out_shape。"""
    path = tmp_path / "large.tif"
    rows, columns = 900, 1200
    bands = np.arange(3 * rows * columns, dtype=np.uint16).reshape(3, rows, columns)
    write_tif(path, bands)
    calls = _install_read_guard(monkeypatch)

    preview = build_preview(path, max_size=192)

    assert preview.source_width == columns
    assert preview.source_height == rows
    assert preview.width <= 192
    assert preview.height <= 192
    assert preview.width < columns // 4
    assert preview.height < rows // 4
    assert preview.array.shape[:2] == (preview.height, preview.width)
    assert preview.array.shape[2] == 3
    assert preview.scale < 0.25
    assert preview.ground_resolution[0] > preview.source_resolution[0]
    assert calls, "至少应发生一次按 out_shape 的降采样读取"
    assert all(call["out_shape"] is not None for call in calls)
    # 元数据面板仍然只读文件头，不因快视图而整幅读取。
    before = len(calls)
    metadata = read_raster_metadata(path)
    assert metadata.width == columns
    assert len(calls) == before


def test_preview_default_size_supports_canvas_zoom(tmp_path: Path) -> None:
    """画布可放大到 4000%，默认快视图最长边应提高到 2048，而不是停在 1024。"""
    from rs_agent.desktop.preview import DEFAULT_MAX_SIZE

    assert DEFAULT_MAX_SIZE == 2048
    path = tmp_path / "wide.tif"
    rows, columns = 800, 2200
    bands = np.arange(3 * rows * columns, dtype=np.uint16).reshape(3, rows, columns)
    write_tif(path, bands)

    preview = build_preview(path)

    assert preview.source_width == columns
    assert preview.width == 2048
    assert preview.width > 1024
    assert preview.width < columns
    assert preview.height < preview.source_height


def test_preview_uses_existing_overviews(tmp_path: Path) -> None:
    """存在金字塔时，预览应报告实际可用的 overview 层级。"""
    path = tmp_path / "overview.tif"
    rows, columns = 1800, 2400
    data = np.linspace(0, 60000, rows * columns, dtype=np.float32).reshape(
        1, rows, columns
    )
    write_tif(path, data)
    with rasterio.open(path, "r+") as dataset:
        dataset.build_overviews([2, 4, 8], Resampling.average)

    preview = build_preview(path, max_size=128)

    assert preview.width <= 128
    assert preview.height <= 128
    assert preview.overview_level >= 1
    assert preview.array.shape == (preview.height, preview.width)


def test_preview_stretch_ignores_nodata(tmp_path: Path) -> None:
    """NoData 不得参与 2–98% 拉伸统计。"""
    path = tmp_path / "nodata.tif"
    data = np.linspace(100, 1000, 200 * 200, dtype=np.float32).reshape(1, 200, 200)
    data[:, :20, :] = -9999
    write_tif(path, data, nodata=-9999)

    preview = build_preview(path, max_size=100, bands=(1,))

    low, high = preview.stretch_limits[0]
    assert low >= 0, "NoData -9999 不应进入分位统计"
    assert high > low
    assert preview.array.shape == (preview.height, preview.width)
    assert preview.array.max() > 0


def test_preview_single_band_ramp_colors_pixels(tmp_path: Path) -> None:
    """单波段结果快视图按 ramp 上色：是真正的 RGB 像素，不是灰度加色条。"""
    path = tmp_path / "index.tif"
    gradient = np.linspace(0.0, 1.0, 200 * 200, dtype=np.float32).reshape(1, 200, 200)
    write_tif(path, gradient)

    preview = build_preview(path, max_size=100, bands=(1,), ramp="vegetation")

    assert preview.mode == "pseudocolor"
    assert preview.ramp == "vegetation"
    assert preview.is_color is True
    assert preview.array.dtype == np.uint8
    assert preview.array.shape == (preview.height, preview.width, 3)

    # vegetation 色带低值是棕绿、高值是亮绿：高值 G 明显更大，R/B 反而下降。
    low = preview.array[0, 0]
    high = preview.array[-1, -1]
    assert int(high[1]) > int(low[1]) + 50, "高植被像素应明显偏绿"
    assert int(high[0]) < int(low[0])
    assert int(high[2]) < int(low[2])


def test_preview_rdylgn_uses_fixed_physical_range(tmp_path: Path) -> None:
    """RdYlGn 结果预览按固定物理值域映射，不把每景 2–98% 拉满。"""
    from rs_algorithms.display import ramp_color

    path = tmp_path / "ndvi-fixed.tif"
    data = np.full((1, 20, 20), -0.2, dtype=np.float32)
    data[:, :, 10:] = 0.8
    write_tif(path, data)

    preview = build_preview(path, max_size=20, bands=(1,), ramp="rdylgn")

    assert preview.mode == "pseudocolor"
    assert preview.ramp == "rdylgn"
    assert preview.fixed_range is True
    assert (preview.vmin, preview.vmax) == (-0.2, 0.8)
    assert preview.stretch_limits == ((-0.2, 0.8),)
    assert tuple(preview.array[0, 0]) == ramp_color("rdylgn", 0.0)
    assert tuple(preview.array[0, -1]) == ramp_color("rdylgn", 1.0)


def test_preview_rdylgn_infers_evi_range_and_marks_nodata_black(tmp_path: Path) -> None:
    """EVI 默认 [-0.2, 0.9]；NoData 与 openrs 查看器一致涂纯黑。"""
    path = tmp_path / "evi.tif"
    data = np.linspace(-0.2, 0.9, 20 * 20, dtype=np.float32).reshape(1, 20, 20)
    data[:, :4, :] = -9999
    write_tif(path, data, nodata=-9999)

    preview = build_preview(
        path, max_size=20, bands=(1,), ramp="rdylgn", index_key="evi"
    )

    assert (preview.vmin, preview.vmax) == (-0.2, 0.9)
    assert preview.fixed_range is True
    assert tuple(preview.array[0, 0]) == (0, 0, 0)
    assert tuple(preview.array[0, 0]) != (40, 40, 40)


def test_preview_percentiles_exclude_nodata(tmp_path: Path) -> None:
    """2%–98% 分位区间只统计有效像元，填充 -9999 不能把拉伸拉偏。"""
    path = tmp_path / "ndvi-nodata-percentiles.tif"
    data = np.full((1, 20, 20), 0.5, dtype=np.float32)
    data[:, :4, :] = -9999
    data[:, 4, 4] = 0.1
    data[:, 5, 5] = 0.9
    write_tif(path, data, nodata=-9999)

    preview = build_preview(path, max_size=20, bands=(1,), ramp="vegetation")
    low, high = preview.stretch_limits[0]

    assert low >= 0.1
    assert high <= 0.9
    assert low > -9999
    assert tuple(preview.array[0, 0]) == (0, 0, 0)


def test_preview_true_color_uses_sensor_bands_not_always_123(tmp_path: Path) -> None:
    """Sentinel-2 默认应取 B4-B3-B2；识别不到传感器时才明确写 RGB 回退。"""
    sentinel = tmp_path / "S2A_MSIL2A_20260918_sentinel.tif"
    write_tif(
        sentinel,
        np.arange(4 * 40 * 40, dtype=np.uint16).reshape(4, 40, 40),
    )

    preview = build_preview(sentinel, max_size=40)

    assert preview.bands == (4, 3, 2), "Sentinel-2 真彩不能默认用 B1-B2-B3"
    assert preview.composition.startswith("真彩色")
    assert "B4-B3-B2" in preview.composition
    assert preview.sensor == "Sentinel-2"

    unknown = tmp_path / "four-band-unknown.tif"
    write_tif(
        unknown,
        np.arange(4 * 40 * 40, dtype=np.uint16).reshape(4, 40, 40),
    )
    fallback = build_preview(unknown, max_size=40)

    assert fallback.bands == (1, 2, 3)
    assert fallback.composition.startswith("多波段 RGB 回退")
    assert fallback.sensor is None


def test_composition_options_dedupe_sentinel_true_color() -> None:
    """Sentinel-2 的真彩 4-3-2 只能出现一次，7-6-5 仍作为假彩色保留。"""
    options = composition_options(7, file_name="S2A_MSIL2A_scene.tif")
    band_tuples = [bands for _, bands in options]

    assert band_tuples.count((4, 3, 2)) == 1
    true_label = next(label for label, bands in options if bands == (4, 3, 2))
    assert true_label.startswith("真彩色")
    assert "B4-B3-B2" in true_label

    assert band_tuples.count((7, 6, 5)) == 1
    false_label = next(label for label, bands in options if bands == (7, 6, 5))
    assert false_label.startswith("假彩色")


@pytest.mark.parametrize(
    ("file_name", "expected_bands", "expected_sensor"),
    [
        (
            "LC08_L1TP_123032_20260918_20260924_01_T1.tif",
            (4, 3, 2),
            "Landsat 8/9 OLI",
        ),
        (
            "LC09_L1TP_123032_20260918_20260924_01_T1.tif",
            (4, 3, 2),
            "Landsat 8/9 OLI",
        ),
        (
            "LE07_L1TP_123032_20260918_20260924_01_T1.tif",
            (3, 2, 1),
            "Landsat 5/7 TM/ETM+",
        ),
        (
            # L2A 只是处理级别，LT05 不能被误认成 Sentinel-2。
            "LT05_L2A_123032_20260918_20260924_01_T1.tif",
            (3, 2, 1),
            "Landsat 5/7 TM/ETM+",
        ),
        (
            "S2A_MSIL2A_20260918T000000_N0509_R000_T31UDQ_20260918T000000.tif",
            (4, 3, 2),
            "Sentinel-2",
        ),
        (
            "S2B_MSIL1C_20260918T000000_N0509_R000_T31UDQ_20260918T000000.tif",
            (4, 3, 2),
            "Sentinel-2",
        ),
        (
            "GF2_PMS_L2A_20260918_000000.tif",
            (3, 2, 1),
            "高分 PMS/WFV",
        ),
    ],
)
def test_infer_true_color_from_product_names(
    file_name: str,
    expected_bands: tuple[int, ...],
    expected_sensor: str,
) -> None:
    """USGS/Sentinel 产品号带下划线，真彩推断也必须认出来，且裸 L2A 不算 Sentinel。"""
    bands, sensor = infer_true_color_bands(7, file_name=file_name)

    assert bands == expected_bands
    assert sensor == expected_sensor


def test_infer_true_color_ignores_near_infrared_as_red() -> None:
    """Near Infrared / NIR / 近红外 含 red/红，但只能当 NIR，不能抢真正的红光。"""
    bands, sensor = infer_true_color_bands(
        4,
        band_descriptions=("Blue", "Green", "Near Infrared", "Red"),
    )
    assert (bands, sensor) == ((4, 2, 1), "波段描述")

    bands, sensor = infer_true_color_bands(
        4,
        band_descriptions=("Blue", "Green", "B8_NIR", "Red"),
    )
    assert (bands, sensor) == ((4, 2, 1), "波段描述")

    bands, sensor = infer_true_color_bands(
        4,
        band_descriptions=("蓝", "绿", "近红外", "红"),
    )
    assert (bands, sensor) == ((4, 2, 1), "波段描述")


def test_band_role_near_infrared_and_red_edge_are_not_red() -> None:
    """近红外与红边都不能返回 red，真正的 Red 不受影响。"""
    from rs_agent.desktop.preview import _band_role

    assert _band_role("Near Infrared") is None
    assert _band_role("near-infrared") is None
    assert _band_role("B8_NIR") is None
    assert _band_role("近红外") is None
    assert _band_role("Red Edge") is None
    assert _band_role("Red") == "red"


def test_composition_options_dedupe_landsat_true_color() -> None:
    """Landsat 8/9 与 Sentinel-2 一样，真彩波段不能重复追加假彩。"""
    options = composition_options(7, sensor="Landsat 8 OLI")
    band_tuples = [bands for _, bands in options]

    assert band_tuples.count((4, 3, 2)) == 1
    true_label = next(label for label, bands in options if bands == (4, 3, 2))
    assert true_label.startswith("真彩色")
    assert band_tuples.count((7, 6, 5)) == 1


def test_composition_options_unknown_sensor_keeps_false_color() -> None:
    """识别不到传感器时，RGB 回退与 4-3-2 假彩色都要保留。"""
    options = composition_options(7)
    band_tuples = [bands for _, bands in options]

    assert (1, 2, 3) in band_tuples
    assert band_tuples.count((4, 3, 2)) == 1
    false_label = next(label for label, bands in options if bands == (4, 3, 2))
    assert false_label.startswith("假彩色")
    assert "B4-B3-B2" in false_label


def test_preview_ramp_default_and_grayscale_keep_gray(tmp_path: Path) -> None:
    """缺省 ramp 与显式 grayscale 都必须保持原来的二维灰度数组。"""
    path = tmp_path / "single-gray.tif"
    data = np.linspace(10, 500, 80 * 90, dtype=np.float32).reshape(1, 80, 90)
    write_tif(path, data)

    default_preview = build_preview(path, max_size=64, bands=(1,))
    gray_preview = build_preview(path, max_size=64, bands=(1,), ramp="grayscale")

    assert default_preview.mode == "gray"
    assert default_preview.ramp is None
    assert default_preview.array.shape == (default_preview.height, default_preview.width)
    assert gray_preview.mode == "gray"
    assert gray_preview.ramp is None
    np.testing.assert_array_equal(gray_preview.array, default_preview.array)


def test_preview_rejects_bad_band_and_missing_file(tmp_path: Path) -> None:
    """越界波段与不存在的文件都应给出可捕获的 PreviewError。"""
    path = tmp_path / "single.tif"
    write_tif(path, np.ones((1, 40, 50), dtype=np.float32))

    with pytest.raises(PreviewError, match="超出文件范围"):
        build_preview(path, max_size=64, bands=(3,))
    with pytest.raises(PreviewError, match="无法生成快视图"):
        build_preview(tmp_path / "missing.tif", max_size=64)
    with pytest.raises(PreviewError, match="1 个灰度波段或 3 个"):
        build_preview(path, max_size=64, bands=(1, 2))


def test_export_preview_never_overwrites_source(tmp_path: Path) -> None:
    """导出快视图必须写到新文件，不能覆盖源影像。"""
    source = tmp_path / "source.tif"
    values = np.arange(3 * 120 * 160, dtype=np.uint16).reshape(3, 120, 160)
    write_tif(source, values)
    before = source.read_bytes()
    original = build_preview(source, max_size=64)

    with pytest.raises(PreviewError, match="不能是原始影像"):
        write_preview_geotiff(original, source)
    assert source.read_bytes() == before

    target = tmp_path / "preview.tif"
    written = write_preview_geotiff(original, target)
    assert Path(written) == target
    assert target.read_bytes() != before
    assert source.read_bytes() == before
