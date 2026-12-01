"""植被指数工具。当前仅为占位实现。"""


def compute_ndvi(red_path: str, nir_path: str, output_path: str) -> str:
    """计算归一化植被指数（NDVI）栅格。

    这是一个占位函数，尚未接入真实遥感算法。调用会直接失败，
    以免返回编造的栅格数值或文件。

    Args:
        red_path: 红光波段栅格路径。
        nir_path: 近红外波段栅格路径。
        output_path: 计划写入 NDVI 结果的路径。

    Returns:
        结果栅格路径。当前实现不会返回该值。
    """
    raise NotImplementedError(
        "compute_ndvi 尚未实现，不能产生栅格结果。"
        f" red_path={red_path!r} nir_path={nir_path!r} output_path={output_path!r}"
    )
