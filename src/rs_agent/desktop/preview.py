"""快视图读取、波段合成与拉伸。

本模块不依赖 Qt，可在无图形界面的测试中直接调用。预览只为屏幕显示服务：

* 始终通过 ``out_shape`` 让 rasterio 按目标尺寸降采样，优先利用已有的金字塔；
* 绝不把整幅影像读进内存；
* 按所选波段做灰度或 RGB 合成，默认使用线性 2–98% 分位拉伸；
* 单波段传入 ramp 时按色带查表上色，直接产出伪彩色 RGB 像素；
* 结果指数的 rdylgn 使用固定物理值域（NDVI/SAVI [-0.2, 0.8]、EVI [-0.2, 0.9]）；
  实际结果快视图默认仍按 2%–98% 分位拉伸；
* 伪彩 NoData 涂纯黑 (0, 0, 0)，与 openrs 结果查看器一致；
* 计算分位区间时排除 NoData 和 NaN，避免填充值把画面拉偏。

读取失败统一抛出 ``PreviewError``（``ValueError`` 的子类），供窗口层捕获。
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Sequence

import numpy as np
import rasterio
from rasterio.errors import RasterioError
from rasterio.transform import Affine

# 画布可放大到 4000%，1024 像素的预览会明显发糊；2048 仍远小于常见
# Sentinel-2 整景，且 build_preview 只按目标尺寸读取，不整幅读入内存。
DEFAULT_MAX_SIZE = 2048
DEFAULT_PERCENTILES = (2.0, 98.0)
# 与 rs_algorithms.display.ramp_color 支持的伪彩 ramp 保持一致。
_PSEUDOCOLOR_RAMPS = ("vegetation", "water", "heat", "rdylgn")
# 结果预览不使用每景分位拉伸，而用固定物理值域；默认与 RdYlGn 的 [-0.2, 0.8] 对齐。
RDYLGN_DEFAULT_RANGE = (-0.2, 0.8)
INDEX_FIXED_RANGES = {
    "ndvi": (-0.2, 0.8),
    "savi": (-0.2, 0.8),
    "evi": (-0.2, 0.9),
}
# 伪彩 NoData 与 openrs 结果查看器一致，涂纯黑。
PSEUDOCOLOR_NODATA = (0, 0, 0)
# 高分耕地分类结果的固定三色：0 背景色、1 水稻、2 玉米。
# 这里只用于画布预览上色，不写出新的算法结果，也不改分类像元值。
CLASSIFICATION_PALETTE = {
    0: (0, 0, 0),
    1: (143, 209, 50),
    2: (182, 140, 16),
}


class PreviewError(ValueError):
    """快视图无法读取或生成时抛出的可捕获错误。"""


def _normalize_ramp(ramp: str | None) -> str | None:
    """把界面传入的 ramp 归一化；空值和 grayscale 表示继续用灰度。"""
    if ramp is None:
        return None
    name = str(ramp).strip().lower()
    if not name or name == "grayscale":
        return None
    if name not in _PSEUDOCOLOR_RAMPS:
        raise PreviewError(
            f"未知伪彩色 ramp：{ramp}（可选 {'、'.join(_PSEUDOCOLOR_RAMPS)}）"
        )
    return name


def _ramp_lut(ramp: str) -> np.ndarray:
    """把 ramp_color 的 256 级颜色固化成查找表，避免逐像元调用 Python。"""
    # 延迟导入：preview 只做文件读取，只有真正上色时才需要算法层的色带定义。
    from rs_algorithms.display import ramp_color  # noqa: PLC0415

    return np.array(
        [ramp_color(ramp, index / 255.0) for index in range(256)], dtype=np.uint8
    )


def describe_bands(bands: Sequence[int]) -> str:
    """把波段号列表写成界面字幕，例如 ``B8-B4-B3``。"""
    return "-".join(f"B{int(band)}" for band in bands)


_NEAR_INFRARED_TOKENS = (
    "near infrared",
    "near-infrared",
    "near_infrared",
    "nearinfrared",
    "近红外",
)


def _is_near_infrared(value: str) -> bool:
    """判断文本是否为近红外/NIR；英文 infrared 本身含 red，不能误判成红光。"""
    if any(token in value for token in _NEAR_INFRARED_TOKENS):
        return True
    # 不用 \bnir\b：B8_NIR 这类标签里下划线是单词字符，边界对不上。
    return re.search(r"(?<![a-z0-9])nir(?![a-z0-9])", value) is not None


def _band_role(text: str) -> str | None:
    """从波段名/标签里识别蓝绿红；近红外与红边都不能被当作红光。"""
    value = str(text or "").strip().lower()
    if not value:
        return None
    # 必须在 red 判定之前排除：'infrared' 含 'red'，中文「近红外」含「红」。
    if _is_near_infrared(value):
        return None
    if "blue" in value or "蓝" in value:
        return "blue"
    if "green" in value or "绿" in value:
        return "green"
    if "red" in value or "红" in value:
        if any(token in value for token in ("red edge", "rededge", "红边", "re1", "re2", "re3")):
            return None
        return "red"
    return None


def _roles_from_bands(
    band_descriptions: Sequence[str | None],
    band_tags: Sequence[Mapping[str, object]] = (),
) -> dict[str, int]:
    """按波段描述与逐波段标签收集蓝绿红实际波段号。"""
    roles: dict[str, int] = {}
    for index, description in enumerate(band_descriptions, start=1):
        role = _band_role(description or "")
        if role and role not in roles:
            roles[role] = index
    for index, tags in enumerate(band_tags, start=1):
        # RasterMetadata 把逐波段标签存成 (key, value) 元组序列；rasterio 直接给 dict。
        values = tags if hasattr(tags, "get") else dict(tags)
        candidates = [
            values.get("ROLE"),
            values.get("role"),
            values.get("BAND_ROLE"),
        ]
        for candidate in candidates:
            role = _band_role(candidate or "")
            if role and role not in roles:
                roles[role] = index
    return roles


def infer_true_color_bands(
    band_count: int,
    *,
    band_descriptions: Sequence[str | None] = (),
    band_tags: Sequence[Mapping[str, object]] = (),
    tags: Mapping[str, object] | None = None,
    file_name: str = "",
    sensor: str | None = None,
) -> tuple[tuple[int, ...] | None, str | None]:
    """推断传感器红绿蓝波段，返回 ``((R, G, B), 传感器名)``。

    优先使用逐波段描述/ROLE 标签；识别不到时再按传感器或文件名启发式。
    仍然识别不到就返回 ``(None, None)``，由调用方明确标注「多波段 RGB 回退」，
    而不是把任意前三波段静默叫作真彩色。
    """
    if band_count < 3:
        return None, None

    roles = _roles_from_bands(band_descriptions, band_tags)
    if all(role in roles for role in ("red", "green", "blue")):
        return (roles["red"], roles["green"], roles["blue"]), "波段描述"

    tag_text = " ".join(str(value) for value in (tags or {}).values())
    combined = " ".join(
        [sensor or "", file_name, tag_text]
        + [str(item) for item in band_descriptions if item]
    ).lower()

    # 产品前缀里的下划线是单词字符，\b…\b 在 S2B_MSIL1C / LC08_… 上对不上，
    # 因此这里直接匹配带下划线的子串；绝不能再用裸 l2a 当 Sentinel 证据，
    # 否则 GF2_PMS_L2A、LT05_L2A 都会被误标成 Sentinel-2。
    if re.search(
        r"sentinel[\s_-]*2|sentinel2|msil2a|msil1c|s2[ab]_|\bs2[ab]\b",
        combined,
    ):
        if band_count >= 4:
            return (4, 3, 2), "Sentinel-2"
        return None, None
    if re.search(
        r"landsat[\s_-]*[89]|\boli\b|lc0[89]_|lo0[89]_|\blc0[89]\b|\blo0[89]\b",
        combined,
    ):
        if band_count >= 4:
            return (4, 3, 2), "Landsat 8/9 OLI"
        return None, None
    if re.search(
        r"landsat[\s_-]*[57]|\btm\b|\betm\+?\b|le07_|lt0[45]_|\ble07\b|\blt0[45]\b",
        combined,
    ):
        return (3, 2, 1), "Landsat 5/7 TM/ETM+"
    if re.search(r"gaofen|\bgf[\s_-]?\d|pms|wfv", combined):
        return (3, 2, 1), "高分 PMS/WFV"
    return None, None


def composition_name(bands: Sequence[int], *, inferred_color: bool = False) -> str:
    """按波段组合给出合成方式名称。"""
    if len(bands) == 1:
        return "灰度"
    if len(bands) == 3:
        if inferred_color:
            return "真彩色"
        if tuple(int(band) for band in bands) in ((4, 3, 2), (7, 6, 5)):
            return "假彩色"
        return "多波段 RGB 回退"
    return "假彩色"


def composition_label(bands: Sequence[int], *, inferred_color: bool = False) -> str:
    """界面上的合成字幕，例如「真彩色 · B4-B3-B2」。"""
    return f"{composition_name(bands, inferred_color=inferred_color)} · {describe_bands(bands)}"


def composition_options(
    band_count: int,
    *,
    band_descriptions: Sequence[str | None] = (),
    band_tags: Sequence[Mapping[str, object]] = (),
    tags: Mapping[str, object] | None = None,
    file_name: str = "",
    sensor: str | None = None,
) -> list[tuple[str, tuple[int, ...]]]:
    """根据真实波段数与元数据返回可用的合成方式。

    不虚构文件里不存在的波段：单波段文件只能灰度显示。识别到传感器时使用
    对应的红绿蓝波段；识别不到时明确写「多波段 RGB 回退」，不冒充真彩色。
    """
    true_bands, _ = infer_true_color_bands(
        band_count,
        band_descriptions=band_descriptions,
        band_tags=band_tags,
        tags=tags,
        file_name=file_name,
        sensor=sensor,
    )
    options: list[tuple[str, tuple[int, ...]]] = []
    if band_count >= 1:
        options.append(("灰度 B1", (1,)))
    if band_count >= 2:
        options.append(("灰度 B2", (2,)))
    if band_count >= 3:
        if true_bands is not None:
            label = composition_label(true_bands, inferred_color=True)
            options.append((label, true_bands))
        else:
            options.append((composition_label((1, 2, 3)), (1, 2, 3)))
    # 标准假彩组合按波段元组去重：真彩已占用 4-3-2 时不能再追加一次，
    # 否则 Qt 会按 true_bands 把它重标成两条相同的「真彩色」。
    existing = {tuple(bands) for _, bands in options}
    if band_count >= 4:
        false_color = (4, 3, 2)
        if false_color != true_bands and false_color not in existing:
            options.append((composition_label(false_color), false_color))
            existing.add(false_color)
    if band_count >= 7:
        false_color = (7, 6, 5)
        if false_color != true_bands and false_color not in existing:
            options.append((composition_label(false_color), false_color))
            existing.add(false_color)
    return options


def _safe_percentiles(values: np.ndarray, percentiles: tuple[float, float]) -> tuple[float, float]:
    """在有效像元上计算分位区间，常数或空数组也要给出可用范围。"""
    if values.size == 0:
        return 0.0, 0.0
    low, high = (float(item) for item in np.percentile(values, percentiles))
    if not math.isfinite(low) or not math.isfinite(high) or high <= low:
        minimum = float(np.min(values))
        maximum = float(np.max(values))
        if maximum > minimum:
            return minimum, maximum
        return minimum, minimum
    return low, high


def _normalize_plane(
    plane: np.ndarray,
    valid: np.ndarray,
    percentiles: tuple[float, float],
) -> tuple[np.ndarray, tuple[float, float]]:
    """把单波段归一化到 0–255，并返回实际使用的拉伸区间。"""
    low, high = _safe_percentiles(plane[valid], percentiles)
    output = np.zeros(plane.shape, dtype=np.uint8)
    if not valid.any():
        return output, (low, high)
    if high <= low:
        output[valid] = 128
        return output, (low, high)
    scaled = (plane - low) / (high - low)
    scaled = np.clip(scaled, 0.0, 1.0) * 255.0
    output[valid] = np.rint(scaled[valid]).astype(np.uint8)
    return output, (low, high)


@dataclass(frozen=True)
class Preview:
    """一张用于画布显示的快视图。"""

    source_path: str
    array: np.ndarray
    source_width: int
    source_height: int
    width: int
    height: int
    bands: tuple[int, ...]
    mode: str
    percentiles: tuple[float, float]
    stretch_limits: tuple[tuple[float, float], ...]
    source_resolution: tuple[float, float]
    ground_resolution: tuple[float, float]
    source_transform: Affine
    crs: object | None
    nodata: float | None
    overview_level: int
    ramp: str | None = None
    composition: str = ""
    sensor: str | None = None
    vmin: float | None = None
    vmax: float | None = None
    fixed_range: bool = False

    @property
    def scale(self) -> float:
        """预览宽度相对原始宽度的比例，0–1。"""
        return self.width / self.source_width if self.source_width else 1.0

    @property
    def is_color(self) -> bool:
        """是否为三通道 RGB、伪彩色或固定三色分类快视图。"""
        return self.mode in ("rgb", "pseudocolor", "classification")

    @property
    def band_text(self) -> str:
        """波段号字幕。"""
        return describe_bands(self.bands)

    @property
    def preview_scale_text(self) -> str:
        """给画布叠加层显示的预览比例。"""
        return f"{self.scale * 100:.0f}%"

    @property
    def ground_resolution_text(self) -> str:
        """给叠加层显示的地面分辨率，单位跟随真实坐标系。"""
        value = self.ground_resolution[0]
        crs = self.crs
        if crs is not None and getattr(crs, "is_projected", False):
            return f"{value:.4g} m"
        if crs is not None and getattr(crs, "is_geographic", False):
            return f"{value:.4g}°"
        return f"{value:.4g}"


def _resolve_fixed_range(
    ramp: str | None,
    vmin: float | None,
    vmax: float | None,
    index_key: str | None,
) -> tuple[float, float] | None:
    """为 RdYlGn 指定固定物理值域；其他 ramp 继续按分位拉伸。"""
    if ramp != "rdylgn":
        return None
    if vmin is not None or vmax is not None:
        if vmin is None or vmax is None:
            raise PreviewError("vmin 与 vmax 必须同时提供")
        low, high = float(vmin), float(vmax)
        if not math.isfinite(low) or not math.isfinite(high) or high <= low:
            raise PreviewError("vmin/vmax 必须是有限数，且 vmax 大于 vmin")
        return low, high
    key = str(index_key or "").strip().lower()
    return INDEX_FIXED_RANGES.get(key, RDYLGN_DEFAULT_RANGE)


def _choose_overview_level(
    overview_factors: Sequence[int], downsample_ratio: float
) -> int:
    """返回能覆盖目标比例的最高金字塔层级序号，没有时返回 0。"""
    chosen = 0
    for index, factor in enumerate(overview_factors, start=1):
        if factor <= downsample_ratio * 1.01:
            chosen = index
    return chosen


def build_preview(
    path: str | Path,
    *,
    max_size: int = DEFAULT_MAX_SIZE,
    bands: Sequence[int] | None = None,
    percentiles: tuple[float, float] = DEFAULT_PERCENTILES,
    ramp: str | None = None,
    vmin: float | None = None,
    vmax: float | None = None,
    index_key: str | None = None,
    classification: bool = False,
) -> Preview:
    """从 GeoTIFF 生成指定尺寸的快视图。

    Args:
        path: 输入栅格路径。
        max_size: 快视图最长边的目标像素数。
        bands: 1 个或 3 个从 1 开始的波段号；省略时按传感器/波段描述
            推断红绿蓝，识别不到才退回 B1-B2-B3 并标注「多波段 RGB 回退」。
        percentiles: 线性拉伸使用的低、高分位数。
        ramp: 单波段伪彩色名称（vegetation/water/heat/rdylgn）；省略或
            ``grayscale`` 时保持原来的灰度行为。三波段合成时忽略。
        vmin/vmax: RdYlGn 固定物理值域；省略时按 ``index_key`` 或默认
            [-0.2, 0.8] 推断。EVI 默认 [-0.2, 0.9]。
        index_key: ndvi/evi/savi 等指数名，用于推断 RdYlGn 固定值域。
        classification: 为 True 时按高分耕地固定三色给类别 0/1/2 上色；
            不做 2%–98% 拉伸，也不套任何植被色带。

    Raises:
        PreviewError: 文件无法打开、波段号非法、ramp 未知或读取失败。
    """
    if max_size < 16:
        raise ValueError("快视图目标尺寸不能小于 16 像素")
    active_ramp = _normalize_ramp(ramp)
    fixed_range = _resolve_fixed_range(active_ramp, vmin, vmax, index_key)
    ramp_lut = _ramp_lut(active_ramp) if active_ramp else None
    source = Path(path).expanduser()
    try:
        with rasterio.open(source) as dataset:
            source_width = int(dataset.width)
            source_height = int(dataset.height)
            if source_width <= 0 or source_height <= 0:
                raise PreviewError(f"栅格尺寸无效：{source}")
            count = int(dataset.count)
            descriptions = tuple(dataset.descriptions)
            band_tags = tuple(dataset.tags(index) for index in range(1, count + 1))
            true_bands, sensor_name = infer_true_color_bands(
                count,
                band_descriptions=descriptions,
                band_tags=band_tags,
                tags=dataset.tags(),
                file_name=source.name,
            )
            selected = _resolve_bands(bands, count, true_color_bands=true_bands)
            inferred_color = (
                len(selected) == 3
                and true_bands is not None
                and tuple(selected) == tuple(true_bands)
            )
            ratio = min(1.0, max_size / float(max(source_width, source_height)))
            target_width = max(1, int(round(source_width * ratio)))
            target_height = max(1, int(round(source_height * ratio)))

            if classification:
                # 分类结果只有类别 0/1/2，必须用最近邻读取，避免插值出 1.5 这类值。
                values = dataset.read(
                    1,
                    out_shape=(target_height, target_width),
                    resampling=rasterio.enums.Resampling.nearest,
                )
                array = np.zeros((target_height, target_width, 3), dtype=np.uint8)
                for class_value, color in CLASSIFICATION_PALETTE.items():
                    array[values == class_value] = color
                downsample_ratio = max(
                    source_width / float(target_width),
                    source_height / float(target_height),
                )
                overview_level = _choose_overview_level(
                    dataset.overviews(1), downsample_ratio
                )
                resolution = tuple(abs(float(item)) for item in dataset.res)
                ground_resolution = (
                    resolution[0] * source_width / target_width,
                    resolution[1] * source_height / target_height,
                )
                return Preview(
                    source_path=str(source.resolve()),
                    array=array,
                    source_width=source_width,
                    source_height=source_height,
                    width=target_width,
                    height=target_height,
                    bands=(1,),
                    mode="classification",
                    percentiles=(float(percentiles[0]), float(percentiles[1])),
                    stretch_limits=((0.0, 2.0),),
                    source_resolution=(resolution[0], resolution[1]),
                    ground_resolution=ground_resolution,
                    source_transform=dataset.transform,
                    crs=dataset.crs,
                    nodata=None if dataset.nodata is None else float(dataset.nodata),
                    overview_level=overview_level,
                    ramp=None,
                    composition="分类 · 背景色/水稻/玉米",
                    sensor=None,
                )

            # 只按目标尺寸读取。out_shape 是避免整幅读取的关键参数。
            data = dataset.read(
                indexes=list(selected),
                out_shape=(target_height, target_width),
                resampling=rasterio.enums.Resampling.bilinear,
            )
            data = np.asarray(data, dtype=np.float64)
            if data.ndim == 2:
                data = data[np.newaxis, ...]

            nodata_values = dataset.nodatavals
            valid = np.ones(data.shape[1:], dtype=bool)
            for offset, band_number in enumerate(selected):
                plane = data[offset]
                ink = np.isfinite(plane)
                band_nodata = nodata_values[band_number - 1]
                if band_nodata is not None and math.isfinite(float(band_nodata)):
                    ink &= plane != float(band_nodata)
                valid &= ink

            # 整数 DN 若带 scale/offset，先还原成物理量再做显示拉伸；
            # 已经是 0–1 反射率的数据保持原样。这里只影响显示，不改源文件。
            scales = tuple(float(item) for item in dataset.scales)
            offsets = tuple(float(item) for item in dataset.offsets)
            for offset, band_number in enumerate(selected):
                scale = scales[band_number - 1] if band_number - 1 < len(scales) else 1.0
                bias = offsets[band_number - 1] if band_number - 1 < len(offsets) else 0.0
                if not math.isclose(scale, 1.0) or not math.isclose(bias, 0.0):
                    data[offset] = data[offset] * scale + bias

            planes: list[np.ndarray] = []
            limits: list[tuple[float, float]] = []
            for offset in range(data.shape[0]):
                normalized, limit = _normalize_plane(data[offset], valid, percentiles)
                planes.append(normalized)
                limits.append(limit)

            if len(planes) == 1:
                if ramp_lut is not None:
                    if fixed_range is not None:
                        # 结果指数使用固定物理值域，而不是把每景 2–98% 拉满。
                        low, high = fixed_range
                        scaled = (data[0] - low) / (high - low)
                        scaled = np.clip(scaled, 0.0, 1.0) * 255.0
                        # NaN/NoData 会在后面统一涂纯黑；先避免把 NaN 转成非法索引。
                        indexes = np.rint(np.where(valid, scaled, 0.0)).astype(np.intp)
                        array = ramp_lut[indexes]
                        limits = [fixed_range]
                    else:
                        # 对拉伸后的灰度平面查表上色。
                        array = ramp_lut[planes[0]]
                    array[~valid] = PSEUDOCOLOR_NODATA
                    mode = "pseudocolor"
                    applied_ramp = active_ramp
                else:
                    array = planes[0]
                    mode = "gray"
                    applied_ramp = None
            elif len(planes) == 3:
                array = np.stack(planes, axis=-1)
                mode = "rgb"
                # 三波段是真彩/假彩色合成，忽略单波段 ramp，也不在响应里冒充伪彩。
                applied_ramp = None
            else:  # pragma: no cover - _resolve_bands 已限制为 1 或 3
                raise PreviewError("快视图只支持单波段或三波段合成")

            if mode == "pseudocolor":
                applied_composition = f"伪彩色 · {active_ramp}"
                if fixed_range is not None:
                    applied_composition += (
                        f" · [{fixed_range[0]:g},{fixed_range[1]:g}]"
                    )
            elif len(selected) == 3:
                applied_composition = composition_label(
                    selected, inferred_color=inferred_color
                )
            else:  # pragma: no cover
                applied_composition = composition_label(selected)

            downsample_ratio = max(
                source_width / float(target_width),
                source_height / float(target_height),
            )
            overview_level = _choose_overview_level(
                dataset.overviews(1), downsample_ratio
            )
            resolution = tuple(abs(float(item)) for item in dataset.res)
            ground_resolution = (
                resolution[0] * source_width / target_width,
                resolution[1] * source_height / target_height,
            )
            return Preview(
                source_path=str(source.resolve()),
                array=array,
                source_width=source_width,
                source_height=source_height,
                width=target_width,
                height=target_height,
                bands=selected,
                mode=mode,
                percentiles=(float(percentiles[0]), float(percentiles[1])),
                stretch_limits=tuple(limits),
                source_resolution=(resolution[0], resolution[1]),
                ground_resolution=ground_resolution,
                source_transform=dataset.transform,
                crs=dataset.crs,
                nodata=None if dataset.nodata is None else float(dataset.nodata),
                overview_level=overview_level,
                ramp=applied_ramp,
                composition=applied_composition,
                sensor=sensor_name,
                vmin=None if fixed_range is None else fixed_range[0],
                vmax=None if fixed_range is None else fixed_range[1],
                fixed_range=fixed_range is not None,
            )
    except PreviewError:
        raise
    except (RasterioError, OSError, ValueError, TypeError, IndexError) as exc:
        raise PreviewError(f"无法生成快视图：{source}（{exc}）") from exc


def _resolve_bands(
    bands: Sequence[int] | None,
    band_count: int,
    *,
    true_color_bands: tuple[int, ...] | None = None,
) -> tuple[int, ...]:
    """校验并确定实际要读取的波段号。"""
    if band_count <= 0:
        raise PreviewError("栅格没有可用波段")
    if bands is None:
        if band_count < 3:
            chosen = (1,)
        elif true_color_bands is not None and all(
            1 <= band <= band_count for band in true_color_bands
        ):
            chosen = tuple(true_color_bands)
        else:
            chosen = (1, 2, 3)
    else:
        chosen = tuple(int(item) for item in bands)
    if len(chosen) not in (1, 3):
        raise PreviewError("波段合成必须是 1 个灰度波段或 3 个 RGB 波段")
    for band in chosen:
        if band < 1 or band > band_count:
            raise PreviewError(f"波段号 B{band} 超出文件范围（共 {band_count} 个波段）")
    return chosen


def write_preview_geotiff(preview: Preview, destination: str | Path) -> str:
    """把当前快视图另存为新的 GeoTIFF，绝不覆盖源影像。"""
    target = Path(destination).expanduser()
    if target.resolve() == Path(preview.source_path).resolve():
        raise PreviewError("导出目标不能是原始影像，请另存为新文件")
    if target.exists():
        raise PreviewError(f"导出目标已存在，不会覆盖：{target}")

    if preview.is_color:
        data = np.transpose(preview.array, (2, 0, 1))
    else:
        data = preview.array[np.newaxis, ...]

    scale_x = preview.source_width / preview.width
    scale_y = preview.source_height / preview.height
    transform = preview.source_transform @ Affine.scale(scale_x, scale_y)
    profile = {
        "driver": "GTiff",
        "height": preview.height,
        "width": preview.width,
        "count": int(data.shape[0]),
        "dtype": "uint8",
        "crs": preview.crs,
        "transform": transform,
    }
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with rasterio.open(target, "w", **profile) as dataset:
            dataset.write(data.astype(np.uint8, copy=False))
    except (RasterioError, OSError, ValueError, TypeError) as exc:
        raise PreviewError(f"无法导出快视图：{target}（{exc}）") from exc
    return str(target)
