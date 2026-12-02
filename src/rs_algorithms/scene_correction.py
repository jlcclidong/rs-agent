"""Landsat-8、哨兵-2 和高分的整景大气校正。

像元公式和 6S 输入对齐桌面源码。栅格读写用 rasterio，不调用 GeoDa。
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import rasterio

from .atmosphere import apply_landsat8, apply_reflectance
from .scene_metadata import (
    bundled_radiometry_config,
    find_landsat_band,
    find_landsat_mtl,
    find_sentinel_bands,
    gaofen_srf,
    gaofen_wavelength,
    parse_gaofen_xml,
    parse_landsat_mtl,
    parse_sentinel_xml,
)
from .sentinel_responses import S2A_RESPONSES
from .sixs import landsat8, run

SENTINEL_BANDS = ["B02", "B03", "B04", "B05", "B06", "B07", "B08", "B8A", "B11", "B12"]


def _write_array(path: Path, array: np.ndarray, template, nodata) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    profile = {
        "driver": "GTiff",
        "height": int(array.shape[-2]),
        "width": int(array.shape[-1]),
        "count": 1 if array.ndim == 2 else int(array.shape[0]),
        "dtype": array.dtype,
        "crs": template.crs,
        "transform": template.transform,
        "nodata": nodata,
    }
    data = array if array.ndim == 3 else array[np.newaxis, ...]
    with rasterio.open(path, "w", **profile) as dataset:
        dataset.write(data)


def atmospheric_landsat8(input_dir: str, output_dir: str, executable: str | None = None) -> dict:
    """给 Landsat-8 产品目录，写出 Band1_SR.tif 到 Band7_SR.tif 和叠加文件。"""
    mtl_path = find_landsat_mtl(input_dir)
    meta = parse_landsat_mtl(mtl_path.read_text(encoding="utf-8", errors="replace"))
    destination = Path(output_dir)
    destination.mkdir(parents=True, exist_ok=True)
    written: list[str] = []
    for band in range(1, 8):
        source = find_landsat_band(input_dir, band)
        if source is None:
            continue
        if band not in meta["rad_gain"] or band not in meta["rad_bias"]:
            raise ValueError(f"MTL 缺少第 {band} 波段的 RADIANCE_MULT/ADD")
        coefficients = landsat8(
            band,
            meta["sza"],
            meta["saz"],
            meta["month"],
            meta["day"],
            meta["atmos_mode"],
            aot=meta["aot"],
            mean_dem=meta["mean_dem"],
            executable=executable,
        )
        with rasterio.open(source) as dataset:
            samples = dataset.read(1).astype(np.float64).reshape(-1)
            corrected = apply_landsat8(
                samples,
                coefficients["xa"],
                coefficients["xb"],
                coefficients["xc"],
                meta["rad_gain"][band],
                meta["rad_bias"][band],
            )
            array = np.asarray(corrected, dtype=np.int16).reshape(dataset.height, dataset.width)
            output = destination / f"Band{band}_SR.tif"
            _write_array(output, array, dataset, -9999)
            written.append(str(output))
    if not written:
        raise ValueError(f"目录里没有可校正的 Landsat-8 波段：{input_dir}")
    stacked = destination / "Landsat8_SR_Stacked.tif"
    _stack_same_grid(written, stacked)
    return {
        "mtl": str(mtl_path),
        "bands": written,
        "stacked": str(stacked),
        "sza": meta["sza"],
        "saz": meta["saz"],
        "atmos_mode": meta["atmos_mode"],
        "aot": meta["aot"],
        "mean_dem": meta["mean_dem"],
    }


def _stack_same_grid(paths: list[str], output: Path) -> None:
    arrays = []
    template = None
    with rasterio.open(paths[0]) as first:
        template_profile = first.profile.copy()
        height, width = first.height, first.width
        nodata = first.nodata
    for path in paths:
        with rasterio.open(path) as dataset:
            if dataset.width != width or dataset.height != height:
                raise ValueError(f"校正波段尺寸不一致：{path}")
            arrays.append(dataset.read(1))
    stack = np.stack(arrays, axis=0)
    template_profile.update(count=len(arrays), nodata=nodata)
    output.parent.mkdir(parents=True, exist_ok=True)
    with rasterio.open(output, "w", **template_profile) as dataset:
        dataset.write(stack)


def sentinel_input(meta: dict, response: dict) -> str:
    """哨兵 6S 输入，对应 Sentinel CreateInput。"""
    lines = [
        "0",
        (
            f"{meta['sza']:.6f} {meta['saz']:.6f} {meta['vza']:.6f} "
            f"{meta['vaz']:.6f} {meta['month']} {meta['day']}"
        ),
        str(meta["atmos_mode"]),
        "1",
        "0",
        f"{meta['aot']:.6f}",
        f"{-meta['altitude']:.6f}",
        "-1000",
        "1 User's defined filtered function",
        response["range"],
    ]
    row: list[str] = []
    for index, value in enumerate(response["values"], start=1):
        row.append(f"{float(value):.8f}")
        if index % 8 == 0:
            lines.append(" ".join(row))
            row = []
    if row:
        lines.append(" ".join(row))
    lines.extend(["0", "0", "0", "0.36", "0", "0.100000", ""])
    return "\n".join(lines)


def atmospheric_sentinel2(
    tile_path: str,
    xml_path: str,
    output_dir: str,
    executable: str | None = None,
) -> dict:
    """校正哨兵瓦片里的 B02 到 B12，并写出 Sentinel2_SR_Stacked.tif。"""
    xml = Path(xml_path)
    if not xml.is_file():
        raise ValueError(f"哨兵元数据不存在：{xml_path}")
    meta = parse_sentinel_xml(xml.read_text(encoding="utf-8", errors="replace"))
    if not meta["loaded"]:
        raise ValueError(f"哨兵 XML 缺少成像时间或太阳角度：{xml_path}")
    files = find_sentinel_bands(tile_path, SENTINEL_BANDS)
    destination = Path(output_dir)
    destination.mkdir(parents=True, exist_ok=True)
    written: list[str] = []
    names: list[str] = []
    for band in SENTINEL_BANDS:
        source = files.get(band)
        if source is None:
            raise ValueError(f"未找到哨兵波段 {band}")
        if band not in S2A_RESPONSES:
            raise ValueError(f"缺少 {band} 的光谱响应")
        coefficients = run(sentinel_input(meta, S2A_RESPONSES[band]), executable=executable)
        output = destination / f"{band}_SR.tif"
        _apply_reflectance_file(source, output, coefficients)
        written.append(str(output))
        names.append(band)
    stacked = destination / "Sentinel2_SR_Stacked.tif"
    _stack_sentinel(written, stacked)
    return {"bands": written, "stacked": str(stacked), "names": names, "atmos_mode": meta["atmos_mode"]}


def _apply_reflectance_file(source: Path, output: Path, coefficients: dict) -> None:
    with rasterio.open(source) as dataset:
        samples = dataset.read(1).astype(np.float64).reshape(-1)
        corrected = apply_reflectance(
            samples,
            coefficients["xa"],
            coefficients["xb"],
            coefficients["xc"],
            scale=10000.0,
            input_nodata=None if dataset.nodata is None else float(dataset.nodata),
        )
        array = np.asarray(corrected, dtype=np.float32).reshape(dataset.height, dataset.width)
        _write_array(output, array, dataset, -9999.0)


def _stack_sentinel(paths: list[str], output: Path) -> None:
    with rasterio.open(paths[0]) as reference:
        width, height = reference.width, reference.height
        transform = reference.transform
        crs = reference.crs
    layers = []
    for path in paths:
        with rasterio.open(path) as dataset:
            band = dataset.read(1)
            if dataset.width == width and dataset.height == height:
                layers.append(band)
                continue
            if dataset.width * 2 == width and dataset.height * 2 == height:
                layers.append(np.repeat(np.repeat(band, 2, axis=0), 2, axis=1)[:height, :width])
                continue
            raise ValueError(f"波段网格与参考波段不匹配：{path}")
    stack = np.stack(layers, axis=0).astype(np.float32)
    profile = {
        "driver": "GTiff",
        "height": height,
        "width": width,
        "count": stack.shape[0],
        "dtype": "float32",
        "crs": crs,
        "transform": transform,
        "nodata": -9999.0,
    }
    with rasterio.open(output, "w", **profile) as dataset:
        dataset.write(stack)


def gaofen_input(meta: dict, start: float, end: float, srf: list[float], mean_dem: float) -> str:
    """高分 6S 输入。5 到 8 月用大气模式 2，其余用 5。"""
    atmos = 2 if 4 < meta["month"] < 9 else 5
    header = [
        "0",
        f"{meta['solar_z']:.6f} {meta['solar_a']:.6f} 0.000000 0.000000 {meta['month']} {meta['day']}",
        str(atmos),
        "1",
        "0",
        "0.144970",
        "0.1",
        f"{-float(mean_dem):.6f}",
        "1",
        f"{start:.6f} {end:.6f}",
        " ".join(f"{value:.6f}" for value in srf),
        "0",
        "0",
        "0",
        "0.36",
        "0",
        "0.100000",
        "",
    ]
    return "\n".join(header)


def atmospheric_gf(
    tiff_path: str,
    xml_path: str,
    output_path: str = "",
    config_path: str = "",
    executable: str | None = None,
    mean_dem: float | None = None,
) -> str:
    """校正高分多波段 TIFF。像元先除以 10000，再套 6S 系数，与桌面循环一致。"""
    source_path = Path(tiff_path)
    xml = Path(xml_path)
    if not source_path.is_file():
        raise ValueError(f"高分影像不存在：{tiff_path}")
    if not xml.is_file():
        raise ValueError(f"高分 XML 不存在：{xml_path}")
    config_file = Path(config_path) if config_path else bundled_radiometry_config()
    config = json.loads(config_file.read_text(encoding="utf-8"))
    if mean_dem is None:
        configured = config.get("meanDEM", 0.0)
        mean_dem = float(configured) if isinstance(configured, (int, float)) else 0.0
    if executable is None:
        sixs_config = config.get("6S", {})
        if isinstance(sixs_config, dict) and sixs_config.get("exe"):
            executable = str(sixs_config["exe"])
    destination = Path(output_path) if output_path else source_path.with_name(f"{source_path.stem}_corrected.tiff")
    with rasterio.open(source_path) as dataset:
        meta = parse_gaofen_xml(xml.read_text(encoding="utf-8", errors="replace"), dataset.count)
        if not math.isfinite(meta["solar_a"]):
            raise ValueError("高分 XML 缺少有效的太阳方位角")
        layers = []
        for band in range(1, dataset.count + 1):
            start, end = gaofen_wavelength(config, meta["satellite_id"], meta["sensor_id"], band)
            response = gaofen_srf(config, meta["satellite_id"], meta["sensor_id"], band, start, end)
            coefficients = run(
                gaofen_input(meta, start, end, response, mean_dem),
                executable=executable,
            )
            samples = dataset.read(band).astype(np.float64).reshape(-1)
            corrected = apply_reflectance(
                samples,
                coefficients["xa"],
                coefficients["xb"],
                coefficients["xc"],
                scale=10000.0,
                input_nodata=None if dataset.nodata is None else float(dataset.nodata),
            )
            layers.append(np.asarray(corrected, dtype=np.float32).reshape(dataset.height, dataset.width))
        stack = np.stack(layers, axis=0)
        profile = dataset.profile.copy()
        profile.update(driver="GTiff", dtype="float32", count=dataset.count, nodata=-9999.0)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with rasterio.open(destination, "w", **profile) as result:
        result.write(stack)
    return str(destination)
