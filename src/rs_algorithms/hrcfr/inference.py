"""高分耕地提取（HRCFR）CPU 推理。

这里保留 ``HRCFR_script.py`` 的滑窗、多尺度、重叠累加和 argmax 计算，
只替换掉不适合跨平台分发的部分：

* 用 rasterio 读 GeoTIFF，不再依赖 osgeo.gdal；
* 权重、配置按算法包自身位置定位，不依赖启动目录；
* 归一化固定为普通 ``torch.nn.BatchNorm2d``，推理走 CPU；
* 不引入 tqdm / Pillow / yacs，三色预览用项目已有的 OpenCV 写出。

输入影像必须至少 4 个波段；少于 4 个波段时直接给出中文错误，不静默取错波段。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
import rasterio
import torch
from rasterio.windows import Window
from torch.nn import functional as F

from .config import CLASS_COLORS, DEFAULT_WEIGHT_PATH, build_config
from .model import get_seg_model

# 与 HRCFR_script.py 一致：切片重叠 0.15，测试尺寸 1024。
CLIP_OVERLAP = 0.15


@dataclass(frozen=True)
class CroplandResult:
    """一次高分耕地提取写出的两个真实文件。"""

    classification_path: str
    preview_path: str
    width: int
    height: int
    unique_classes: tuple[int, ...]


class RasterTifData:
    """用 rasterio 替代原 ``GDAL_Tif_Data``，只实现推理用到的读块行为。"""

    def __init__(self, path: str | Path, out_channel_num: int, fmt: str):
        self.img_path = str(path)
        self.out_channel_num = int(out_channel_num)
        self.format = fmt
        self.dataset = rasterio.open(self.img_path)
        self.img_width = int(self.dataset.width)
        self.img_height = int(self.dataset.height)
        self.img_bands = int(self.dataset.count)
        self.transform = self.dataset.transform
        self.crs = self.dataset.crs

    def close(self) -> None:
        self.dataset.close()

    def __enter__(self) -> "RasterTifData":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def RasterBlock(self, x: int, y: int, width: int, height: int) -> np.ndarray:
        """读取一块像元，保持原脚本的波段选择规则。

        原 GDAL 实现在 ``img_bands > 3`` 且 ``out_channel_num == 4`` 时返回
        ``block[[0, 1, 2, 3]]``；高分耕地提取固定走这一条。
        """
        block = self.dataset.read(
            window=Window(int(x), int(y), int(width), int(height))
        )
        if self.img_bands < 4 or self.out_channel_num != 4:
            raise ValueError(
                f"影像只有 {self.img_bands} 个波段，高分耕地提取需要前 4 个波段；"
                "不能做高分耕地提取。"
            )
        return block[[0, 1, 2, 3], :, :]


def generate_clip_bbox(
    image_height: int,
    image_width: int,
    clip_height: int,
    clip_width: int,
    overlap_ratio: float,
):
    """按原 ``inference_tools.utils.generate_clip_bbox`` 生成切片框和计数矩阵。"""
    cal_num = np.zeros((image_height, image_width), dtype=np.uint8)

    block_size = max(clip_height, clip_width)
    actual_size = round(block_size * (1 - overlap_ratio))
    clip_box_list: list[list[int]] = []
    pos_row = image_height - block_size
    pos_column = image_width - block_size
    if pos_row < 0:
        pos_row = 0
    if pos_column < 0:
        pos_column = 0

    for r in range(0, image_height - block_size, actual_size):
        for c in range(0, image_width - block_size, actual_size):
            coords = [r, r + block_size, c, c + block_size]
            clip_box_list.append(coords)
            cal_num[r:r + block_size, c:c + block_size] += 1

        # 右侧边界
        coords = [r, r + block_size, pos_column, image_width]
        clip_box_list.append(coords)
        cal_num[r:r + block_size, pos_column:image_width] += 1

    for c in range(0, image_width - block_size, actual_size):
        # 下侧边界
        coords = [pos_row, image_height, c, c + block_size]
        clip_box_list.append(coords)
        cal_num[pos_row:image_height, c:c + block_size] += 1

    # 右下角
    coords = [pos_row, image_height, pos_column, image_width]
    clip_box_list.append(coords)
    cal_num[pos_row:image_height, pos_column:image_width] += 1

    return clip_box_list, np.expand_dims(cal_num, axis=0)


def _clip_tensor(
    tif_data: RasterTifData,
    bbox: list[int],
    image_size: tuple[int, int],
    cfg,
) -> torch.Tensor:
    """读取一个切片、补齐到测试尺寸并做归一化，返回 1×C×H×W。"""
    block_data = tif_data.RasterBlock(
        bbox[2],
        bbox[0],
        bbox[3] - bbox[2],
        bbox[1] - bbox[0],
    ).transpose((1, 2, 0))

    pad_h = max(image_size[0] - (bbox[1] - bbox[0]), 0)
    pad_w = max(image_size[1] - (bbox[3] - bbox[2]), 0)
    pad_list = [0.0] * block_data.shape[-1]
    if pad_h > 0 or pad_w > 0:
        block_data = cv2.copyMakeBorder(
            block_data,
            0,
            pad_h,
            0,
            pad_w,
            cv2.BORDER_CONSTANT,
            value=pad_list,
        )

    # 先 /255，再减均值、除标准差；顺序与原 JZTestDataset 完全一致。
    block_data_ = np.float32(block_data.copy()) / 255.0
    block_data_ -= cfg.DATASET.MEAN
    block_data_ /= cfg.DATASET.STD
    block_data_ = block_data_.transpose((2, 0, 1))
    return torch.from_numpy(np.ascontiguousarray(block_data_)).unsqueeze(0)


def _multi_scale_inference(model, image: torch.Tensor, cfg) -> torch.Tensor:
    """原 ``multi_scale_inference`` 的 CPU 版本。"""

    def multi_scale_aug(image: torch.Tensor, rand_scale: float, cfg) -> torch.Tensor:
        h, w = image.shape[-2:]
        long_size = int(cfg.TEST.BASE_SIZE * rand_scale + 0.5)
        if h > w:
            new_h = long_size
            new_w = int(w * long_size / h + 0.5)
        else:
            new_w = long_size
            new_h = int(h * long_size / w + 0.5)
        return F.interpolate(
            input=image,
            size=[new_h, new_w],
            mode="bilinear",
            align_corners=cfg.MODEL.ALIGN_CORNERS,
        )

    def inference(model, img: torch.Tensor, cfg) -> torch.Tensor:
        size = img.size()
        pred = model(img)
        if cfg.MODEL.NUM_OUTPUTS > 1:
            pred = pred[-1]
        pred = F.interpolate(
            input=pred,
            size=size[-2:],
            mode="bilinear",
            align_corners=cfg.MODEL.ALIGN_CORNERS,
        )
        return pred.exp()

    batch, _, ori_height, ori_width = image.size()
    image = image.clone().detach()
    crop_size = [ori_height, ori_width]
    stride_h = int(crop_size[0] * 1.0)
    stride_w = int(crop_size[1] * 1.0)
    final_pred = torch.zeros([batch, cfg.DATASET.NUM_CLASSES, ori_height, ori_width])
    for scale in cfg.TEST.SCALE_LIST:
        new_img = multi_scale_aug(image, scale, cfg)
        height, width = new_img.shape[-2:]
        if scale <= 1.0:
            preds = inference(model, new_img, cfg)
        else:
            new_h, new_w = new_img.shape[-2:]
            rows = int(np.ceil(1.0 * (new_h - crop_size[0]) / stride_h)) + 1
            cols = int(np.ceil(1.0 * (new_w - crop_size[1]) / stride_w)) + 1
            preds = torch.zeros([batch, cfg.DATASET.NUM_CLASSES, new_h, new_w])
            count = torch.zeros([batch, 1, new_h, new_w])

            for r in range(rows):
                for c in range(cols):
                    h0 = r * stride_h
                    w0 = c * stride_w
                    h1 = min(h0 + crop_size[0], new_h)
                    w1 = min(w0 + crop_size[1], new_w)
                    h0 = max(int(h1 - crop_size[0]), 0)
                    w0 = max(int(w1 - crop_size[1]), 0)
                    crop_img = new_img[:, :, h0:h1, w0:w1]
                    pred = inference(model, crop_img, cfg)
                    preds[:, :, h0:h1, w0:w1] += pred[:, :, 0:h1 - h0, 0:w1 - w0]
                    count[:, :, h0:h1, w0:w1] += 1
            preds = preds / count
            preds = preds[:, :, :height, :width]
        preds = F.interpolate(
            preds,
            (ori_height, ori_width),
            mode="bilinear",
            align_corners=cfg.MODEL.ALIGN_CORNERS,
        )
        final_pred += preds
    return final_pred


def _unique_path(directory: Path, name: str) -> Path:
    candidate = directory / name
    if not candidate.exists():
        return candidate
    stem, suffix = candidate.stem, candidate.suffix
    index = 2
    while True:
        candidate = directory / f"{stem}_{index}{suffix}"
        if not candidate.exists():
            return candidate
        index += 1


def _write_classification(
    prediction: np.ndarray,
    directory: Path,
    input_stem: str,
    tif_data: RasterTifData,
) -> Path:
    """写出单波段分类 GeoTIFF，只复制输入真实存在的地理参考。"""
    target = _unique_path(directory, f"{input_stem}_cropland.tif")
    profile = {
        "driver": "GTiff",
        "height": int(prediction.shape[0]),
        "width": int(prediction.shape[1]),
        "count": 1,
        "dtype": "uint8",
    }
    # 样例 tile_K51E001020_150.tif 的 crs 为 None；这种影像不写 crs，也不写
    # GeoTransform，避免编造输入里没有的坐标系或定位。
    if tif_data.crs is not None:
        profile["crs"] = tif_data.crs
        profile["transform"] = tif_data.transform
    with rasterio.open(target, "w", **profile) as dataset:
        dataset.write(prediction.astype(np.uint8), 1)
        dataset.set_band_description(1, "cropland_class")
    return target


def _write_preview(prediction: np.ndarray, directory: Path, input_stem: str) -> Path:
    """按 0 黑、1 绿 (143,209,50)、2 棕 (182,140,16) 写三色预览图。

    OpenCV 的 ``imwrite`` 按 BGR 解释数组，所以先把 RGB 转成 BGR。颜色只由
    固定调色板决定，不做任何拉伸。
    """
    height, width = prediction.shape
    rgb = np.zeros((height, width, 3), dtype=np.uint8)
    for class_id, color in CLASS_COLORS.items():
        rgb[prediction == class_id] = color
    bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
    target = _unique_path(directory, f"{input_stem}_result.jpg")
    params = [cv2.IMWRITE_JPEG_QUALITY, 100]
    # 4:4:4 采样能尽量保住纯色块；旧版 OpenCV 没有该常量时退回默认采样。
    if hasattr(cv2, "IMWRITE_JPEG_SAMPLING_FACTOR") and hasattr(
        cv2, "IMWRITE_JPEG_SAMPLING_FACTOR_444"
    ):
        params += [
            cv2.IMWRITE_JPEG_SAMPLING_FACTOR,
            cv2.IMWRITE_JPEG_SAMPLING_FACTOR_444,
        ]
    if not cv2.imwrite(str(target), bgr, params):
        raise OSError(f"无法写出三色预览图：{target}")
    return target


def extract_cropland(
    input_path: str | Path,
    output_dir: str | Path,
    *,
    weight_path: str | Path | None = None,
) -> CroplandResult:
    """对一幅至少 4 波段的影像执行高分耕地提取并写出结果文件。

    参数
    ----
    input_path:
        待处理的 GeoTIFF；只读取前 4 个波段。
    output_dir:
        结果目录；分类 GeoTIFF 与三色预览图写入这里。
    weight_path:
        可选权重路径；默认使用算法包内的 ``weights/Cropland67.pth``。
    """
    source = Path(input_path).expanduser().resolve()
    target_dir = Path(output_dir).expanduser().resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    cfg = build_config(weight_path or DEFAULT_WEIGHT_PATH)
    if not Path(cfg.MODEL.PRETRAINED).is_file():
        raise FileNotFoundError(f"找不到高分耕地提取权重：{cfg.MODEL.PRETRAINED}")

    with RasterTifData(source, cfg.MODEL.IN_CHANNEL_NUM, cfg.TEST.FORMAT) as tif_data:
        if tif_data.img_bands < 4:
            raise ValueError(
                f"影像只有 {tif_data.img_bands} 个波段，高分耕地提取需要前 4 个波段；"
                "不能做高分耕地提取。"
            )

        model = get_seg_model(cfg)
        model.eval()

        test_size = cfg.TEST.IMAGE_SIZE
        clip_boxes, count_matrix = generate_clip_bbox(
            tif_data.img_height,
            tif_data.img_width,
            test_size[0],
            test_size[1],
            CLIP_OVERLAP,
        )
        pred_matrix = np.zeros(
            (cfg.DATASET.NUM_CLASSES, tif_data.img_height, tif_data.img_width),
            dtype=np.float32,
        )

        with torch.no_grad():
            for bbox in clip_boxes:
                image = _clip_tensor(tif_data, bbox, tuple(test_size), cfg)
                pred = _multi_scale_inference(model, image, cfg)
                pred_tmp_numpy = pred.squeeze(0).cpu().numpy()
                height = bbox[1] - bbox[0]
                width = bbox[3] - bbox[2]
                pred_matrix[:, bbox[0]:bbox[1], bbox[2]:bbox[3]] += pred_tmp_numpy[
                    :, 0:height, 0:width
                ]

        pred_out = np.argmax(pred_matrix / count_matrix, axis=0)

        input_stem = source.stem
        classification_path = _write_classification(
            pred_out, target_dir, input_stem, tif_data
        )
        preview_path = _write_preview(pred_out, target_dir, input_stem)

    unique_classes = tuple(int(item) for item in np.unique(pred_out))
    return CroplandResult(
        classification_path=str(classification_path),
        preview_path=str(preview_path),
        width=int(pred_out.shape[1]),
        height=int(pred_out.shape[0]),
        unique_classes=unique_classes,
    )
