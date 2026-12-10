"""高分耕地提取（HRCFR）算法包的跨平台推理检查。"""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import rasterio
import pytest

from rs_algorithms.hrcfr import CLASS_COLORS, extract_cropland
from rs_algorithms.hrcfr.inference import _write_preview


def _write_four_band(path: Path, value: int = 120, *, crs: str | None = None) -> str:
    data = np.full((4, 16, 16), value, dtype=np.uint8)
    profile = {
        "driver": "GTiff",
        "height": 16,
        "width": 16,
        "count": 4,
        "dtype": "uint8",
    }
    if crs is not None:
        profile["crs"] = crs
        profile["transform"] = rasterio.transform.from_origin(500000, 5000000, 10, 10)
    with rasterio.open(path, "w", **profile) as dataset:
        dataset.write(data)
    return str(path)


def test_extract_cropland_writes_real_classification_without_fake_georef(tmp_path: Path):
    source = _write_four_band(tmp_path / "four-band.tif", crs=None)
    result = extract_cropland(source, tmp_path / "results")

    with rasterio.open(result.classification_path) as dataset:
        values = dataset.read(1)
        assert dataset.count == 1
        assert dataset.dtypes[0] == "uint8"
        # 输入没有 CRS 时不写伪造坐标系或地理变换。
        assert dataset.crs is None
        assert dataset.transform == rasterio.transform.Affine.identity()
        assert set(int(item) for item in np.unique(values)) <= {0, 1, 2}

    assert Path(result.preview_path).suffix.lower() == ".jpg"
    assert Path(result.preview_path).is_file()


def test_preview_palette_keeps_black_green_brown(tmp_path: Path):
    prediction = np.array([[0, 1, 2]], dtype=np.uint8)
    preview = _write_preview(prediction, tmp_path, "palette")
    image = cv2.imread(str(preview))
    assert image is not None
    rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
    # JPEG 有损，纯色块允许 ±2 的编码误差；不能把 RGB/BGR 写反。
    for column, expected in enumerate(CLASS_COLORS.values()):
        actual = rgb[0, column]
        assert np.all(np.abs(actual.astype(int) - np.array(expected)) <= 3), (
            column,
            expected,
            actual.tolist(),
        )


def test_input_with_fewer_than_four_bands_is_rejected_with_chinese_message(tmp_path: Path):
    path = tmp_path / "three-band.tif"
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        height=8,
        width=8,
        count=3,
        dtype="uint8",
    ) as dataset:
        dataset.write(np.zeros((3, 8, 8), dtype=np.uint8))

    with pytest.raises(ValueError, match="前 4 个波段"):
        extract_cropland(path, tmp_path / "results")
