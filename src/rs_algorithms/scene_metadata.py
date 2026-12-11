"""产品元数据解析：Landsat MTL、哨兵 XML 和高分 XML。

规则对齐 AtmosphericCorrection_Landsat8.cpp、AtmosphericCorrection_Sentinel.cpp
和 AtmosphericCorrection_GF.cpp 里的同名解析函数，不另做一套取值。
大气校正入口本身已经移除；IndexService 现在用这些函数读取定标系数与
波段描述，为指数计算做准备。
"""

from __future__ import annotations

import math
import re
import xml.etree.ElementTree as ET
from pathlib import Path


def _strip_spaces(line: str) -> str:
    return "".join(line.split())


def parse_landsat_mtl(text: str) -> dict:
    """解析 Landsat 大气校正实际读取的 MTL 字段。

    先去掉所有空格再匹配，和桌面 ParseMTL 一样。太阳天顶角是
    90 减太阳高度角。纬度是所有 ``_LAT_PRODUCT`` 的平均。
    气溶胶光学厚度和平均高程保持桌面默认值，不在这里反演。
    """
    meta = {
        "month": 1,
        "day": 1,
        "sza": 40.0,
        "saz": 100.0,
        "lat": 0.0,
        "mean_dem": 0.496,
        "aot": 0.14497,
        "atmos_mode": 3,
        "rad_gain": {},
        "rad_bias": {},
        "collection_number": None,
        "processing_level": None,
        "product_id": "",
        "reflectance_gain": {},
        "reflectance_bias": {},
        "loaded": False,
    }
    latitudes: list[float] = []
    for raw in text.splitlines():
        line = _strip_spaces(raw)
        if "DATE_ACQUIRED=" in line:
            value = line.split("=", 1)[1].replace("-", " ")
            parts = value.split()
            if len(parts) >= 3:
                meta["month"] = int(parts[1])
                meta["day"] = int(parts[2])
        elif "SUN_ELEVATION=" in line:
            meta["sza"] = 90.0 - float(line.split("=", 1)[1])
        elif "SUN_AZIMUTH=" in line:
            meta["saz"] = float(line.split("=", 1)[1])
        elif "RADIANCE_MULT_BAND_" in line:
            band = _band_index(line)
            meta["rad_gain"][band] = float(line.split("=", 1)[1])
        elif "RADIANCE_ADD_BAND_" in line:
            band = _band_index(line)
            meta["rad_bias"][band] = float(line.split("=", 1)[1])
        elif "REFLECTANCE_MULT_BAND_" in line:
            band = _band_index(line)
            meta["reflectance_gain"][band] = float(line.split("=", 1)[1])
        elif "REFLECTANCE_ADD_BAND_" in line:
            band = _band_index(line)
            meta["reflectance_bias"][band] = float(line.split("=", 1)[1])
        elif "COLLECTION_NUMBER=" in line:
            meta["collection_number"] = int(float(line.split("=", 1)[1]))
        elif "PROCESSING_LEVEL=" in line:
            meta["processing_level"] = line.split("=", 1)[1]
        elif "LANDSAT_PRODUCT_ID=" in line:
            meta["product_id"] = line.split("=", 1)[1]
        elif "_LAT_PRODUCT=" in line:
            latitudes.append(float(line.split("=", 1)[1]))
    if latitudes:
        meta["lat"] = sum(latitudes) / len(latitudes)
    meta["atmos_mode"] = landsat_atmos_mode(meta["lat"], meta["month"])
    meta["loaded"] = True
    return meta


def _band_index(line: str) -> int:
    marker = line.find("BAND_") + 5
    end = line.find("=", marker)
    return int(line[marker:end])


def landsat_atmos_mode(latitude: float, month: int) -> int:
    """按纬度和月份选择 6S 大气模式。落在区间外时保持默认 3。"""
    if -15 < latitude <= 15:
        return 1
    if 15 < latitude <= 45:
        return 2 if 4 < month <= 9 else 3
    if 45 < latitude <= 60:
        return 4 if 4 < month <= 9 else 5
    return 3


def find_landsat_mtl(directory: str) -> Path:
    """文件名里包含 MTL.txt 的第一个文件。按文件名排序，避免目录顺序不稳定。"""
    root = Path(directory)
    if not root.is_dir():
        raise ValueError(f"Landsat 产品目录不存在：{directory}")
    matches = sorted(path for path in root.iterdir() if path.is_file() and "MTL.txt" in path.name)
    if not matches:
        raise ValueError(f"未找到 MTL.txt：{directory}")
    return matches[0]


def find_landsat_band(directory: str, band: int) -> Path | None:
    """文件名大写后包含 ``_B{n}.TIF`` 的单波段文件。"""
    tag = f"_B{band}.TIF"
    matches = []
    for path in sorted(Path(directory).iterdir()):
        if path.is_file() and tag in path.name.upper():
            matches.append(path)
    return matches[0] if matches else None


