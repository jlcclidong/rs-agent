"""6S 系数和大气校正像元公式的文件工具。"""

from __future__ import annotations

import numpy as np

from rs_agent.io.raster import DEFAULT_NODATA, read_band, write_raster
from rs_algorithms import call


def run_sixs(input_text: str, executable: str = "") -> dict[str, float]:
    """运行 6SV 1.1，从一段完整输入文本读取 xa、xb、xc。

    捆绑的可执行文件只适用于 Linux x86_64。其他系统请传入自己编译的 sixsV1.1 路径。

    Args:
        input_text: 6S 输入文本。
        executable: 可执行文件路径。留空则使用捆绑程序或 PATH 上的 sixsV1.1。

    Returns:
        xa、xb、xc。
    """
    coefficients = call("sixs", input_text=input_text, executable=executable or None)
    return {name: float(coefficients[name]) for name in ("xa", "xb", "xc")}


def run_sixs_landsat8(
    band: int,
    sza: float,
    saz: float,
    month: int,
    day: int,
    atmos_mode: int,
    aot: float = 0.14497,
    mean_dem: float = 0.496,
    executable: str = "",
) -> dict[str, float]:
    """用包内的 Landsat-8 光谱响应生成 6S 输入并返回 xa、xb、xc。

    band 取 1 到 7。平台限制与 run_sixs 相同。

    Args:
        band: Landsat-8 光谱波段，1 到 7。
        sza: 太阳天顶角。
        saz: 太阳方位角。
        month: 月。
        day: 日。
        atmos_mode: 6S 大气模式编号。
        aot: 550 nm 气溶胶光学厚度，默认 0.14497。
        mean_dem: 平均高程，默认 0.496。正值会按桌面程序写成负的目标高度。
        executable: 可选的 6S 可执行文件。

    Returns:
        xa、xb、xc。
    """
    coefficients = call(
        "sixs_landsat8",
        band=band,
        sza=sza,
        saz=saz,
        month=month,
        day=day,
        atmos_mode=atmos_mode,
        aot=aot,
        mean_dem=mean_dem,
        executable=executable or None,
    )
    return {name: float(coefficients[name]) for name in ("xa", "xb", "xc")}


def apply_landsat8_atmosphere(
    input_path: str,
    output_path: str,
    xa: float,
    xb: float,
    xc: float,
    gain: float,
    bias: float,
    band: int = 1,
) -> str:
    """把 Landsat-8 辐射定标和 6S 系数应用到整幅栅格。

    输出是地表反射率乘以 10000 的 int16，NoData 为 -9999。DN 小于等于 0 记为 NoData。

    Args:
        input_path: DN 栅格。
        output_path: 校正结果。
        xa: 6S 系数。
        xb: 6S 系数。
        xc: 6S 系数。
        gain: 辐射亮度增益。
        bias: 辐射亮度偏移。
        band: 波段号。

    Returns:
        输出栅格路径。
    """
    source = read_band(input_path, band)
    scaled = call(
        "atmospheric_landsat8_apply",
        samples=source.flat_floats(),
        xa=xa,
        xb=xb,
        xc=xc,
        gain=gain,
        bias=bias,
    )
    array = np.asarray(scaled, dtype=np.int16).reshape(source.height, source.width)
    return write_raster(
        output_path,
        array,
        transform=source.transform,
        crs=source.crs,
        nodata=-9999,
        descriptions=["landsat8_surface"],
    )


def apply_reflectance_atmosphere(
    input_path: str,
    output_path: str,
    xa: float,
    xb: float,
    xc: float,
    scale: float = 10000.0,
    band: int = 1,
    input_nodata: float | None = None,
) -> str:
    """哨兵和高分路径：存储值除以 scale 得到表观反射率，再用 xa、xb、xc 校正。

    本工具只套用像元公式。哨兵和高分的光谱响应表没有随包提供，不能在这里自动生成 6S 输入。

    Args:
        input_path: 表观反射率量化值栅格。
        output_path: float32 地表反射率。
        xa: 6S 系数。
        xb: 6S 系数。
        xc: 6S 系数。
        scale: 量化比例，默认 10000。
        band: 波段号。
        input_nodata: 覆盖文件 NoData。省略时用文件自己的 NoData。

    Returns:
        输出栅格路径。
    """
    source = read_band(input_path, band)
    sentinel = source.nodata if input_nodata is None else float(input_nodata)
    corrected = call(
        "atmospheric_reflectance_apply",
        samples=source.flat_floats(),
        xa=xa,
        xb=xb,
        xc=xc,
        scale=scale,
        input_nodata=sentinel,
    )
    array = np.asarray(corrected, dtype=np.float32).reshape(source.height, source.width)
    return write_raster(
        output_path,
        array,
        transform=source.transform,
        crs=source.crs,
        nodata=DEFAULT_NODATA,
        descriptions=["surface_reflectance"],
    )


def atmospheric_landsat8_scene(
    input_path: str,
    output_path: str,
    band: int,
    gain: float,
    bias: float,
    sza: float,
    saz: float,
    month: int,
    day: int,
    atmos_mode: int,
    aot: float = 0.14497,
    mean_dem: float = 0.496,
    raster_band: int = 1,
    executable: str = "",
) -> str:
    """读取 Landsat-8 单波段，运行 6S，写出整幅地表反射率。

    桌面程序会解析 MTL。这里不解析 MTL，太阳几何、增益和偏置由调用方传入。
    光谱响应使用包内 Landsat-8 波段 1 到 7。6S 程序仅保证 Linux x86_64。

    Args:
        input_path: 一个波段的 DN GeoTIFF。
        output_path: int16 结果，反射率乘以 10000，NoData 为 -9999。
        band: Landsat-8 光谱波段号，1 到 7，用来选择 6S 响应。
        gain: 该波段的辐射亮度增益。
        bias: 该波段的辐射亮度偏移。
        sza: 太阳天顶角。
        saz: 太阳方位角。
        month: 月。
        day: 日。
        atmos_mode: 6S 大气模式。
        aot: 气溶胶光学厚度。
        mean_dem: 平均高程。
        raster_band: 文件中的波段号。单波段文件用 1。
        executable: 可选的 6S 可执行文件。

    Returns:
        输出栅格路径。
    """
    coefficients = run_sixs_landsat8(
        band=band,
        sza=sza,
        saz=saz,
        month=month,
        day=day,
        atmos_mode=atmos_mode,
        aot=aot,
        mean_dem=mean_dem,
        executable=executable,
    )
    return apply_landsat8_atmosphere(
        input_path,
        output_path,
        xa=coefficients["xa"],
        xb=coefficients["xb"],
        xc=coefficients["xc"],
        gain=gain,
        bias=bias,
        band=raster_band,
    )
