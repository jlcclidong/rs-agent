"""点在多边形内，以及 Landsat 波段角色。"""

from __future__ import annotations

from rs_algorithms.geometry import point_in_polygon as _point_in_polygon
from rs_algorithms.landsat import band_role as _band_role


def landsat_band_role(spacecraft: int, band_number: int) -> str:
    """把 Landsat 5、7、8、9 的波段号映射成光谱角色。

    未知卫星或波段返回 unknown。

    Args:
        spacecraft: 卫星号，例如 8 或 9。
        band_number: 波段号。

    Returns:
        coastal、blue、green、red、nir、swir1、swir2、pan、cirrus、tirs1、tirs2 或 unknown。
    """
    return str(_band_role(spacecraft=spacecraft, band_number=band_number))


def point_in_polygon(x: float, y: float, polygon: list[list[float]]) -> bool:
    """偶奇规则判断点是否在多边形内。多边形至少三个顶点，每个顶点是 [x, y]。

    Args:
        x: 点的 x。
        y: 点的 y。
        polygon: 顶点列表，不要求重复首尾点。

    Returns:
        点在多边形内时为 True。
    """
    if any(len(pair) != 2 for pair in polygon):
        raise ValueError("每个顶点必须是 [x, y]")
    points = [(float(pair[0]), float(pair[1])) for pair in polygon]
    return bool(_point_in_polygon(x=x, y=y, polygon=points))