def parse_sentinel_xml(text: str) -> dict:
    """按行读取哨兵 XML 的成像时间、太阳角与反射率定标元数据。

    大气模式在 5 到 9 月为 2，其余月份为 3。气溶胶和目标高度用桌面默认值。
    ``QUANTIFICATION_VALUE`` 和 ``BOA_ADD_OFFSET`` 是加法读取：旧产品没有
    BOA_ADD_OFFSET 时字段保持 None / 空字典，不在这里默认为 0。
    """
    meta = {
        "month": 1,
        "day": 1,
        "sza": 30.0,
        "saz": 120.0,
        "vza": 0.0,
        "vaz": 0.0,
        "atmos_mode": 2,
        "aot": 0.144970,
        "altitude": 1.2,
        "loaded": False,
        "quantification_value": None,
        "boa_add_offset": {},
    }
    for match in re.finditer(
        r"<(?:[\w.-]+:)?QUANTIFICATION_VALUE\b[^>]*>([^<]+)</(?:[\w.-]+:)?QUANTIFICATION_VALUE>",
        text,
        re.IGNORECASE,
    ):
        try:
            meta["quantification_value"] = float(match.group(1).strip())
        except ValueError:
            pass
    for match in re.finditer(
        r"<(?:[\w.-]+:)?BOA_ADD_OFFSET\b([^>]*)>([^<]+)</(?:[\w.-]+:)?BOA_ADD_OFFSET>",
        text,
        re.IGNORECASE,
    ):
        try:
            offset = float(match.group(2).strip())
        except ValueError:
            continue
        meta["boa_add_offset"][_xml_band_id(match.group(1))] = offset

    in_sun = False
    got_time = got_sza = got_saz = False
    for line in text.splitlines():
        if "SENSING_TIME" in line:
            start = line.find(">")
            end = line.find("<", start + 1) if start >= 0 else -1
            if start >= 0 and end > start:
                value = line[start + 1:end]
                if len(value) >= 10:
                    meta["month"] = int(value[5:7])
                    meta["day"] = int(value[8:10])
                    got_time = True
        if "Mean_Sun_Angle" in line:
            in_sun = True
        if in_sun and "ZENITH_ANGLE" in line:
            value = _xml_text(line)
            if value is not None:
                meta["sza"] = float(value)
                got_sza = True
        if in_sun and "AZIMUTH_ANGLE" in line:
            value = _xml_text(line)
            if value is not None:
                meta["saz"] = float(value)
                got_saz = True
        if "/Mean_Sun_Angle" in line:
            in_sun = False
    if not (got_time and got_sza and got_saz):
        return meta
    meta["atmos_mode"] = 2 if 5 <= meta["month"] <= 9 else 3
    meta["loaded"] = True
    return meta


def _xml_text(line: str) -> str | None:
    start = line.find(">")
    if start < 0:
        return None
    end = line.find("<", start + 1)
    if end < 0:
        return None
    return line[start + 1:end]


def _xml_band_id(line: str) -> int | None:
    """读取 XML 属性 ``band_id="4"``；没有该属性时返回 None。"""
    marker = "band_id="
    start = line.find(marker)
    if start < 0:
        return None
    rest = line[start + len(marker):].lstrip()
    if not rest or rest[0] not in {'"', "'"}:
        return None
    quote = rest[0]
    end = rest.find(quote, 1)
    if end < 0:
        return None
    try:
        return int(rest[1:end])
    except ValueError:
        return None


def find_sentinel_bands(tile_path: str, names: list[str] | None = None) -> dict[str, Path]:
    """在 IMG_DATA 下递归查找文件名含 ``_B02`` 这类标记的 JP2。"""
    wanted = names or ["B02", "B03", "B04", "B05", "B06", "B07", "B08", "B8A", "B11", "B12"]
    root = Path(tile_path)
    image_dir = root if root.name == "IMG_DATA" else root / "IMG_DATA"
    if not image_dir.is_dir():
        raise ValueError(f"找不到哨兵 IMG_DATA 目录：{image_dir}")
    found: dict[str, Path] = {}
    for path in image_dir.rglob("*"):
        if not path.is_file() or path.suffix.lower() != ".jp2":
            continue
        stem = path.stem
        for band in wanted:
            if f"_{band}" in stem:
                found.setdefault(band, path)
                break
    return found


def _local_name(tag: str) -> str:
    if "}" in tag:
        return tag.rsplit("}", 1)[-1]
    return tag


def _find_elements(root: ET.Element, name: str) -> list[ET.Element]:
    return [node for node in root.iter() if _local_name(node.tag) == name]


