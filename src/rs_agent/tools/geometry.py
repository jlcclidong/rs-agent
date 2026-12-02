"""RPC 平移、点在多边形内，以及 Landsat 波段角色。"""

from __future__ import annotations

from rs_algorithms import call


def landsat_band_role(spacecraft: int, band_number: int) -> str:
    """把 Landsat 5、7、8、9 的波段号映射成光谱角色。

    未知卫星或波段返回 unknown。

    Args:
        spacecraft: 卫星号，例如 8 或 9。
        band_number: 波段号。

    Returns:
        coastal、blue、green、red、nir、swir1、swir2、pan、cirrus、tirs1、tirs2 或 unknown。
    """
    return str(call("landsat_band_role", spacecraft=spacecraft, band_number=band_number))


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
    return bool(call("point_in_polygon", x=x, y=y, polygon=points))


def rpc_fit_translation(points: list[dict[str, float]], threshold: float) -> dict:
    """用控制点的中位残差拟合 RPC 平移。

    每个点包含 ortho_x、ortho_y、reference_x、reference_y。
    相似变换和仿射变换仍依赖桌面程序里的 OpenCV RANSAC，这里不实现。

    Args:
        points: 控制点列表。
        threshold: 内点距离阈值。

    Returns:
        parameters 为六个系数 [tx, 1, 0, ty, 0, 1]，以及 inlier_count。
    """
    model = call("rpc_translation", points=points, threshold=threshold)
    return {
        "parameters": [float(value) for value in model["parameters"]],
        "inlier_count": int(model["inlier_count"]),
    }


def rpc_apply_bias(parameters: list[float], x: float, y: float) -> dict[str, float]:
    """应用六点偏差：x' = a0 + a1 x + a2 y，y' 同理。

    Args:
        parameters: 六个系数。
        x: 输入 x。
        y: 输入 y。

    Returns:
        变换后的 x 和 y。
    """
    out_x, out_y = call("rpc_apply", parameters=parameters, x=x, y=y)
    return {"x": float(out_x), "y": float(out_y)}
