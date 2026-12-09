"""NDVI / NDWI / EVI / SAVI 的统一入口。

本模块组合向量化指数内核（``rs_algorithms.indices.calc_*``）和栅格 I/O。
像元按窗口分块读取、计算、写回，分块内直接使用 numpy 数组，避免把整幅
影像压成一份 Python list。

需要用户确认的遥感约定（波段角色、产品类型、坐标系、冲突的
scale/offset）一律返回 :class:`NeedsInput`，不自行选边或写死默认值。
整数 DN 未提供系数时按 openrs 遥感菜单默认的 ``scale=1``、``offset=0``
直接代入指数公式；不再要求先做辐射定标或二次确认。

``prepare_band`` 的 [0, 1] 裁剪和 EVI 的 [-1, 1] 限制保持现状；本模块没有
修改它们。
"""

from __future__ import annotations

import math
import secrets
import time
from contextlib import ExitStack
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping

import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.warp import reproject
from rasterio.windows import Window
from rasterio.windows import bounds as window_bounds
from rasterio.windows import from_bounds as window_from_bounds
from rasterio.windows import transform as window_transform

from rs_agent.io.raster import RasterHeader, read_raster_header
from rs_algorithms.indices import calc_evi, calc_ndvi, calc_ndwi, calc_savi
from rs_algorithms.numeric import prepare_band_array
from rs_algorithms.radiometry import LANDSAT_C2_SR_GAIN, LANDSAT_C2_SR_OFFSET
from rs_algorithms.scene_metadata import parse_landsat_mtl, parse_sentinel_xml

DEFAULT_NODATA = -9999.0
DEFAULT_CHUNK_SIZE = 512
DEFAULT_MAX_PIXELS = 250_000_000

_ROLE_ORDER = ("red", "green", "blue", "nir")
_INDEX_ROLES = {
    "ndvi": ("red", "nir"),
    "ndwi": ("green", "nir"),
    "evi": ("blue", "red", "nir"),
    "savi": ("red", "nir"),
}
_INDEX_NAMES = {"ndvi": "NDVI", "ndwi": "NDWI", "evi": "EVI", "savi": "SAVI"}
_EPSILON = 1e-12


@dataclass(frozen=True)
class BandInput:
    """一个参与指数计算的波段。

    ``scale`` / ``offset`` 只在调用方明确给出时使用；整数 DN 若走这条路径，
    还必须把 ``calibration_confirmed`` 设为 True。未给出系数时，整数 DN 按
    openrs 遥感菜单默认的 ``scale=1``、``offset=0`` 直接计算。``product`` 和
    ``metadata_path`` 可用于覆盖本次调用的产品类型与 XML/MTL 路径。
    ``band`` 是文件内从 1 开始的物理波段号；``metadata_band`` 是产品元数据
    里的波段号（例如哨兵 B04 的 4、B08 的 8）。单独 JP2 文件的物理波段通常
    是 1，不能拿它去匹配哨兵 XML 的 band_id。
    """

    role: str
    path: str
    band: int = 1
    scale: float | None = None
    offset: float | None = None
    product: str | None = None
    metadata_path: str | None = None
    metadata_band: int | None = None


@dataclass(frozen=True)
class SceneMetadata:
    """一次指数计算可用的产品元数据提示。

    Sentinel 使用 ``sentinel_xml`` 读取 ``QUANTIFICATION_VALUE`` 和分波段
    ``BOA_ADD_OFFSET``；Landsat 使用 ``landsat_mtl`` 判断 Collection 与
    processing level。也可以直接给出已解析的量化值/偏移，便于测试或调用方
    复用已有解析结果。
    """

    product: str | None = None
    sentinel_xml: str | None = None
    landsat_mtl: str | None = None
    quantification_value: float | None = None
    boa_add_offset: Mapping[int | None, float] | None = None
    landsat_collection: int | None = None
    landsat_processing_level: str | None = None
    reflectance_gain: Mapping[int, float] | None = None
    reflectance_offset: Mapping[int, float] | None = None


@dataclass(frozen=True)
class NeedsInput:
    """需要调用方补充确认时返回的结构化结果。"""

    reason: str
    message: str
    missing: tuple[str, ...] = ()
    known: Mapping[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "needs_input": True,
            "reason": self.reason,
            "message": self.message,
            "missing": list(self.missing),
            "known": dict(self.known),
        }


class NeedsInputError(ValueError):
    """工具层遇到 ``NeedsInput`` 时抛出的可捕获异常。"""

    def __init__(self, needs: NeedsInput):
        super().__init__(needs.message)
        self.needs_input = needs


