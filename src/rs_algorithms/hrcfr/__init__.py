"""高分耕地提取（HRCFR）推理包。

对外入口是 :func:`extract_cropland`；权重随包分发，按本文件位置定位，
不依赖仓库外的原始算法目录。
"""

from .config import CLASS_COLORS, DEFAULT_WEIGHT_PATH
from .inference import CroplandResult, extract_cropland

__all__ = ["CLASS_COLORS", "DEFAULT_WEIGHT_PATH", "CroplandResult", "extract_cropland"]
