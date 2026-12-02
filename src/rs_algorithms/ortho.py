"""RPC 加 DEM 正射，对齐 OrthoCorrection::Run。

黑边裁剪在桌面源码里仍是空接口，这里同样不改变输出范围。
几何变换使用 rasterio 调用的 GDAL RPC/DEM 变换，不另写一套重采样。
"""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import rasterio
from rasterio.crs import CRS
from rasterio.enums import Resampling
from rasterio.transform import RPCTransformer
from rasterio.warp import calculate_default_transform, reproject, transform as warp_transform

MAXIMUM_DIMENSION = 30000
MAXIMUM_PIXELS = 400_000_000
RESAMPLE = {
    "nearest": Resampling.nearest,
    "near": Resampling.nearest,
    "bilinear": Resampling.bilinear,
    "cubic": Resampling.cubic,
}
SCALAR_KEYS = (
    "LINE_OFF", "SAMP_OFF", "LAT_OFF", "LONG_OFF", "HEIGHT_OFF",
    "LINE_SCALE", "SAMP_SCALE", "LAT_SCALE", "LONG_SCALE", "HEIGHT_SCALE",
)
COEFFICIENT_KEYS = ("LINE_NUM_COEFF", "LINE_DEN_COEFF", "SAMP_NUM_COEFF", "SAMP_DEN_COEFF")


def ortho_correction(
    input_path: str,
    dem_path: str,
    output_path: str,
    resolution: float = 0.0,
    reference_path: str = "",
    resample: str = "bilinear",
    dem_height_datum: str = "ellipsoidal",
    remove_black_edge: bool = False,
) -> str:
    """对带 RPC 的影像做正射。参考影像只提供坐标系和分辨率。"""
    if resample not in RESAMPLE:
        raise ValueError("重采样只能是 nearest、bilinear 或 cubic")
    datum = dem_height_datum.lower()
    if datum not in {"ellipsoidal", "orthometric"}:
        raise ValueError("DEM 高程基准只能是 ellipsoidal 或 orthometric")
    source_path = Path(input_path)
    dem_file = Path(dem_path)
    destination = Path(output_path)
    if not source_path.is_file():
        raise ValueError(f"输入 RPC 影像不存在：{input_path}")
    if not dem_file.is_file():
        raise ValueError(f"DEM 不存在：{dem_path}")
    if not output_path:
        raise ValueError("输出路径不能为空")
    if source_path.resolve() == destination.resolve():
        raise ValueError("输出文件不能覆盖输入影像")
    if destination.exists():
        raise ValueError(f"输出文件已经存在：{output_path}")
    if destination.parent and not destination.parent.exists():
        raise ValueError(f"输出目录不存在：{destination.parent}")
    if reference_path and not Path(reference_path).is_file():
        raise ValueError(f"参考影像不存在：{reference_path}")

    with rasterio.open(source_path) as source, rasterio.open(dem_file) as dem:
        _check_rpc(source)
        _validate_dem(dem)
        _check_dem_coverage(source, dem)
        target = _target_crs(source, reference_path)
        output_resolution = _output_resolution(resolution, reference_path)
        shift = "YES" if datum == "orthometric" else "NO"
        transform, width, height = calculate_default_transform(
            CRS.from_epsg(4326),
            target,
            source.width,
            source.height,
            rpcs=source.rpcs,
            resolution=output_resolution,
            RPC_DEM=str(dem_file),
            RPC_DEM_APPLY_VDATUM_SHIFT=shift,
        )
        if width > MAXIMUM_DIMENSION or height > MAXIMUM_DIMENSION or width * height > MAXIMUM_PIXELS:
            raise ValueError("正射输出尺寸超过桌面允许的上限，请增大输出分辨率")
        nodata = source.nodata
        dtype = source.dtypes[0]
        destination_array = np.zeros((source.count, height, width), dtype=dtype)
        for band in range(1, source.count + 1):
            reproject(
                source=rasterio.band(source, band),
                destination=destination_array[band - 1],
                src_crs=CRS.from_epsg(4326),
                dst_crs=target,
                dst_transform=transform,
                src_nodata=nodata,
                dst_nodata=nodata,
                resampling=RESAMPLE[resample],
                rpcs=source.rpcs,
                RPC_DEM=str(dem_file),
                RPC_DEM_APPLY_VDATUM_SHIFT=shift,
                num_threads=2,
            )
    profile = {
        "driver": "GTiff",
        "height": height,
        "width": width,
        "count": destination_array.shape[0],
        "dtype": dtype,
        "crs": target,
        "transform": transform,
    }
    if nodata is not None:
        profile["nodata"] = nodata
    with rasterio.open(destination, "w", **profile) as result:
        result.write(destination_array)
    _validate_output(destination, output_resolution)
    if remove_black_edge:
        # 桌面 OrthoCorrection::Run 只记录警告，不裁剪范围。
        return str(destination)
    return str(destination)