@dataclass(frozen=True)
class IndexResult:
    """一次成功写出的指数结果与可审计记录。"""

    index: str
    output_path: str
    width: int
    height: int
    pixel_count: int
    output_nodata: float
    cloud_mask: str
    reflectance: Mapping[str, Mapping[str, Any]]
    grid: Mapping[str, Any]
    chunk_size: int
    chunk_count: int
    notes: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "output_path": self.output_path,
            "width": self.width,
            "height": self.height,
            "pixel_count": self.pixel_count,
            "output_nodata": self.output_nodata,
            "cloud_mask": self.cloud_mask,
            "reflectance": {role: dict(values) for role, values in self.reflectance.items()},
            "grid": dict(self.grid),
            "chunk_size": self.chunk_size,
            "chunk_count": self.chunk_count,
            "notes": list(self.notes),
        }


@dataclass(frozen=True)
class _BandResolution:
    band: BandInput
    header: RasterHeader
    scale: float
    offset: float
    source: str
    integer: bool


class IndexService:
    """按文件路径计算四个指数，默认分块读写并返回可审计记录。"""

    def __init__(
        self,
        *,
        results_dir: str | Path | None = None,
        chunk_size: int = DEFAULT_CHUNK_SIZE,
        max_pixels: int | None = DEFAULT_MAX_PIXELS,
    ) -> None:
        self.results_dir = None if results_dir is None else Path(results_dir)
        self.chunk_size = int(chunk_size)
        self.max_pixels = max_pixels

    def compute(
        self,
        index: str,
        bands: Mapping[str, BandInput | str] | Iterable[BandInput],
        *,
        output_path: str | Path | None = None,
        output_nodata: float = DEFAULT_NODATA,
        roles_confirmed: bool = False,
        calibration_confirmed: bool = False,
        metadata: SceneMetadata | None = None,
        params: Mapping[str, float] | None = None,
        chunk_size: int | None = None,
        max_pixels: int | None = None,
        results_dir: str | Path | None = None,
    ) -> IndexResult | NeedsInput:
        """计算一个指数。

        Args:
            index: ``ndvi``、``ndwi``、``evi`` 或 ``savi``。
            bands: 角色到 :class:`BandInput`（或路径字符串）的映射。
            output_path: 输出路径；省略时写到 ``results_dir`` 下唯一的新文件。
            output_nodata: 输出 NoData，默认 -9999。
            roles_confirmed: 红/绿/蓝/近红外角色是否已经由调用方确认。
            calibration_confirmed: 整数 DN 使用显式 scale/offset 时是否已确认。
            metadata: 哨兵 XML、Landsat MTL 或已解析的定标提示。
            params: EVI/SAVI 参数；默认 EVI ``G=2.5, C1=6, C2=7.5, L=1``，
                SAVI ``L=0.5``。
            chunk_size: 覆盖实例的分块边长。
            max_pixels: 覆盖实例的像元上限；超过时返回 ``NeedsInput``。
            results_dir: 覆盖实例的默认结果目录。

        Returns:
            ``IndexResult``；需要确认时返回 ``NeedsInput``，且不写出结果。
        """
        key = str(index).strip().lower()
        if key not in _INDEX_ROLES:
            return _needs("unknown_index", f"不支持的指数：{index}", known={"index": index})
        if not math.isfinite(output_nodata):
            return _needs("invalid_output_nodata", "输出 NoData 必须是有限数")
        if not roles_confirmed:
            return _needs(
                "band_roles_unconfirmed",
                "红/绿/蓝/近红外波段角色尚未确认；请先确认角色再计算指数。",
                missing=_INDEX_ROLES[key],
                known={"index": key},
            )

        normalized = _normalize_bands(bands)
        if isinstance(normalized, NeedsInput):
            return normalized
        if key == "evi" and "blue" not in normalized:
            return _needs(
                "evi_missing_blue",
                "EVI 需要蓝光波段；缺少蓝光时停止询问，不会暗降为 NDVI。",
                missing=("blue",),
                known={"index": key, "provided_roles": sorted(normalized)},
            )
        missing_roles = [role for role in _INDEX_ROLES[key] if role not in normalized]
        if missing_roles:
            return _needs(
                "missing_band_role",
                f"{_INDEX_NAMES[key]} 缺少必需的波段角色：{', '.join(missing_roles)}。",
                missing=tuple(missing_roles),
                known={"index": key, "provided_roles": sorted(normalized)},
            )

        hints = metadata or SceneMetadata()
        sentinel_cache: dict[str, dict] = {}
        landsat_cache: dict[str, dict] = {}
        resolutions: dict[str, _BandResolution] = {}
        for role in _INDEX_ROLES[key]:
            resolved = _resolve_band(
                normalized[role],
                hints,
                calibration_confirmed=calibration_confirmed,
                sentinel_cache=sentinel_cache,
                landsat_cache=landsat_cache,
            )
            if isinstance(resolved, NeedsInput):
                return resolved
            resolutions[role] = resolved

        grid = _grid_decision(resolutions, _INDEX_ROLES[key])
        if isinstance(grid, NeedsInput):
            return grid
        reference = resolutions[grid["reference_role"]]

        effective_chunk = int(self.chunk_size if chunk_size is None else chunk_size)
        if effective_chunk < 1:
            return _needs("invalid_chunk_size", "分块边长必须大于 0")
        limit = self.max_pixels if max_pixels is None else max_pixels
        if limit is not None and reference.header.width * reference.header.height > int(limit):
            return _needs(
                "volume_limit_exceeded",
                "影像像元数超过本次允许的上限，请先裁剪或提高 max_pixels。",
                known={
                    "pixels": reference.header.width * reference.header.height,
                    "max_pixels": int(limit),
                },
            )

        destination = _destination_path(
            output_path,
            index=key,
            results_dir=Path(results_dir) if results_dir is not None else self.results_dir,
        )
        input_paths = [Path(item.path).resolve() for item in normalized.values()]
        if destination.resolve() in input_paths:
            return _needs(
                "output_overwrites_input",
                "输出路径不能与任一输入栅格相同；指数结果必须写成新图层。",
                known={"output_path": str(destination)},
            )
        if destination.exists() and destination.is_dir():
            return _needs("invalid_output_path", f"输出路径是目录：{destination}")

        parameters = _index_parameters(key, params)
        if isinstance(parameters, NeedsInput):
            return parameters
        notes = _notes(key, resolutions, grid, _INDEX_ROLES[key])
        return self._write(
            key,
            resolutions,
            reference,
            grid,
            destination,
            output_nodata=float(output_nodata),
            chunk_size=effective_chunk,
            parameters=parameters,
            notes=notes,
        )

    def _write(
        self,
        index: str,
        resolutions: Mapping[str, _BandResolution],
        reference: _BandResolution,
        grid: Mapping[str, Any],
        destination: Path,
        *,
        output_nodata: float,
        chunk_size: int,
        parameters: Mapping[str, float],
        notes: tuple[str, ...],
    ) -> IndexResult:
        destination.parent.mkdir(parents=True, exist_ok=True)
        reference_header = reference.header
        profile = {
            "driver": "GTiff",
            "height": reference_header.height,
            "width": reference_header.width,
            "count": 1,
            "dtype": "float32",
            "crs": reference_header.crs,
            "transform": reference_header.transform,
            "nodata": output_nodata,
        }
        roles = list(_INDEX_ROLES[index])
        # 源影像没有声明 NoData 时，全为 0 的像元通常是影像外扩的填充。
        # 只有参与计算的每个角色都为 0 才按 NoData 写出；部分波段为 0 的
        # 真实像元保持原公式结果。EVI/SAVI 因此与 NDVI 的全 0 处理一致。
        zero_fill_enabled = all(
            math.isnan(_band_nodata(resolutions[role])) for role in roles
        )
        chunk_count = 0
        with ExitStack() as stack:
            datasets = {
                role: stack.enter_context(rasterio.open(resolutions[role].band.path))
                for role in roles
            }
            with rasterio.open(destination, "w", **profile) as output:
                output.set_band_description(1, _INDEX_NAMES[index])
                for row in range(0, reference_header.height, chunk_size):
                    for column in range(0, reference_header.width, chunk_size):
                        window = Window(
                            column,
                            row,
                            min(chunk_size, reference_header.width - column),
                            min(chunk_size, reference_header.height - row),
                        )
                        prepared: dict[str, np.ndarray] = {}
                        zero_fill: np.ndarray | None = None
                        for role in roles:
                            resolution = resolutions[role]
                            array = _read_window(
                                datasets[role],
                                resolution,
                                reference_header,
                                window,
                                resample=bool(grid["resampled"]),
                            )
                            if zero_fill_enabled:
                                role_zero = np.asarray(array) == 0
                                zero_fill = (
                                    role_zero
                                    if zero_fill is None
                                    else zero_fill & role_zero
                                )
                            nodata = _band_nodata(resolution)
                            prepared[role] = prepare_band_array(
                                array,
                                input_nodata=nodata,
                                output_nodata=float("nan"),
                                scale=resolution.scale,
                                offset=resolution.offset,
                            )
                        values = _compute(index, prepared, parameters)
                        block = np.asarray(values, dtype=np.float32).reshape(
                            window.height, window.width
                        )
                        block[~np.isfinite(block)] = np.float32(output_nodata)
                        if zero_fill is not None:
                            block[zero_fill] = np.float32(output_nodata)
                        output.write(block, 1, window=window)
                        chunk_count += 1
                output.update_tags(
                    INDEX=_INDEX_NAMES[index],
                    CLOUD_MASK="not_applied",
                    GRID_RESAMPLING=str(grid["method"]),
                    REFERENCE_ROLE=str(grid["reference_role"]),
                    REFERENCE_PATH=str(reference.band.path),
                    REFLECTANCE_SOURCE=",".join(
                        f"{role}:{resolutions[role].source}" for role in roles
                    ),
                    NOTES="未做云掩膜；prepare_band 的 [0,1] 裁剪与 EVI 的 [-1,1] 限制保持现状。",
                )

        reflectance = {
            role: {
                "path": resolutions[role].band.path,
                "band": resolutions[role].band.band,
                "scale": resolutions[role].scale,
                "offset": resolutions[role].offset,
                "source": resolutions[role].source,
            }
            for role in roles
        }
        return IndexResult(
            index=_INDEX_NAMES[index],
            output_path=str(destination),
            width=reference_header.width,
            height=reference_header.height,
            pixel_count=reference_header.width * reference_header.height,
            output_nodata=output_nodata,
            cloud_mask="not_applied",
            reflectance=reflectance,
            grid=dict(grid),
            chunk_size=chunk_size,
            chunk_count=chunk_count,
            notes=notes,
        )


