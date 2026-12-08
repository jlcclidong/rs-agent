"""快视图降采样、拉伸与 NoData 处理测试。"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
import rasterio
from rasterio.enums import Resampling
from rasterio.io import DatasetReader

from rs_agent.desktop import PreviewError, build_preview, read_raster_metadata, write_preview_geotiff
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
