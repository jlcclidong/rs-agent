"""遥感工具函数。

这里只放普通 Python 函数。不要在本包中导入 Agent 或 pydantic_ai。
产品只保留 NDVI / NDWI / EVI / SAVI 四个指数算法；辐射定标、
点面判断和 Landsat 波段角色是它们仍在使用的辅助函数。
"""

from rs_agent.tools.catalog import list_algorithms
from rs_agent.tools.geometry import landsat_band_role, point_in_polygon
from rs_agent.tools.indices import compute_evi, compute_ndvi, compute_ndwi, compute_savi
from rs_agent.tools.radiometry import radiometric_calibration

TOOLS = [
    compute_ndvi,
    compute_ndwi,
    compute_evi,
    compute_savi,
    radiometric_calibration,
    landsat_band_role,
    point_in_polygon,
    list_algorithms,
]

__all__ = [tool.__name__ for tool in TOOLS] + ["TOOLS"]