def _needs(reason: str, message: str, *, missing: Iterable[str] = (), known: Mapping[str, Any] | None = None) -> NeedsInput:
    return NeedsInput(reason=reason, message=message, missing=tuple(missing), known=known or {})


def _normalize_bands(
    bands: Mapping[str, BandInput | str] | Iterable[BandInput],
) -> dict[str, BandInput] | NeedsInput:
    normalized: dict[str, BandInput] = {}
    if isinstance(bands, Mapping):
        items = list(bands.items())
    else:
        items = [(item.role, item) for item in bands]
    for key, value in items:
        role = str(key).strip().lower()
        if role not in _ROLE_ORDER:
            return _needs("unknown_band_role", f"未知波段角色：{key}", known={"role": str(key)})
        if isinstance(value, str):
            item = BandInput(role=role, path=value)
        elif isinstance(value, BandInput):
            item = value if value.role.lower() == role else BandInput(
                role=role,
                path=value.path,
                band=value.band,
                scale=value.scale,
                offset=value.offset,
                product=value.product,
                metadata_path=value.metadata_path,
                metadata_band=value.metadata_band,
            )
        elif isinstance(value, Mapping):
            try:
                item = BandInput(role=role, **value)
            except TypeError as exc:
                return _needs(
                    "invalid_band_input",
                    f"波段 {role} 的参数不完整：{exc}",
                    known={"role": role},
                )
        else:
            return _needs("invalid_band_input", f"波段 {role} 的输入类型无效", known={"role": role})
        if role in normalized:
            return _needs("duplicate_band_role", f"波段角色重复：{role}", known={"role": role})
        if int(item.band) < 1:
            return _needs("invalid_band_number", f"波段号从 1 开始，收到 {item.band}", known={"role": role})
        normalized[role] = item
    return normalized


