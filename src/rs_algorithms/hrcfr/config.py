"""高分耕地提取（HRCFR）的推理配置。

原来 ``config/inference/cropland67.yaml`` 要靠 yacs 读入；这套算法只做推理，
因此把真正用到的字段收进普通对象，避免为了几项配置再增加 yacs 依赖。
数值与 Cropland67 权重训练时保持一致，不能随手改动。
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

# 权重跟着算法包一起分发；路径按本文件位置定位，不依赖启动时的当前目录。
PACKAGE_DIR = Path(__file__).resolve().parent
DEFAULT_WEIGHT_PATH = PACKAGE_DIR / "weights" / "Cropland67.pth"

# 原脚本 GDAL_Tif_Data 在 img_bands > 3 且 out_channel_num == 4 时取前 4 个波段。
IN_CHANNEL_NUM = 4
NUM_CLASSES = 3

# 归一化顺序：先除以 255，再减均值、除标准差。
MEAN = [0.22493857, 0.23997531, 0.25623437, 0.44171902]
STD = [0.11712368, 0.12382769, 0.13439209, 0.16792593]

# 三色预览：0 黑、1 绿、2 棕。只用于写图，不参与分类计算。
CLASS_COLORS = {
    0: (0, 0, 0),
    1: (143, 209, 50),
    2: (182, 140, 16),
}


def build_config(weight_path: str | Path | None = None) -> SimpleNamespace:
    """构造与 cropland67.yaml 等价的推理配置。

    只保留模型、归一化和滑窗推理实际读取的字段。``MODEL.EXTRA`` 用普通
    dict，因为 HRNet 代码按 ``extra['STAGE1']`` 这样的方式取阶段参数。
    """
    config = SimpleNamespace()
    config.MODEL = SimpleNamespace(
        NAME="seg_hrnet_ocr",
        NUM_OUTPUTS=2,
        IN_CHANNEL_NUM=IN_CHANNEL_NUM,
        is_Inference=True,
        PRETRAINED=str(Path(weight_path) if weight_path is not None else DEFAULT_WEIGHT_PATH),
        ALIGN_CORNERS=True,
        OCR=SimpleNamespace(MID_CHANNELS=512, KEY_CHANNELS=256),
        EXTRA={
            "FINAL_CONV_KERNEL": 1,
            "STAGE1": {
                "NUM_MODULES": 1,
                "NUM_RANCHES": 1,
                "BLOCK": "BOTTLENECK",
                "NUM_BLOCKS": [4],
                "NUM_CHANNELS": [64],
                "FUSE_METHOD": "SUM",
            },
            "STAGE2": {
                "NUM_MODULES": 1,
                "NUM_BRANCHES": 2,
                "BLOCK": "BASIC",
                "NUM_BLOCKS": [4, 4],
                "NUM_CHANNELS": [48, 96],
                "FUSE_METHOD": "SUM",
            },
            "STAGE3": {
                "NUM_MODULES": 4,
                "NUM_BRANCHES": 3,
                "BLOCK": "BASIC",
                "NUM_BLOCKS": [4, 4, 4],
                "NUM_CHANNELS": [48, 96, 192],
                "FUSE_METHOD": "SUM",
            },
            "STAGE4": {
                "NUM_MODULES": 3,
                "NUM_BRANCHES": 4,
                "BLOCK": "BASIC",
                "NUM_BLOCKS": [4, 4, 4, 4],
                "NUM_CHANNELS": [48, 96, 192, 384],
                "FUSE_METHOD": "SUM",
            },
        },
    )
    config.DATASET = SimpleNamespace(
        NUM_CLASSES=NUM_CLASSES,
        MEAN=MEAN,
        STD=STD,
    )
    config.TEST = SimpleNamespace(
        IMAGE_SIZE=[1024, 1024],
        BASE_SIZE=1024,
        BATCH_SIZE_PER_GPU=1,
        FORMAT="RGB",
        FLIP_TEST=False,
        MULTI_SCALE=True,
        SCALE_LIST=[1.0],
    )
    return config
