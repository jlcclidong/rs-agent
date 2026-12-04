#!/usr/bin/env python3
"""rs-agent 桌面壳的本地计算 sidecar。

sidecar 只监听回环地址，启动后立刻在 stdout 打印一行握手 JSON，随后才在
请求处理里惰性导入 rasterio / numpy / rs-agent，避免重依赖拖慢 Electron 的
启动超时：

    {"event": "listening", "host": "127.0.0.1", "port": 43127}

HTTP 接口（请求与响应都是 JSON）：

* ``GET  /health``         健康检查，``mode`` 为 ``index-service``。
* ``POST /scene/open``     检查一景或多波段角色路径的元数据与可用性。
* ``POST /index/compute``  薄封装 ``rs_agent.services.indices.IndexService``。
* ``POST /preview``        从真实影像/计算结果生成快视图并另存新文件。

本模块不读取或回写 ``.env``，也不把计算路径接到 Electron 渲染进程。
"""

from __future__ import annotations

import argparse
import json
import math
import os
import secrets
import struct
import sys
import time
import traceback
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Mapping

SERVICE_NAME = "rs-agent-sidecar"
SERVICE_MODE = "index-service"
MAX_REQUEST_BYTES = 16 * 1024 * 1024
_EPSILON = 1e-12

_MODULES: dict[str, Any] = {}


class RequestError(ValueError):
    """请求无法处理时返回给客户端的可预期错误。"""

    def __init__(self, message: str, *, code: str = "invalid_request", status: int = 400):
        super().__init__(message)
        self.code = code
        self.status = status


def _lazy_modules() -> dict[str, Any]:
    """请求到达后才导入重依赖，保证 listening 握手不被导入拖慢。"""
    if not _MODULES:
        from rs_agent.desktop.preview import (  # noqa: PLC0415
            PreviewError,
            build_preview,
            write_preview_geotiff,
        )
        from rs_agent.io.raster import read_raster_header  # noqa: PLC0415
        from rs_agent.services.indices import (  # noqa: PLC0415
            BandInput,
            IndexService,
            NeedsInput,
            SceneMetadata,
        )

        _MODULES.update(
            {
                "PreviewError": PreviewError,
                "build_preview": build_preview,
                "write_preview_geotiff": write_preview_geotiff,
                "read_raster_header": read_raster_header,
                "BandInput": BandInput,
                "IndexService": IndexService,
                "NeedsInput": NeedsInput,
                "SceneMetadata": SceneMetadata,
            }
        )
    return _MODULES