def _resolve_band(
    band: BandInput,
    hints: SceneMetadata,
    *,
    calibration_confirmed: bool,
    sentinel_cache: dict[str, dict],
    landsat_cache: dict[str, dict],
) -> _BandResolution | NeedsInput:
    try:
        header = read_raster_header(band.path)
    except (OSError, ValueError) as exc:
        return _needs(
            "raster_unreadable",
            f"无法读取栅格 {band.path}：{exc}",
            known={"role": band.role, "path": band.path},
        )
    if band.band > header.count:
        return _needs(
            "band_missing",
            f"{band.path} 只有 {header.count} 个波段，无法读取第 {band.band} 波段。",
            known={"role": band.role, "path": band.path, "band": band.band},
        )
    dtype = np.dtype(header.dtypes[band.band - 1])
    integer = dtype.kind in {"i", "u"}
    band_nodata = header.band_nodata[band.band - 1]
    geotiff_scale = float(header.band_scales[band.band - 1])
    geotiff_offset = float(header.band_offsets[band.band - 1])
    geotiff_present = not (
        math.isclose(geotiff_scale, 1.0, rel_tol=0, abs_tol=_EPSILON)
        and math.isclose(geotiff_offset, 0.0, rel_tol=0, abs_tol=_EPSILON)
    )

    explicit_present = band.scale is not None or band.offset is not None
    if explicit_present and (band.scale is None or band.offset is None):
        return _needs(
            "calibration_coefficients_incomplete",
            "显式定标必须同时给出 scale 和 offset。",
            missing=("scale", "offset"),
            known={"role": band.role, "path": band.path},
        )
    if explicit_present and integer and not calibration_confirmed:
        return _needs(
            "calibration_not_confirmed",
            "整数 DN 使用显式 scale/offset 前必须确认辐射定标。",
            missing=("calibration_confirmed",),
            known={
                "role": band.role,
                "path": band.path,
                "dtype": str(dtype),
                "scale": band.scale,
                "offset": band.offset,
            },
        )

    product = _product_key(band.product or hints.product)
    product_resolution = _product_coefficients(
        band,
        hints,
        product=product,
        sentinel_cache=sentinel_cache,
        landsat_cache=landsat_cache,
    )
    if isinstance(product_resolution, NeedsInput):
        return product_resolution

    sources: list[tuple[str, float, float]] = []
    if explicit_present:
        sources.append(("explicit", float(band.scale), float(band.offset)))
    if geotiff_present:
        sources.append(("geotiff", geotiff_scale, geotiff_offset))
    if product_resolution is not None:
        source, scale, offset = product_resolution
        sources.append((source, scale, offset))

    if not sources:
        if integer:
            # 与 openrs 遥感菜单默认一致：未写定标系数的整数 DN 直接按
            # scale=1、offset=0 代入指数公式，不强制先定标或二次确认。
            return _BandResolution(
                band=band,
                header=header,
                scale=1.0,
                offset=0.0,
                source="integer_dn_scale_one",
                integer=True,
            )
        return _BandResolution(
            band=band,
            header=header,
            scale=1.0,
            offset=0.0,
            source="float_reflectance",
            integer=False,
        )

    source, scale, offset = sources[0]
    for other_source, other_scale, other_offset in sources[1:]:
        if not _close(scale, other_scale) or not _close(offset, other_offset):
            return _needs(
                "coefficient_conflict",
                "不同来源的 scale/offset 冲突；请确认以哪一份元数据为准。",
                known={
                    "role": band.role,
                    "path": band.path,
                    "sources": [
                        {"source": name, "scale": item_scale, "offset": item_offset}
                        for name, item_scale, item_offset in sources
                    ],
                },
            )
    return _BandResolution(
        band=band,
        header=header,
        scale=float(scale),
        offset=float(offset),
        source=source,
        integer=integer,
    )


