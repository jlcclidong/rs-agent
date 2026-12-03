"""桌面层轻量栅格元数据读取测试。"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
import rasterio
from rasterio.crs import CRS
from rasterio.io import DatasetReader

from rs_agent.desktop import read_raster_metadata
from tests.raster_factory import CRS_UTM, TRANSFORM, write_tif


def test_read_raster_metadata_matches_written_file(tmp_path: Path) -> None:
    """元数据应与写入测试 GeoTIFF 时的尺寸、波段、类型和地理参考一致。"""
    path = tmp_path / "stack.tif"
    array = np.arange(2 * 3 * 4, dtype=np.int16).reshape(2, 3, 4)
    write_tif(path, array, nodata=-9999)

    metadata = read_raster_metadata(path)

    assert metadata.width == 4
    assert metadata.height == 3
    assert metadata.band_count == 2
    assert metadata.dtype == "int16"
    assert metadata.band_dtypes == ("int16", "int16")
    assert metadata.crs == CRS_UTM
    assert metadata.crs_epsg == 32650
    assert metadata.transform == TRANSFORM
    assert metadata.resolution == (10.0, 10.0)
    assert metadata.nodata == -9999.0
    assert metadata.band_nodata == (-9999.0, -9999.0)


def test_read_raster_metadata_does_not_read_pixels(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """读取元数据不得调用 dataset.read()，避免加载整幅像元。"""
    path = tmp_path / "small.tif"
    write_tif(path, np.ones((2, 2), dtype=np.float32))

    def forbidden_read(*args: object, **kwargs: object) -> None:
        raise AssertionError("读取元数据时不应调用 dataset.read()")

    monkeypatch.setattr(DatasetReader, "read", forbidden_read)
    metadata = read_raster_metadata(path)
    assert metadata.width == 2
    assert metadata.height == 2


def test_read_raster_metadata_reports_unreadable_input(tmp_path: Path) -> None:
    """普通文本文件或不存在路径应给出可捕获的 ValueError。"""
    text_file = tmp_path / "not-a-raster.txt"
    text_file.write_text("不是栅格", encoding="utf-8")

    with pytest.raises(ValueError, match="无法读取栅格元数据"):
        read_raster_metadata(text_file)
    with pytest.raises(ValueError, match="无法读取栅格元数据"):
        read_raster_metadata(tmp_path / "missing.tif")


def test_metadata_keeps_crs_object(tmp_path: Path) -> None:
    """没有坐标系时 CRS 为 None，不应伪造地理参考。"""
    path = tmp_path / "plain.tif"
    write_tif(path, np.zeros((2, 2), dtype=np.float32), crs=None)
    metadata = read_raster_metadata(path)
    assert metadata.crs is None
    assert metadata.crs_epsg is None
    assert metadata.crs_wkt is None


def test_read_raster_metadata_accepts_epsg_crs(tmp_path: Path) -> None:
    """CRS 对象可与其他 rasterio CRS 直接比较。"""
    path = tmp_path / "epsg.tif"
    write_tif(path, np.zeros((2, 2), dtype=np.float32), crs=CRS.from_epsg(4326))
    metadata = read_raster_metadata(path)
    assert metadata.crs == CRS.from_epsg(4326)


def test_read_raster_metadata_can_serialize_result(tmp_path: Path) -> None:
    """元数据字段应可转换成 JSON 友好的普通字典。"""
    path = tmp_path / "serialize.tif"
    write_tif(path, np.zeros((1, 2, 2), dtype=np.float32))
    payload = read_raster_metadata(path).to_dict()
    assert payload["width"] == 2
    assert payload["band_dtypes"] == ["float32"]
    assert isinstance(payload["transform"], list)
    with rasterio.open(path) as dataset:
        assert payload["crs_epsg"] == dataset.crs.to_epsg()
