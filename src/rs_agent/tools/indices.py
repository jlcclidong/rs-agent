"""按文件路径计算 NDVI、NDWI、EVI 和 SAVI。

这些函数是 :class:`rs_agent.services.indices.IndexService` 的薄封装，保留原有
签名，方便智能体和桌面旧路径继续调用。服务层负责反射率定标、元数据解析、
网格检查、分块读写和“不覆盖输入”。

与旧实现的差异（更严格，测试里已写明）：

- 整数 DN 必须有已确认的反射率定标；``scale=1, offset=0`` 不再被当作反射率。
- 同一 CRS 下网格不一致时，服务层会重采样到更高分辨率参考波段并记录；
  不同 CRS 仍然停问，不重投影。
- 输出路径不能与任一输入相同。
"""

from __future__ import annotations

from rs_agent.services.indices import (
    BandInput,
    IndexService,
    NeedsInput,
    NeedsInputError,
)


def _bands(
    *items: tuple[str, str, int],
    scale: float,
    offset: float,
    calibration_confirmed: bool,
) -> dict[str, BandInput]:
    explicit = calibration_confirmed or not (scale == 1.0 and offset == 0.0)
    return {
        role: BandInput(
            role=role,
            path=path,
            band=band,
            scale=scale if explicit else None,
            offset=offset if explicit else None,
        )
        for role, path, band in items
    }


def _run(
    index: str,
    bands: dict[str, BandInput],
    output_path: str,
    *,
    output_nodata: float,
    calibration_confirmed: bool,
    params: dict[str, float] | None = None,
) -> str:
    outcome = IndexService().compute(
        index,
        bands,
        output_path=output_path,
        output_nodata=output_nodata,
        roles_confirmed=True,
        calibration_confirmed=calibration_confirmed,
        params=params,
    )
    if isinstance(outcome, NeedsInput):
        raise NeedsInputError(outcome)
    return outcome.output_path


def compute_ndvi(
    red_path: str,
    nir_path: str,
    output_path: str,
    scale: float = 1.0,
    offset: float = 0.0,
    calibration_confirmed: bool = False,
    red_band: int = 1,
    nir_band: int = 1,
    output_nodata: float = -9999.0,
) -> str:
    """从红光和近红外 GeoTIFF 计算 NDVI，并写出带地理参考的结果。

    浮点反射率可以直接计算。整数影像必须先完成已确认的辐射定标：把
    calibration_confirmed 设为 True，并传入定标用的 scale 和 offset；
    或者先调用 radiometric_calibration，再把浮点结果交给本工具。

    波段角色由参数名（red/nir）确认。同一 CRS 下网格不一致时，服务层会
    重采样到更高分辨率参考波段；不同 CRS 会停问，不会偷偷重投影。

    Args:
        red_path: 红光波段 GeoTIFF 路径。
        nir_path: 近红外波段 GeoTIFF 路径。
        output_path: 输出的单波段 NDVI GeoTIFF；不能与任一输入相同。
        scale: 定标增益，计算前做 value * scale + offset。浮点反射率保持 1。
        offset: 定标偏移。
        calibration_confirmed: 整数影像必须为 True，表示调用方已确认辐射定标。
        red_band: 红光在 red_path 中的波段号，从 1 开始。
        nir_band: 近红外在 nir_path 中的波段号，从 1 开始。
        output_nodata: 写出的 NoData，默认 -9999。

    Returns:
        输出栅格路径。
    """
    return _run(
        "ndvi",
        _bands(
            ("red", red_path, red_band),
            ("nir", nir_path, nir_band),
            scale=scale,
            offset=offset,
            calibration_confirmed=calibration_confirmed,
        ),
        output_path,
        output_nodata=output_nodata,
        calibration_confirmed=calibration_confirmed,
    )