def _product_key(value: str | None) -> str:
    if not value:
        return ""
    return str(value).strip().lower().replace("-", "_").replace(" ", "_")


def _product_coefficients(
    band: BandInput,
    hints: SceneMetadata,
    *,
    product: str,
    sentinel_cache: dict[str, dict],
    landsat_cache: dict[str, dict],
) -> tuple[str, float, float] | NeedsInput | None:
    sentinel = "sentinel" in product or "s2" == product
    landsat = "landsat" in product or product.startswith("lc") or product.startswith("lo")
    xml_path = band.metadata_path or hints.sentinel_xml
    mtl_path = band.metadata_path or hints.landsat_mtl
    if not sentinel and not landsat:
        if xml_path:
            sentinel = True
        elif mtl_path:
            landsat = True
    if sentinel:
        return _sentinel_coefficients(band, hints, product=product, xml_path=xml_path, cache=sentinel_cache)
    if landsat:
        return _landsat_coefficients(band, hints, product=product, mtl_path=mtl_path, cache=landsat_cache)
    return None


def _sentinel_coefficients(
    band: BandInput,
    hints: SceneMetadata,
    *,
    product: str,
    xml_path: str | None,
    cache: dict[str, dict],
) -> tuple[str, float, float] | NeedsInput:
    if "l1" in product or "toa" in product:
        return _needs(
            "sentinel_l1c_not_reflectance",
            "哨兵 L1C/TOA 产品没有 BOA 地表反射率偏移；请先做大气校正。",
            known={"role": band.role, "product": product},
        )
    quantification = hints.quantification_value
    offsets: dict[Any, float] = _offset_mapping(hints.boa_add_offset)
    if xml_path:
        path = Path(xml_path)
        if not path.is_file():
            return _needs(
                "sentinel_metadata_missing",
                f"哨兵 XML 不存在：{xml_path}",
                missing=("sentinel_xml",),
                known={"role": band.role, "path": xml_path},
            )
        parsed = cache.get(str(path))
        if parsed is None:
            try:
                parsed = parse_sentinel_xml(path.read_text(encoding="utf-8", errors="replace"))
            except OSError as exc:
                return _needs(
                    "sentinel_metadata_unreadable",
                    f"无法读取哨兵 XML：{xml_path}（{exc}）",
                    known={"role": band.role, "path": xml_path},
                )
            cache[str(path)] = parsed
        if quantification is None:
            quantification = parsed.get("quantification_value")
        if not offsets:
            offsets = _offset_mapping(parsed.get("boa_add_offset"))
    if quantification is None:
        return _needs(
            "sentinel_quantification_missing",
            "哨兵元数据缺少 QUANTIFICATION_VALUE；不能把 DN 当反射率。",
            missing=("QUANTIFICATION_VALUE",),
            known={"role": band.role},
        )
    try:
        quantification = float(quantification)
    except (TypeError, ValueError):
        return _needs(
            "sentinel_quantification_invalid",
            "哨兵 QUANTIFICATION_VALUE 不是有效数字。",
            known={"role": band.role, "quantification_value": hints.quantification_value},
        )
    if not math.isfinite(quantification) or quantification <= 0:
        return _needs(
            "sentinel_quantification_invalid",
            "哨兵 QUANTIFICATION_VALUE 必须是有限正数。",
            known={"role": band.role, "quantification_value": quantification},
        )
    metadata_band = _metadata_band(band)
    offset = offsets.get(metadata_band)
    if offset is None:
        offset = offsets.get(band.role)
    if offset is None:
        offset = offsets.get(0)
    if offset is None:
        offset = offsets.get(None)
    if offset is None:
        return _needs(
            "sentinel_boa_add_offset_missing",
            "哨兵元数据缺少该波段的 BOA_ADD_OFFSET；旧产品能否记为 0 需要确认，不能自行写死。",
            missing=(f"BOA_ADD_OFFSET[{metadata_band}]",),
            known={
                "role": band.role,
                "band": band.band,
                "metadata_band": metadata_band,
                "quantification_value": quantification,
                "available_offsets": {str(key): value for key, value in offsets.items()},
            },
        )
    return "sentinel2_l2a", 1.0 / quantification, float(offset) / quantification