def _json_ready(value: Any) -> Any:
    """把 Path、numpy 标量与非有限浮点转成标准 JSON 可接受的值。"""
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, Mapping):
        return {str(key): _json_ready(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_json_ready(item) for item in value]
    if isinstance(value, bool) or value is None or isinstance(value, (int, str)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    # numpy 标量通常有 item()，但这里不主动导入 numpy。
    item = getattr(value, "item", None)
    if callable(item):
        try:
            return _json_ready(item())
        except (TypeError, ValueError):
            pass
    return str(value)


def _resolve_path(value: Any, *, field: str) -> Path:
    if not isinstance(value, str) or not value.strip():
        raise RequestError(f"{field} 必须是非空路径字符串")
    return Path(value).expanduser().resolve()


def _optional_path(value: Any, *, field: str) -> Path | None:
    if value is None:
        return None
    return _resolve_path(value, field=field)


def _resolve_path_hint(value: Any, *, field: str) -> str | None:
    path = _optional_path(value, field=field)
    return None if path is None else str(path)


def _int_value(value: Any, *, field: str, minimum: int | None = None) -> int:
    try:
        result = int(value)
    except (TypeError, ValueError) as exc:
        raise RequestError(f"{field} 必须是整数") from exc
    if minimum is not None and result < minimum:
        raise RequestError(f"{field} 必须大于等于 {minimum}")
    return result


def _float_value(value: Any, *, field: str) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise RequestError(f"{field} 必须是数字") from exc
    if not math.isfinite(result):
        raise RequestError(f"{field} 必须是有限数")
    return result


def _scale_offset(raw_scale: float, raw_offset: float) -> tuple[float | None, float | None, bool]:
    """沿用 RasterHeader 的约定：1.0/0.0 表示文件没有写 scale/offset。"""
    present = not (
        math.isclose(float(raw_scale), 1.0, rel_tol=0, abs_tol=_EPSILON)
        and math.isclose(float(raw_offset), 0.0, rel_tol=0, abs_tol=_EPSILON)
    )
    return (float(raw_scale) if present else None, float(raw_offset) if present else None, present)


def _inspect_file(path: Path) -> dict[str, Any]:
    modules = _lazy_modules()
    try:
        header = modules["read_raster_header"](str(path))
    except (OSError, ValueError) as exc:
        raise RequestError(
            f"无法读取栅格：{path}（{exc}）",
            code="raster_unreadable",
        ) from exc

    from rasterio.transform import array_bounds  # noqa: PLC0415

    left, bottom, right, top = array_bounds(header.height, header.width, header.transform)
    dtypes = list(header.dtypes)
    dtype = dtypes[0] if dtypes and len(set(dtypes)) == 1 else "mixed"
    scale_offset_pairs = [
        _scale_offset(header.band_scales[index], header.band_offsets[index])
        for index in range(header.count)
    ]
    bands: list[dict[str, Any]] = []
    for index in range(header.count):
        scale, offset, present = scale_offset_pairs[index]
        bands.append(
            {
                "band": index + 1,
                "dtype": header.dtypes[index],
                "nodata": header.band_nodata[index],
                "description": header.band_descriptions[index],
                "scale": scale,
                "offset": offset,
                "scale_offset_present": present,
                "tags": dict(header.band_tags[index]),
            }
        )

    metadata = {
        "path": str(path),
        "width": header.width,
        "height": header.height,
        "band_count": header.count,
        "dtype": dtype,
        "band_dtypes": dtypes,
        "crs": None if header.crs is None else header.crs.to_string(),
        "crs_epsg": None if header.crs is None else header.crs.to_epsg(),
        "crs_wkt": None if header.crs is None else header.crs.to_wkt(),
        "transform": list(header.transform)[:6],
        "resolution": [abs(float(header.transform.a)), abs(float(header.transform.e))],
        "bounds": [float(left), float(bottom), float(right), float(top)],
        "nodata": header.nodata,
        "band_nodata": list(header.band_nodata),
        "band_descriptions": list(header.band_descriptions),
        "band_scales": [item[0] for item in scale_offset_pairs],
        "band_offsets": [item[1] for item in scale_offset_pairs],
        "band_scale_offset_present": [item[2] for item in scale_offset_pairs],
        "tags": dict(header.tags),
        "band_tags": [dict(item) for item in header.band_tags],
    }
    return {"path": str(path), "metadata": metadata, "bands": bands}


def _parse_band_specs(value: Any) -> list[dict[str, Any]]:
    if value is None:
        raise RequestError("bands 必须是对象或数组")
    if isinstance(value, Mapping):
        items = list(value.items())
    elif isinstance(value, list):
        items = []
        for index, item in enumerate(value):
            if not isinstance(item, Mapping) or "role" not in item:
                raise RequestError(f"bands[{index}] 必须是带 role 的对象")
            item = dict(item)
            role = item.pop("role")
            items.append((role, item))
    else:
        raise RequestError("bands 必须是对象或数组")

    allowed = {
        "path",
        "band",
        "scale",
        "offset",
        "product",
        "metadata_path",
        "metadata_band",
    }
    specs: list[dict[str, Any]] = []
    for raw_role, raw_value in items:
        role = str(raw_role).strip().lower()
        if not role:
            raise RequestError("波段角色不能为空")
        if isinstance(raw_value, str):
            raw_value = {"path": raw_value}
        if not isinstance(raw_value, Mapping):
            raise RequestError(f"波段 {role} 必须是路径字符串或对象")
        unknown = set(raw_value) - allowed
        if unknown:
            raise RequestError(f"波段 {role} 含有未知字段：{', '.join(sorted(unknown))}")
        path = _resolve_path(raw_value.get("path"), field=f"bands.{role}.path")
        band = _int_value(raw_value.get("band", 1), field=f"bands.{role}.band", minimum=1)
        scale = None
        offset = None
        if raw_value.get("scale") is not None:
            scale = _float_value(raw_value["scale"], field=f"bands.{role}.scale")
        if raw_value.get("offset") is not None:
            offset = _float_value(raw_value["offset"], field=f"bands.{role}.offset")
        product = raw_value.get("product")
        if product is not None and not isinstance(product, str):
            raise RequestError(f"bands.{role}.product 必须是字符串")
        metadata_path = _resolve_path_hint(
            raw_value.get("metadata_path"), field=f"bands.{role}.metadata_path"
        )
        metadata_band = raw_value.get("metadata_band")
        if metadata_band is not None:
            metadata_band = _int_value(
                metadata_band, field=f"bands.{role}.metadata_band", minimum=1
            )
        specs.append(
            {
                "role": role,
                "path": str(path),
                "band": band,
                "scale": scale,
                "offset": offset,
                "product": product,
                "metadata_path": metadata_path,
                "metadata_band": metadata_band,
            }
        )
    return specs


def _parse_metadata(value: Any) -> Any:
    if value is None:
        return None
    if not isinstance(value, Mapping):
        raise RequestError("metadata 必须是对象")
    allowed = {
        "product",
        "sentinel_xml",
        "landsat_mtl",
        "quantification_value",
        "boa_add_offset",
        "landsat_collection",
        "landsat_processing_level",
        "reflectance_gain",
        "reflectance_offset",
    }
    unknown = set(value) - allowed
    if unknown:
        raise RequestError(f"metadata 含有未知字段：{', '.join(sorted(unknown))}")
    modules = _lazy_modules()
    product = value.get("product")
    if product is not None and not isinstance(product, str):
        raise RequestError("metadata.product 必须是字符串")
    quantification = value.get("quantification_value")
    if quantification is not None:
        quantification = _float_value(
            quantification, field="metadata.quantification_value"
        )
    collection = value.get("landsat_collection")
    if collection is not None:
        collection = _int_value(collection, field="metadata.landsat_collection")
    level = value.get("landsat_processing_level")
    if level is not None and not isinstance(level, str):
        raise RequestError("metadata.landsat_processing_level 必须是字符串")
    return modules["SceneMetadata"](
        product=product,
        sentinel_xml=_resolve_path_hint(
            value.get("sentinel_xml"), field="metadata.sentinel_xml"
        ),
        landsat_mtl=_resolve_path_hint(
            value.get("landsat_mtl"), field="metadata.landsat_mtl"
        ),
        quantification_value=quantification,
        boa_add_offset=_float_mapping(
            value.get("boa_add_offset"), field="metadata.boa_add_offset", int_keys=False
        ),
        landsat_collection=collection,
        landsat_processing_level=level,
        reflectance_gain=_float_mapping(
            value.get("reflectance_gain"), field="metadata.reflectance_gain", int_keys=True
        ),
        reflectance_offset=_float_mapping(
            value.get("reflectance_offset"), field="metadata.reflectance_offset", int_keys=True
        ),
    )


def _float_mapping(
    value: Any, *, field: str, int_keys: bool
) -> dict[Any, float] | None:
    if value is None:
        return None
    if not isinstance(value, Mapping):
        raise RequestError(f"{field} 必须是对象")
    result: dict[Any, float] = {}
    for key, item in value.items():
        if int_keys:
            try:
                parsed_key: Any = int(key)
            except (TypeError, ValueError) as exc:
                raise RequestError(f"{field} 的键必须是整数") from exc
        elif key is None:
            parsed_key = None
        else:
            try:
                parsed_key = int(key)
            except (TypeError, ValueError):
                parsed_key = str(key).strip().lower()
        result[parsed_key] = _float_value(item, field=f"{field}.{key}")
    return result


def _inspect_scene(payload: Mapping[str, Any]) -> dict[str, Any]:
    bands_value = payload.get("bands")
    path_value = payload.get("path") or payload.get("raster_path")
    if bands_value is None and not path_value:
        raise RequestError("请提供 path 或 bands")

    if bands_value is not None:
        specs = _parse_band_specs(bands_value)
        if not specs:
            raise RequestError("bands 不能为空")
        unique_paths: list[Path] = []
        seen: set[str] = set()
        for spec in specs:
            path = Path(spec["path"])
            if str(path) not in seen:
                seen.add(str(path))
                unique_paths.append(path)
        inspected = {str(path): _inspect_file(path) for path in unique_paths}
        roles_by_path: dict[str, list[str]] = {str(path): [] for path in unique_paths}
        band_entries: list[dict[str, Any]] = []
        for spec in specs:
            path = spec["path"]
            info = inspected[path]
            roles_by_path[path].append(spec["role"])
            if spec["band"] > info["metadata"]["band_count"]:
                raise RequestError(
                    f"{path} 只有 {info['metadata']['band_count']} 个波段，"
                    f"无法检查第 {spec['band']} 波段",
                    code="band_missing",
                )
            entry = dict(info["bands"][spec["band"] - 1])
            entry["role"] = spec["role"]
            entry["path"] = path
            band_entries.append(entry)

        files = []
        for path in unique_paths:
            info = inspected[str(path)]
            files.append(
                {
                    **info,
                    "roles": roles_by_path[str(path)],
                }
            )
        provided = {spec["role"] for spec in specs}
        available = {
            index: all(role in provided for role in roles)
            for index, roles in (
                ("ndvi", ("red", "nir")),
                ("ndwi", ("green", "nir")),
                ("evi", ("blue", "red", "nir")),
                ("savi", ("red", "nir")),
            )
        }
        return {
            "ok": True,
            "scene": {
                "path": specs[0]["path"],
                "files": files,
                "bands": band_entries,
                "provided_roles": sorted(provided),
                "available_indices": [name for name, ready in available.items() if ready],
            },
        }

    path = _resolve_path(path_value, field="path")
    info = _inspect_file(path)
    return {
        "ok": True,
        "scene": {
            "path": str(path),
            "files": [{**info, "roles": []}],
            "bands": [{**band, "role": None, "path": str(path)} for band in info["bands"]],
            "provided_roles": [],
            "available_indices": [],
            "note": "只检查了文件可读性；计算指数前仍需提供并确认波段角色。",
        },
    }


def _result_statistics(path: Path, nodata: float | None) -> dict[str, Any]:
    """分块读取本次写出的结果，给出真实像元统计（不是示意数字）。"""
    import numpy as np  # noqa: PLC0415
    import rasterio  # noqa: PLC0415
    from rasterio.windows import Window  # noqa: PLC0415

    total = 0
    count = 0
    minimum = math.inf
    maximum = -math.inf
    value_sum = 0.0
    square_sum = 0.0
    with rasterio.open(path) as dataset:
        total = int(dataset.width) * int(dataset.height)
        for row in range(0, dataset.height, 1024):
            for column in range(0, dataset.width, 1024):
                window = Window(
                    column,
                    row,
                    min(1024, dataset.width - column),
                    min(1024, dataset.height - row),
                )
                values = dataset.read(1, window=window)
                valid = np.isfinite(values)
                if nodata is not None and math.isfinite(float(nodata)):
                    valid &= values != float(nodata)
                selected = values[valid]
                if selected.size == 0:
                    continue
                count += int(selected.size)
                minimum = min(minimum, float(np.min(selected)))
                maximum = max(maximum, float(np.max(selected)))
                value_sum += float(np.sum(selected, dtype=np.float64))
                square_sum += float(np.sum(np.square(selected, dtype=np.float64)))
    if count == 0:
        return {
            "valid_pixels": 0,
            "total_pixels": total,
            "valid_ratio": 0.0,
            "min": None,
            "max": None,
            "mean": None,
            "std": None,
        }
    mean = value_sum / count
    variance = max(0.0, square_sum / count - mean * mean)
    return {
        "valid_pixels": count,
        "total_pixels": total,
        "valid_ratio": count / total if total else 0.0,
        "min": minimum,
        "max": maximum,
        "mean": mean,
        "std": math.sqrt(variance),
    }


def _compute_index(payload: Mapping[str, Any]) -> dict[str, Any]:
    index = payload.get("index")
    if not isinstance(index, str) or not index.strip():
        raise RequestError("index 必须是非空字符串")
    specs = _parse_band_specs(payload.get("bands"))
    if not specs:
        raise RequestError("bands 不能为空")
    modules = _lazy_modules()

    band_inputs: dict[str, Any] = {}
    for spec in specs:
        band_inputs[spec["role"]] = modules["BandInput"](
            role=spec["role"],
            path=spec["path"],
            band=spec["band"],
            scale=spec["scale"],
            offset=spec["offset"],
            product=spec["product"],
            metadata_path=spec["metadata_path"],
            metadata_band=spec["metadata_band"],
        )

    output_path = _optional_path(payload.get("output_path"), field="output_path")
    results_dir = _optional_path(payload.get("results_dir"), field="results_dir")
    chunk_size = payload.get("chunk_size")
    if chunk_size is not None:
        chunk_size = _int_value(chunk_size, field="chunk_size", minimum=1)
    max_pixels = payload.get("max_pixels")
    if max_pixels is not None:
        max_pixels = _int_value(max_pixels, field="max_pixels", minimum=1)
    output_nodata = payload.get("output_nodata")
    if output_nodata is not None:
        output_nodata = _float_value(output_nodata, field="output_nodata")
    params = payload.get("params")
    if params is not None:
        if not isinstance(params, Mapping):
            raise RequestError("params 必须是对象")
        params = {
            str(key): _float_value(item, field=f"params.{key}")
            for key, item in params.items()
        }

    service_kwargs: dict[str, Any] = {}
    if results_dir is not None:
        service_kwargs["results_dir"] = results_dir
    if chunk_size is not None:
        service_kwargs["chunk_size"] = chunk_size
    if "max_pixels" in payload:
        service_kwargs["max_pixels"] = max_pixels
    service = modules["IndexService"](**service_kwargs)

    compute_kwargs: dict[str, Any] = {
        "roles_confirmed": bool(payload.get("roles_confirmed", False)),
        "calibration_confirmed": bool(payload.get("calibration_confirmed", False)),
        "metadata": _parse_metadata(payload.get("metadata")),
        "params": params,
        "chunk_size": chunk_size,
        "max_pixels": max_pixels,
        "results_dir": results_dir,
    }
    if output_path is not None:
        compute_kwargs["output_path"] = output_path
    if output_nodata is not None:
        compute_kwargs["output_nodata"] = output_nodata

    outcome = service.compute(index, band_inputs, **compute_kwargs)
    if isinstance(outcome, modules["NeedsInput"]):
        return {"ok": False, **outcome.to_dict()}
    result = outcome.to_dict()
    result["statistics"] = _result_statistics(
        Path(outcome.output_path), outcome.output_nodata
    )
    return {"ok": True, **result}


def _png_chunk(tag: bytes, data: bytes) -> bytes:
    return (
        struct.pack(">I", len(data))
        + tag
        + data
        + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    )


def _encode_png(array: Any) -> bytes:
    """把 build_preview 返回的 uint8 灰度/RGB 数组编码成 PNG。

    Chromium 的 ``<img>`` 不能直接显示 GeoTIFF，所以 /preview 在请求
    ``png: true`` 时额外写一份可直接显示的 PNG；这里只用标准库，不新增依赖。
    """
    shape = tuple(int(item) for item in array.shape)
    if len(shape) == 2:
        height, width = shape
        color_type = 0
        rows = [array[row].tobytes() for row in range(height)]
    elif len(shape) == 3 and shape[2] == 3:
        height, width, _ = shape
        color_type = 2
        rows = [array[row].tobytes() for row in range(height)]
    else:  # pragma: no cover - build_preview 只产出灰度或 RGB
        raise RequestError("快视图数组必须是灰度或 RGB", code="preview_failed")
    raw = b"".join(b"\x00" + row for row in rows)
    header = struct.pack(">IIBBBBB", width, height, 8, color_type, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", header)
        + _png_chunk(b"IDAT", zlib.compress(raw, 6))
        + _png_chunk(b"IEND", b"")
    )


def _unique_png_path(geotiff_path: Path, source: Path) -> Path:
    directory = geotiff_path.parent
    stem = geotiff_path.stem
    while True:
        candidate = directory / f"{stem}_{secrets.token_hex(4)}.png"
        if not candidate.exists() and candidate.resolve() != source.resolve():
            return candidate


def _write_preview_png(preview: Any, geotiff_path: Path, source: Path) -> Path:
    target = _unique_png_path(geotiff_path, source)
    try:
        target.write_bytes(_encode_png(preview.array))
    except OSError as exc:
        raise RequestError(f"无法写出预览 PNG：{target}（{exc}）", code="preview_failed") from exc
    return target


def _preview(payload: Mapping[str, Any]) -> dict[str, Any]:
    source_value = payload.get("source_path") or payload.get("path")
    if not source_value:
        raise RequestError("请提供 source_path 或 path")
    source = _resolve_path(source_value, field="source_path")
    max_size = payload.get("max_size", 1024)
    max_size = _int_value(max_size, field="max_size", minimum=16)
    bands = payload.get("bands")
    if bands is not None:
        if not isinstance(bands, list) or not bands:
            raise RequestError("bands 必须是波段号数组")
        bands = [_int_value(item, field="bands", minimum=1) for item in bands]
    percentiles = payload.get("percentiles", [2.0, 98.0])
    if not isinstance(percentiles, (list, tuple)) or len(percentiles) != 2:
        raise RequestError("percentiles 必须是两个数字")
    percentiles = (
        _float_value(percentiles[0], field="percentiles[0]"),
        _float_value(percentiles[1], field="percentiles[1]"),
    )
    if percentiles[0] > percentiles[1]:
        raise RequestError("percentiles 的低分位不能大于高分位")

    output_path = _optional_path(payload.get("output_path"), field="output_path")
    results_dir = _optional_path(payload.get("results_dir"), field="results_dir")
    if output_path is None:
        directory = results_dir or (Path.cwd() / "results")
        directory.mkdir(parents=True, exist_ok=True)
        while True:
            candidate = directory / f"preview_{time.time_ns()}_{secrets.token_hex(4)}.tif"
            if not candidate.exists():
                output_path = candidate
                break

    modules = _lazy_modules()
    try:
        preview = modules["build_preview"](
            source,
            max_size=max_size,
            bands=bands,
            percentiles=percentiles,
        )
        written = modules["write_preview_geotiff"](preview, output_path)
    except modules["PreviewError"] as exc:
        raise RequestError(str(exc), code="preview_failed") from exc

    result = {
        "ok": True,
        "source_path": preview.source_path,
        "preview_path": str(Path(written).resolve()),
        "source_width": preview.source_width,
        "source_height": preview.source_height,
        "width": preview.width,
        "height": preview.height,
        "bands": list(preview.bands),
        "mode": preview.mode,
        "percentiles": list(preview.percentiles),
        "stretch_limits": [list(item) for item in preview.stretch_limits],
        "overview_level": preview.overview_level,
    }
    # 布尔字段必须是真正的 JSON true；字符串 "true" 不触发扩展，保持旧行为。
    if payload.get("png") is True:
        png_path = _write_preview_png(preview, Path(written), source)
        result["preview_png_path"] = str(png_path.resolve())
    return result


class SidecarHandler(BaseHTTPRequestHandler):
    server_version = "rs-agent-sidecar/0.2"

    def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
        path = self.path.split("?", 1)[0].rstrip("/") or "/"
        if path == "/health":
            self._send_json(
                200,
                {
                    "ok": True,
                    "service": SERVICE_NAME,
                    "mode": SERVICE_MODE,
                    "pid": os.getpid(),
                    "time": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                },
            )
            return
        self._send_json(404, {"ok": False, "error": "not_found", "path": path})

    def do_POST(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
        path = self.path.split("?", 1)[0].rstrip("/") or "/"
        try:
            payload = self._read_json()
            if path == "/scene/open":
                result = _inspect_scene(payload)
            elif path == "/index/compute":
                result = _compute_index(payload)
            elif path == "/preview":
                result = _preview(payload)
            else:
                self._send_json(404, {"ok": False, "error": "not_found", "path": path})
                return
        except RequestError as exc:
            self._send_json(
                exc.status,
                {"ok": False, "error": exc.code, "message": str(exc)},
            )
            return
        except Exception as exc:  # noqa: BLE001 - HTTP 服务不能因单次请求退出
            traceback.print_exc(file=sys.stderr)
            self._send_json(
                500,
                {
                    "ok": False,
                    "error": "internal_error",
                    "message": f"本地计算服务处理请求失败：{exc}",
                },
            )
            return
        self._send_json(200, result)

    def _read_json(self) -> dict[str, Any]:
        raw_length = self.headers.get("Content-Length")
        if raw_length is None:
            raise RequestError("请求缺少 Content-Length")
        try:
            length = int(raw_length)
        except ValueError as exc:
            raise RequestError("Content-Length 无效") from exc
        if length <= 0:
            raise RequestError("请求体不能为空")
        if length > MAX_REQUEST_BYTES:
            raise RequestError(
                f"请求体过大（{length} 字节，上限 {MAX_REQUEST_BYTES}）",
                code="request_too_large",
                status=413,
            )
        body = self.rfile.read(length)
        try:
            payload = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise RequestError("请求体必须是 UTF-8 JSON") from exc
        if not isinstance(payload, dict):
            raise RequestError("请求体必须是 JSON 对象")
        return payload

    def _send_json(self, status: int, payload: Mapping[str, Any]) -> None:
        body = json.dumps(
            _json_ready(payload),
            ensure_ascii=False,
            allow_nan=False,
            separators=(",", ":"),
        ).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt: str, *args: object) -> None:
        # Electron 只关心启动握手，访问日志写到 stderr，避免弄脏 stdout。
        sys.stderr.write("[sidecar] " + (fmt % args) + "\n")
        sys.stderr.flush()


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="rs-agent desktop shell sidecar")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=0, help="0 表示由系统分配空闲端口")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    server = ThreadingHTTPServer((args.host, args.port), SidecarHandler)
    host, port = server.server_address[:2]

    print(
        json.dumps({"event": "listening", "host": host, "port": port}, ensure_ascii=False),
        flush=True,
    )
    try:
        server.serve_forever(poll_interval=0.25)
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