def compute_ndwi(
    green_path: str,
    nir_path: str,
    output_path: str,
    scale: float = 1.0,
    offset: float = 0.0,
    calibration_confirmed: bool = False,
    green_band: int = 1,
    nir_band: int = 1,
    output_nodata: float = -9999.0,
) -> str:
    """计算 McFeeters NDWI = (Green - NIR) / (Green + NIR)，并写出 GeoTIFF。

    整数影像的规则与 compute_ndvi 相同：必须先确认辐射定标。默认近红外
    建议使用 B8，但波段号仍由调用方显式给出。

    Args:
        green_path: 绿光波段路径。
        nir_path: 近红外波段路径。
        output_path: 输出路径；不能与任一输入相同。
        scale: 定标增益。
        offset: 定标偏移。
        calibration_confirmed: 整数影像必须为 True。
        green_band: 绿光波段号，从 1 开始。
        nir_band: 近红外波段号，从 1 开始。
        output_nodata: 写出的 NoData。

    Returns:
        输出栅格路径。
    """
    return _run(
        "ndwi",
        _bands(
            ("green", green_path, green_band),
            ("nir", nir_path, nir_band),
            scale=scale,
            offset=offset,
            calibration_confirmed=calibration_confirmed,
        ),
        output_path,
        output_nodata=output_nodata,
        calibration_confirmed=calibration_confirmed,
    )


def compute_evi(
    blue_path: str,
    red_path: str,
    nir_path: str,
    output_path: str,
    scale: float = 1.0,
    offset: float = 0.0,
    calibration_confirmed: bool = False,
    g: float = 2.5,
    c1: float = 6.0,
    c2: float = 7.5,
    soil_l: float = 1.0,
    blue_band: int = 1,
    red_band: int = 1,
    nir_band: int = 1,
    output_nodata: float = -9999.0,
) -> str:
    """用桌面程序的默认系数计算 EVI，并写出 GeoTIFF。

    整数影像必须先确认辐射定标。蓝光缺失时服务层会停问，不会暗降为 NDVI。
    结果限制在 -1 到 1（保持现状）。

    Args:
        blue_path: 蓝光波段路径。
        red_path: 红光波段路径。
        nir_path: 近红外波段路径。
        output_path: 输出路径；不能与任一输入相同。
        scale: 定标增益，三个波段使用同一组系数。
        offset: 定标偏移。
        calibration_confirmed: 整数影像必须为 True。
        g: 增益，默认 2.5。
        c1: 红光大气校正系数，默认 6。
        c2: 蓝光大气校正系数，默认 7.5。
        soil_l: 土壤调节项，默认 1。
        blue_band: 蓝光波段号。
        red_band: 红光波段号。
        nir_band: 近红外波段号。
        output_nodata: 写出的 NoData。

    Returns:
        输出栅格路径。
    """
    return _run(
        "evi",
        _bands(
            ("blue", blue_path, blue_band),
            ("red", red_path, red_band),
            ("nir", nir_path, nir_band),
            scale=scale,
            offset=offset,
            calibration_confirmed=calibration_confirmed,
        ),
        output_path,
        output_nodata=output_nodata,
        calibration_confirmed=calibration_confirmed,
        params={"g": g, "c1": c1, "c2": c2, "soil_l": soil_l},
    )


def compute_savi(
    red_path: str,
    nir_path: str,
    output_path: str,
    soil_l: float = 0.5,
    scale: float = 1.0,
    offset: float = 0.0,
    calibration_confirmed: bool = False,
    red_band: int = 1,
    nir_band: int = 1,
    output_nodata: float = -9999.0,
) -> str:
    """计算 SAVI，并写出 GeoTIFF。

    整数影像必须先确认辐射定标。土壤调节系数 L 默认 0.5。

    Args:
        red_path: 红光波段路径。
        nir_path: 近红外波段路径。
        output_path: 输出路径；不能与任一输入相同。
        soil_l: 土壤调节系数 L。
        scale: 定标增益。
        offset: 定标偏移。
        calibration_confirmed: 整数影像必须为 True。
        red_band: 红光波段号。
        nir_band: 近红外波段号。
        output_nodata: 写出的 NoData。

    Returns:
        输出栅格路径。
    """
    return _run(
        "savi",
        _bands(
            ("red", red_path, red_band),
            ("nir", nir_path, nir_band),
            scale=scale,
            offset=offset,
            calibration_confirmed=calibration_confirmed,
        ),
        output_path,
        output_nodata=output_nodata,
        calibration_confirmed=calibration_confirmed,
        params={"soil_l": soil_l},
    )