def _landsat_coefficients(
    band: BandInput,
    hints: SceneMetadata,
    *,
    product: str,
    mtl_path: str | None,
    cache: dict[str, dict],
) -> tuple[str, float, float] | NeedsInput:
    if any(marker in product for marker in ("c1", "l1", "radiance", "toa", "brightness")):
        return _needs(
            "landsat_not_c2_sr",
            "Landsat Collection 1、L1 或辐射亮度产品不能直接套用 Collection 2 SR 系数。",
            known={"role": band.role, "product": product},
        )
    explicit_c2_sr = bool(product) and "landsat" in product and (
        "c2" in product or "collection_2" in product or "collection2" in product
    ) and ("sr" in product or "l2" in product)

    collection = hints.landsat_collection
    level = hints.landsat_processing_level
    product_id = ""
    reflectance_gain = dict(hints.reflectance_gain or {})
    reflectance_offset = dict(hints.reflectance_offset or {})
    radiance_present = False
    if mtl_path:
        path = Path(mtl_path)
        if not path.is_file():
            return _needs(
                "landsat_metadata_missing",
                f"Landsat MTL 不存在：{mtl_path}",
                missing=("landsat_mtl",),
                known={"role": band.role, "path": mtl_path},
            )
        parsed = cache.get(str(path))
        if parsed is None:
            try:
                parsed = parse_landsat_mtl(path.read_text(encoding="utf-8", errors="replace"))
            except OSError as exc:
                return _needs(
                    "landsat_metadata_unreadable",
                    f"无法读取 Landsat MTL：{mtl_path}（{exc}）",
                    known={"role": band.role, "path": mtl_path},
                )
            cache[str(path)] = parsed
        if collection is None:
            collection = parsed.get("collection_number")
        if level is None:
            level = parsed.get("processing_level")
        product_id = str(parsed.get("product_id") or "")
        radiance_present = bool(parsed.get("rad_gain") or parsed.get("rad_bias"))
        if not reflectance_gain:
            reflectance_gain = dict(parsed.get("reflectance_gain") or {})
        if not reflectance_offset:
            reflectance_offset = dict(parsed.get("reflectance_bias") or {})

    if collection is not None and int(collection) != 2:
        return _needs(
            "landsat_not_c2_sr",
            "Landsat 产品不是 Collection 2；不能套用 Collection 2 SR 系数。",
            known={"role": band.role, "collection_number": collection},
        )
    if level and "L2" not in str(level).upper():
        return _needs(
            "landsat_not_c2_sr",
            "Landsat processing level 不是 L2 地表反射率；不能套用 C2 SR 系数。",
            known={"role": band.role, "processing_level": level},
        )
    if product_id and "_L1" in product_id.upper():
        return _needs(
            "landsat_not_c2_sr",
            "Landsat product id 指向 L1 产品；不能套用 C2 SR 系数。",
            known={"role": band.role, "product_id": product_id},
        )

    collection_confirmed = collection is not None and int(collection) == 2
    level_confirmed = level is not None and "L2" in str(level).upper()
    if (
        radiance_present
        and not reflectance_gain
        and not explicit_c2_sr
        and not (collection_confirmed and level_confirmed)
    ):
        return _needs(
            "landsat_radiance_not_reflectance",
            "Landsat MTL 只提供辐射亮度系数（RADIANCE_MULT/ADD），不能直接拿来算指数。",
            missing=("reflectance_scale", "reflectance_offset"),
            known={"role": band.role, "product": product, "path": mtl_path},
        )

    metadata_band = _metadata_band(band)
    gain = reflectance_gain.get(metadata_band)
    offset = reflectance_offset.get(metadata_band)
    if gain is not None or offset is not None:
        if gain is None or offset is None:
            return _needs(
                "landsat_reflectance_incomplete",
                "Landsat MTL 只给出了部分反射率系数；需要确认完整 scale/offset。",
                known={"role": band.role, "band": band.band, "metadata_band": metadata_band},
            )
        if not _close(float(gain), LANDSAT_C2_SR_GAIN) or not _close(
            float(offset), LANDSAT_C2_SR_OFFSET
        ):
            return _needs(
                "landsat_reflectance_conflict",
                "Landsat MTL 的反射率系数与已确认的 C2 SR 常数不一致；请确认以哪一份为准。",
                known={
                    "role": band.role,
                    "band": band.band,
                    "metadata_band": metadata_band,
                    "mtl_gain": float(gain),
                    "mtl_offset": float(offset),
                    "c2_sr_gain": LANDSAT_C2_SR_GAIN,
                    "c2_sr_offset": LANDSAT_C2_SR_OFFSET,
                },
            )

    coefficients_confirmed = (
        metadata_band in reflectance_gain and metadata_band in reflectance_offset
    )
    if not (explicit_c2_sr or (collection_confirmed and level_confirmed) or coefficients_confirmed):
        return _needs(
            "landsat_product_unconfirmed",
            "无法确认这是 Landsat Collection 2 地表反射率产品；不按 C2 SR 系数默默计算。",
            missing=("product", "COLLECTION_NUMBER", "PROCESSING_LEVEL"),
            known={
                "role": band.role,
                "product": product,
                "collection_number": collection,
                "processing_level": level,
            },
        )
    return "landsat_c2_sr", LANDSAT_C2_SR_GAIN, LANDSAT_C2_SR_OFFSET