def _check_rpc(dataset) -> None:
    tags = {key.upper(): value for key, value in dataset.tags(ns="RPC").items()}
    if not tags:
        raise ValueError("输入影像没有可用的 RPC 元数据")
    for key in SCALAR_KEYS:
        if key not in tags:
            raise ValueError(f"RPC 字段缺失：{key}")
        try:
            value = float(str(tags[key]).split()[0])
        except ValueError as exc:
            raise ValueError(f"RPC 字段不是数值：{key}") from exc
        if not math.isfinite(value):
            raise ValueError(f"RPC 字段不是有限数值：{key}")
        if key.endswith("_SCALE") and value <= 0:
            raise ValueError(f"RPC 缩放必须大于 0：{key}")
    for key in COEFFICIENT_KEYS:
        parts = str(tags.get(key, "")).split()
        if len(parts) != 20:
            raise ValueError(f"RPC 系数必须是 20 个：{key}")
        for part in parts:
            value = float(part)
            if not math.isfinite(value):
                raise ValueError(f"RPC 系数不是有限数值：{key}")


def _validate_dem(dataset) -> None:
    if dataset.width <= 0 or dataset.height <= 0 or dataset.count < 1:
        raise ValueError("DEM 尺寸或波段数无效")
    if dataset.crs is None:
        raise ValueError("DEM 没有坐标系")
    try:
        _ = ~dataset.transform
    except Exception as exc:
        raise ValueError("DEM 仿射变换不可逆") from exc


def _check_dem_coverage(source, dem) -> None:
    rpc = source.rpcs
    height_offset = float(rpc.height_off)
    height_scale = abs(float(rpc.height_scale))
    heights = (height_offset - height_scale, height_offset, height_offset + height_scale)
    max_column = source.width - 1
    max_row = source.height - 1
    columns: list[float] = []
    rows: list[float] = []
    levels: list[float] = []
    for height in heights:
        for index in range(21):
            fraction = index / 20.0
            samples = (
                (fraction * max_column, 0.0),
                (float(max_column), fraction * max_row),
                ((1.0 - fraction) * max_column, float(max_row)),
                (0.0, (1.0 - fraction) * max_row),
            )
            for column, row in samples:
                columns.append(column)
                rows.append(row)
                levels.append(height)
    longitudes, latitudes = RPCTransformer(rpc).xy(rows, columns, zs=levels)
    xs, ys = warp_transform(CRS.from_epsg(4326), dem.crs, longitudes, latitudes)
    inverse = ~dem.transform
    tolerance = 0.5
    for x_value, y_value in zip(xs, ys):
        column, row = inverse @ (x_value, y_value)
        if (
            column < -tolerance
            or row < -tolerance
            or column > dem.width - 1 + tolerance
            or row > dem.height - 1 + tolerance
        ):
            raise ValueError("DEM 没有完整覆盖 RPC 影像范围")


def _target_crs(source, reference_path: str) -> CRS:
    if reference_path:
        with rasterio.open(reference_path) as reference:
            if reference.crs is None or not reference.crs.is_projected:
                raise ValueError("提供参考影像时，它必须有投影坐标系")
            return reference.crs
    longitude = float(source.rpcs.long_off)
    latitude = float(source.rpcs.lat_off)
    if longitude < -180 or longitude > 180 or latitude < -80 or latitude > 84:
        raise ValueError("RPC 中心超出标准 UTM 经纬度范围")
    zone = max(1, min(60, int(math.floor((longitude + 180.0) / 6.0)) + 1))
    epsg = (32600 if latitude >= 0 else 32700) + zone
    return CRS.from_epsg(epsg)


def _output_resolution(requested: float, reference_path: str) -> float:
    if math.isfinite(requested) and requested > 0:
        return float(requested)
    if not reference_path:
        raise ValueError("没有参考影像时，输出分辨率必须大于 0")
    with rasterio.open(reference_path) as reference:
        if reference.crs is None or not reference.crs.is_projected:
            raise ValueError("参考影像必须有投影坐标系才能读取分辨率")
        transform = reference.transform
        pixel_width = math.hypot(transform.a, transform.b)
        pixel_height = math.hypot(transform.d, transform.e)
        if pixel_width <= 0 or pixel_height <= 0:
            raise ValueError("参考影像像元大小无效")
        if abs(pixel_width - pixel_height) / max(pixel_width, pixel_height) > 0.01:
            raise ValueError("参考影像不是近似正方形像元，不能自动确定单一分辨率")
        return (pixel_width + pixel_height) / 2.0


def _validate_output(path: Path, expected_resolution: float) -> None:
    with rasterio.open(path) as dataset:
        if dataset.width <= 0 or dataset.height <= 0 or dataset.count <= 0:
            raise ValueError("正射输出尺寸无效")
        if dataset.crs is None:
            raise ValueError("正射输出没有坐标系")
        transform = dataset.transform
        x_resolution = math.hypot(transform.a, transform.b)
        y_resolution = math.hypot(transform.d, transform.e)
        tolerance = max(1e-9, expected_resolution * 1e-6)
        if abs(x_resolution - expected_resolution) > tolerance or abs(y_resolution - expected_resolution) > tolerance:
            raise ValueError("正射输出像元大小与请求不一致")