def parse_gaofen_xml(text: str, band_count: int) -> dict:
    """深度优先按标签名读取高分 XML。太阳天顶角优先用 SolarZenith。"""
    try:
        root = ET.fromstring(text)
    except ET.ParseError as exc:
        raise ValueError(f"高分 XML 无法解析：{exc}") from exc

    def text_of(name: str) -> str:
        nodes = _find_elements(root, name)
        if not nodes or nodes[0].text is None:
            return ""
        return nodes[0].text.strip()

    def number_of(name: str) -> float:
        raw = text_of(name)
        if raw == "":
            return float("nan")
        return float(raw)

    solar = number_of("SolarZenith")
    if not math.isfinite(solar):
        elevation = number_of("SolarElevation")
        if not math.isfinite(elevation) or elevation < 0 or elevation > 90:
            raise ValueError("太阳高度角必须在 0 到 90 度范围内")
        solar = 90.0 - elevation
    elif solar < 0 or solar > 90:
        raise ValueError("太阳天顶角必须在 0 到 90 度范围内")

    center = text_of("CenterTime")
    if len(center) < 10:
        raise ValueError("影像时间信息缺失或无效")
    month = int(center[5:7])
    day = int(center[8:10])
    if not 1 <= month <= 12 or not 1 <= day <= 31:
        raise ValueError("影像时间信息缺失或无效")

    gains: dict[int, float] = {}
    offsets: dict[int, float] = {}
    for band in range(1, band_count + 1):
        gain_names = [
            f"Band{band}Gain",
            f"Gain_Band{band}",
            f"RadianceGain_Band{band}",
            f"REFLECTANCE_MULT_BAND_{band}",
            "Gain",
        ]
        offset_names = [
            f"Band{band}Offset",
            f"Offset_Band{band}",
            f"RadianceOffset_Band{band}",
            f"REFLECTANCE_ADD_BAND_{band}",
            "Offset",
        ]
        gain = _first_number(root, gain_names)
        offset = _first_number(root, offset_names)
        gains[band] = 1.0 if not math.isfinite(gain) else gain
        offsets[band] = 0.0 if not math.isfinite(offset) else offset

    return {
        "solar_z": solar,
        "solar_a": number_of("SolarAzimuth"),
        "month": month,
        "day": day,
        "year": center[:4],
        "satellite_id": text_of("SatelliteID"),
        "sensor_id": text_of("SensorID"),
        "gains": gains,
        "offsets": offsets,
    }


def _first_number(root: ET.Element, names: list[str]) -> float:
    for name in names:
        for node in _find_elements(root, name):
            if node.text is None or not node.text.strip():
                continue
            try:
                value = float(node.text.strip())
            except ValueError:
                continue
            if math.isfinite(value):
                return value
    return float("nan")


def gaofen_wavelength(config: dict, satellite: str, sensor: str, band: int) -> tuple[float, float]:
    """波长优先读 Wavelengths，其次读随包 JSON 里的 SR，最后用四波段兜底。"""
    parameter = config.get("Parameter", {}).get(satellite, {}).get(sensor, {})
    wavelengths = parameter.get("Wavelengths")
    if isinstance(wavelengths, dict):
        starts = wavelengths.get("start") or []
        ends = wavelengths.get("end") or []
        if len(starts) >= band and len(ends) >= band:
            return float(starts[band - 1]), float(ends[band - 1])
    ranges = parameter.get("SR")
    if isinstance(ranges, dict) and str(band) in ranges:
        pair = ranges[str(band)]
        if isinstance(pair, list) and len(pair) >= 2:
            return float(pair[0]), float(pair[1])
    four_band = (
        satellite == "GF1" and (sensor.startswith("WFV") or sensor.startswith("PMS"))
    ) or (satellite == "GF2" and sensor.startswith("PMS"))
    if four_band and 1 <= band <= 4:
        starts = (0.45, 0.52, 0.63, 0.77)
        ends = (0.52, 0.59, 0.69, 0.89)
        return starts[band - 1], ends[band - 1]
    raise ValueError(f"缺少 {satellite}/{sensor} 第 {band} 波段的 6S 波长范围")


def gaofen_srf(config: dict, satellite: str, sensor: str, band: int, start: float, end: float) -> list[float]:
    """读取光谱响应，并按 0.0025 微米步长核对样本数。"""
    expected = int(round((end - start) / 0.0025)) + 1
    if start < 0.25 or end > 4.0 or end <= start or expected <= 0:
        raise ValueError(f"第 {band} 波段的 6S 波长范围无效")
    if abs(start + (expected - 1) * 0.0025 - end) > 1e-6:
        raise ValueError(f"第 {band} 波段的波长范围不能被 0.0025 整除")
    try:
        values = config["Parameter"][satellite][sensor]["SRF"][str(band)]
    except KeyError as exc:
        raise ValueError(f"缺少 {satellite}/{sensor} 第 {band} 波段的光谱响应") from exc
    samples = [float(value) for value in values]
    if len(samples) != expected:
        raise ValueError(
            f"第 {band} 波段光谱响应样本数应为 {expected}，实际 {len(samples)}"
        )
    return samples


def bundled_radiometry_config() -> Path:
    """仓库自带的 RadiometricCorrectionParameter.json。"""
    return Path(__file__).resolve().parent / "vendor" / "radiometry" / "RadiometricCorrectionParameter.json"