def _metadata_band(band: BandInput) -> int:
    return int(band.band if band.metadata_band is None else band.metadata_band)


def _offset_mapping(values: Mapping[Any, float] | None) -> dict[Any, float]:
    result: dict[Any, float] = {}
    if not values:
        return result
    for key, value in values.items():
        if key is None:
            result[None] = float(value)
            continue
        try:
            result[int(key)] = float(value)
        except (TypeError, ValueError):
            result[str(key).strip().lower()] = float(value)
    return result


def _close(left: float, right: float) -> bool:
    return math.isclose(float(left), float(right), rel_tol=1e-9, abs_tol=1e-12)


def _grid_decision(
    resolutions: Mapping[str, _BandResolution], roles: Iterable[str]
) -> dict[str, Any] | NeedsInput:
    order = {role: index for index, role in enumerate(roles)}
    items = list(resolutions.items())
    first_crs = items[0][1].header.crs
    for role, resolution in items[1:]:
        crs = resolution.header.crs
        if crs is None and first_crs is None:
            continue
        if crs is None or first_crs is None or crs != first_crs:
            return _needs(
                "crs_mismatch",
                "参与指数计算的波段坐标系不一致；本服务不会偷偷重投影。",
                missing=("same_crs",),
                known={
                    "roles": [role for role, _ in items],
                    "crs": {
                        role: (None if resolution.header.crs is None else resolution.header.crs.to_string())
                        for role, resolution in items
                    },
                },
            )
    reference_role, reference = min(
        items,
        key=lambda item: (_pixel_area(item[1].header), order.get(item[0], len(order))),
    )
    same_grid = all(
        _same_grid(resolution.header, reference.header) for _, resolution in items
    )
    return {
        "reference_role": reference_role,
        "reference_path": reference.band.path,
        "reference_resolution": (
            abs(float(reference.header.transform.a)),
            abs(float(reference.header.transform.e)),
        ),
        "resampled": not same_grid,
        "method": "none" if same_grid else "bilinear",
    }


def _pixel_area(header: RasterHeader) -> float:
    transform = header.transform
    area = abs(float(transform.a) * float(transform.e) - float(transform.b) * float(transform.d))
    return area if area > 0 else float("inf")


def _same_grid(left: RasterHeader, right: RasterHeader) -> bool:
    return (
        left.width == right.width
        and left.height == right.height
        and left.transform == right.transform
    )


