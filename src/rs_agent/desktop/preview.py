"""快视图读取、波段合成与拉伸。

本模块不依赖 Qt，可在无图形界面的测试中直接调用。预览只为屏幕显示服务：

* 始终通过 ``out_shape`` 让 rasterio 按目标尺寸降采样，优先利用已有的金字塔；
* 绝不把整幅影像读进内存；
* 按所选波段做灰度或 RGB 合成，默认使用线性 2–98% 分位拉伸；
* 单波段传入 ramp 时按色带查表上色，直接产出伪彩色 RGB 像素；
* 统计时排除 NoData 和 NaN，避免异常值把画面拉黑。

读取失败统一抛出 ``PreviewError``（``ValueError`` 的子类），供窗口层捕获。
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

import numpy as np
import rasterio
from rasterio.errors import RasterioError
from rasterio.transform import Affine

# 画布可放大到 4000%，1024 像素的预览会明显发糊；2048 仍远小于常见
# Sentinel-2 整景，且 build_preview 只按目标尺寸读取，不整幅读入内存。
DEFAULT_MAX_SIZE = 2048
DEFAULT_PERCENTILES = (2.0, 98.0)
# 与 rs_algorithms.display.ramp_color 支持的伪彩 ramp 保持一致。
_PSEUDOCOLOR_RAMPS = ("vegetation", "water", "heat")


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


def composition_options(band_count: int) -> list[tuple[str, tuple[int, ...]]]:
    """根据真实波段数返回可用的合成方式。

    不虚构文件里不存在的波段：单波段文件只能灰度显示，只有三个以上
    波段时才提供真彩色，四个以上时才提供 ``B4-B3-B2`` 假彩色。
    """
    options: list[tuple[str, tuple[int, ...]]] = []
    if band_count >= 1:
        options.append(("灰度 B1", (1,)))
    if band_count >= 2:
        options.append(("灰度 B2", (2,)))
    if band_count >= 3:
        options.append(("真彩色 B1-B2-B3", (1, 2, 3)))
    if band_count >= 4:
        options.append(("假彩色 B4-B3-B2", (4, 3, 2)))
    if band_count >= 7:
        options.append(("假彩色 B7-B6-B5", (7, 6, 5)))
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

    @property
    def scale(self) -> float:
        """预览宽度相对原始宽度的比例，0–1。"""
        return self.width / self.source_width if self.source_width else 1.0

    @property
    def is_color(self) -> bool:
        """是否为三通道 RGB 或单波段伪彩色快视图。"""
        return self.mode in ("rgb", "pseudocolor")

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
) -> Preview:
    """从 GeoTIFF 生成指定尺寸的快视图。

    Args:
        path: 输入栅格路径。
        max_size: 快视图最长边的目标像素数。
        bands: 1 个或 3 个从 1 开始的波段号；省略时单波段取 B1，
            多波段优先取 B1-B2-B3。
        percentiles: 线性拉伸使用的低、高分位数。
        ramp: 单波段伪彩色名称（vegetation/water/heat）；省略或
            ``grayscale`` 时保持原来的灰度行为。三波段合成时忽略。

    Raises:
        PreviewError: 文件无法打开、波段号非法、ramp 未知或读取失败。
    """
    if max_size < 16:
        raise ValueError("快视图目标尺寸不能小于 16 像素")
    active_ramp = _normalize_ramp(ramp)
    ramp_lut = _ramp_lut(active_ramp) if active_ramp else None
    source = Path(path).expanduser()
    try:
        with rasterio.open(source) as dataset:
            source_width = int(dataset.width)
            source_height = int(dataset.height)
            if source_width <= 0 or source_height <= 0:
                raise PreviewError(f"栅格尺寸无效：{source}")
            count = int(dataset.count)
            selected = _resolve_bands(bands, count)
            ratio = min(1.0, max_size / float(max(source_width, source_height)))
            target_width = max(1, int(round(source_width * ratio)))
            target_height = max(1, int(round(source_height * ratio)))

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

            planes: list[np.ndarray] = []
            limits: list[tuple[float, float]] = []
            for offset in range(data.shape[0]):
                normalized, limit = _normalize_plane(data[offset], valid, percentiles)
                planes.append(normalized)
                limits.append(limit)

            if len(planes) == 1:
                if ramp_lut is not None:
                    # 对拉伸后的灰度平面查表上色；NoData 保持黑色，避免伪装成低值。
                    array = ramp_lut[planes[0]]
                    array[~valid] = 0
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
            )
    except PreviewError:
        raise
    except (RasterioError, OSError, ValueError, TypeError, IndexError) as exc:
        raise PreviewError(f"无法生成快视图：{source}（{exc}）") from exc


def _resolve_bands(bands: Sequence[int] | None, band_count: int) -> tuple[int, ...]:
    """校验并确定实际要读取的波段号。"""
    if band_count <= 0:
        raise PreviewError("栅格没有可用波段")
    if bands is None:
        chosen = (1,) if band_count < 3 else (1, 2, 3)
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