def _band_nodata(resolution: _BandResolution) -> float:
    value = resolution.header.band_nodata[resolution.band.band - 1]
    if value is None:
        value = resolution.header.nodata
    return float("nan") if value is None else float(value)


def _destination_path(
    output_path: str | Path | None, *, index: str, results_dir: Path | None
) -> Path:
    if output_path is not None:
        return Path(output_path).expanduser()
    directory = results_dir or (Path.cwd() / "results")
    directory.mkdir(parents=True, exist_ok=True)
    while True:
        candidate = directory / f"{index}_{time.time_ns()}_{secrets.token_hex(4)}.tif"
        if not candidate.exists():
            return candidate


def _index_parameters(index: str, params: Mapping[str, float] | None) -> dict[str, float] | NeedsInput:
    values = dict(params or {})
    if index == "evi":
        result = {
            "g": float(values.get("g", 2.5)),
            "c1": float(values.get("c1", 6.0)),
            "c2": float(values.get("c2", 7.5)),
            "soil_l": float(values.get("soil_l", 1.0)),
        }
    elif index == "savi":
        result = {"soil_l": float(values.get("soil_l", 0.5))}
    else:
        result = {}
    if not all(math.isfinite(value) for value in result.values()):
        return _needs("invalid_index_parameter", "指数参数必须是有限数", known=result)
    return result


def _notes(
    index: str,
    resolutions: Mapping[str, _BandResolution],
    grid: Mapping[str, Any],
    roles: Iterable[str],
) -> tuple[str, ...]:
    notes = ["未做云掩膜：首版没有 SCL/QA 输入。"]
    if grid["resampled"]:
        notes.append(
            "输入网格不一致，已按更高分辨率参考波段重采样："
            f"{grid['reference_role']}（{grid['reference_path']}），方法 bilinear。"
        )
    else:
        notes.append("输入波段网格一致，未重采样。")
    notes.append(
        "保持现状：prepare_band 将定标后的反射率裁剪到 [0,1]；EVI 结果限制在 [-1,1]。"
    )
    notes.append(
        "反射率来源：" + "；".join(
            f"{role}={resolutions[role].source}（scale={resolutions[role].scale:g}, "
            f"offset={resolutions[role].offset:g}）"
            for role in roles
        )
    )
    return tuple(notes)


def _read_window(
    dataset,
    resolution: _BandResolution,
    reference: RasterHeader,
    window: Window,
    *,
    resample: bool,
) -> np.ndarray:
    header = resolution.header
    band = resolution.band.band
    nodata = _band_nodata(resolution)
    if not resample or _same_grid(header, reference):
        fill = 0 if header.band_nodata[band - 1] is None else header.band_nodata[band - 1]
        return dataset.read(band, window=window, boundless=True, fill_value=fill)

    left, bottom, right, top = window_bounds(window, reference.transform)
    source_window = window_from_bounds(
        left, bottom, right, top, transform=header.transform
    )
    column = math.floor(source_window.col_off)
    row = math.floor(source_window.row_off)
    end_column = math.ceil(source_window.col_off + source_window.width)
    end_row = math.ceil(source_window.row_off + source_window.height)
    source_window = Window(
        column,
        row,
        max(1, end_column - column),
        max(1, end_row - row),
    )
    source_nodata = header.band_nodata[band - 1]
    source_fill = 0 if source_nodata is None else source_nodata
    source = dataset.read(
        band, window=source_window, boundless=True, fill_value=source_fill
    )
    destination = np.full(
        (int(window.height), int(window.width)), np.nan, dtype=np.float64
    )
    reproject(
        source=source,
        destination=destination,
        src_transform=window_transform(source_window, header.transform),
        src_crs=header.crs,
        src_nodata=None if source_nodata is None else float(source_nodata),
        dst_transform=window_transform(window, reference.transform),
        dst_crs=reference.crs,
        dst_nodata=float("nan"),
        resampling=Resampling.bilinear,
    )
    return destination


def _compute(index: str, prepared: Mapping[str, np.ndarray], params: Mapping[str, float]) -> np.ndarray:
    if index == "ndvi":
        return calc_ndvi(prepared["nir"], prepared["red"], float("nan"))
    if index == "ndwi":
        return calc_ndwi(prepared["green"], prepared["nir"], float("nan"))
    if index == "evi":
        return calc_evi(
            prepared["nir"],
            prepared["red"],
            prepared["blue"],
            float("nan"),
            g=params.get("g", 2.5),
            c1=params.get("c1", 6.0),
            c2=params.get("c2", 7.5),
            soil_l=params.get("soil_l", 1.0),
        )
    if index == "savi":
        return calc_savi(
            prepared["nir"],
            prepared["red"],
            float("nan"),
            soil_l=params.get("soil_l", 0.5),
        )
    raise KeyError(index)
