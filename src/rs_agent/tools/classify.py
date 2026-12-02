"""监督分类、非监督分类和分类后处理的文件工具。"""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np

from rs_agent.io.jsondata import dump_json, load_json
from rs_agent.io.raster import (
    RasterBand,
    assert_same_grid,
    is_integer_raster,
    read_band,
    read_stack,
    write_raster,
)
from rs_algorithms import call
from rs_algorithms.mlc import ClassSignature
from rs_algorithms.svm import Standardization


def _plain_pixel(value: float, nodata: float | None) -> bool:
    if not math.isfinite(value):
        return False
    if nodata is None or math.isnan(nodata):
        return True
    return value != float(nodata)


def _valid_mask(bands: list[RasterBand]) -> np.ndarray:
    height, width = bands[0].height, bands[0].width
    valid = np.ones((height, width), dtype=bool)
    for band in bands:
        plane = band.values
        if np.issubdtype(plane.dtype, np.floating):
            valid &= np.isfinite(plane)
        if band.nodata is not None and not math.isnan(float(band.nodata)):
            valid &= plane != band.nodata
    return valid


def _feature_rows(path: str) -> tuple[list[list[float]], np.ndarray, RasterBand]:
    bands = read_stack(path)
    assert_same_grid(*bands)
    valid = _valid_mask(bands)
    stack = np.stack([band.values for band in bands], axis=0)
    rows: list[list[float]] = []
    for row, column in zip(*np.nonzero(valid)):
        rows.append([float(stack[index, row, column]) for index in range(stack.shape[0])])
    return rows, valid, bands[0]


def _scatter(valid: np.ndarray, labels: list[int], unassigned: int) -> np.ndarray:
    output = np.full(valid.shape, unassigned, dtype=np.int16)
    if labels:
        output[valid] = np.asarray(labels, dtype=np.int16)
    return output


def _write_classes(template: RasterBand, array: np.ndarray, output_path: str, unassigned: int, name: str) -> str:
    return write_raster(
        output_path,
        array,
        transform=template.transform,
        crs=template.crs,
        nodata=float(unassigned),
        descriptions=[name],
    )


def _samples_from_json(path: str) -> list[tuple[int, list[float]]]:
    payload = load_json(path)
    if not isinstance(payload, list):
        raise ValueError("训练样本 JSON 必须是对象数组，每项含 class_id 和 features")
    samples: list[tuple[int, list[float]]] = []
    for item in payload:
        if not isinstance(item, dict) or "class_id" not in item or "features" not in item:
            raise ValueError("每个训练样本都要有 class_id 和 features")
        samples.append((int(item["class_id"]), [float(value) for value in item["features"]]))
    return samples


def _signature_payload(signature: ClassSignature) -> dict:
    return {
        "class_id": int(signature.class_id),
        "mean": [float(value) for value in signature.mean],
        "covariance": [[float(value) for value in row] for row in signature.covariance],
        "inverse": [[float(value) for value in row] for row in signature.inverse],
        "determinant": float(signature.determinant),
        "sample_count": int(signature.sample_count),
    }


def _signature_from_payload(item: dict) -> ClassSignature:
    return ClassSignature(
        class_id=int(item["class_id"]),
        mean=[float(value) for value in item["mean"]],
        covariance=[[float(value) for value in row] for row in item["covariance"]],
        inverse=[[float(value) for value in row] for row in item["inverse"]],
        determinant=float(item["determinant"]),
        sample_count=int(item["sample_count"]),
    )


def _load_signatures(path: str) -> list[ClassSignature]:
    payload = load_json(path)
    if not isinstance(payload, list) or not payload:
        raise ValueError("签名文件必须是非空 JSON 数组")
    return [_signature_from_payload(item) for item in payload]


def mlc_train(samples_path: str, signatures_path: str, regularization: float = 1e-6) -> str:
    """用 JSON 样本训练最大似然签名。

    样本格式为 [{"class_id": 1, "features": [0.1, 0.2]}]。每个类别至少两个样本。

    Args:
        samples_path: 训练样本 JSON。
        signatures_path: 写出的签名 JSON。
        regularization: 协方差对角正则，默认 1e-6。

    Returns:
        签名文件路径。
    """
    signatures = call(
        "mlc_train",
        samples=_samples_from_json(samples_path),
        regularization=regularization,
    )
    return dump_json(signatures_path, [_signature_payload(item) for item in signatures])


def mlc_train_from_labels(image_path: str, label_path: str, signatures_path: str, regularization: float = 1e-6) -> str:
    """从同网格的类别栅格提取像元并训练最大似然签名。

    标签中的 NoData 不参与训练。每个保留下来的类别至少要有两个像元。

    Args:
        image_path: 多波段特征影像。
        label_path: 整数类别栅格，与影像同一网格。
        signatures_path: 写出的签名 JSON。
        regularization: 协方差对角正则。

    Returns:
        签名文件路径。
    """
    rows, valid, template = _feature_rows(image_path)
    labels = read_band(label_path, 1)
    assert_same_grid(template, labels)
    if not is_integer_raster(labels):
        raise ValueError("类别栅格必须是整数")
    label_values = labels.values
    samples: list[tuple[int, list[float]]] = []
    cursor = 0
    for row, column in zip(*np.nonzero(valid)):
        features = rows[cursor]
        cursor += 1
        label = int(label_values[row, column])
        if not _plain_pixel(float(label), labels.nodata):
            continue
        samples.append((label, features))
    signatures = call("mlc_train", samples=samples, regularization=regularization)
    return dump_json(signatures_path, [_signature_payload(item) for item in signatures])


def mlc_predict(image_path: str, signatures_path: str, output_path: str, unassigned: int = 0) -> str:
    """用已训练的签名对整幅影像做最大似然分类。

    无效像元写成 unassigned。默认 0，并作为输出 NoData。若 0 本身是类别，请改用别的编号。

    Args:
        image_path: 多波段特征影像，波段数要和训练特征一致。
        signatures_path: mlc_train 写出的 JSON。
        output_path: 整数类别 GeoTIFF。
        unassigned: 未能分类或无效像元的值。

    Returns:
        输出栅格路径。
    """
    rows, valid, template = _feature_rows(image_path)
    labels = call(
        "mlc_predict",
        pixels=rows,
        signatures=_load_signatures(signatures_path),
        nodata=unassigned,
    )
    array = _scatter(valid, labels, unassigned)
    return _write_classes(template, array, output_path, unassigned, "mlc")


def kmeans_classify(
    image_path: str,
    output_path: str,
    classes: int = 5,
    max_iterations: int = 50,
    change_threshold: float = 0.001,
    seed: int = 12345,
) -> str:
    """对多波段影像做标准化 k-means++，类别号从 1 开始，无效像元为 0。

    Args:
        image_path: 多波段 GeoTIFF。
        output_path: 整数类别栅格。
        classes: 类别数。
        max_iterations: 最大迭代次数。
        change_threshold: 像元标签变化比例低于该值时停止。
        seed: 随机种子。相同种子在 Python 里可重复，不保证和 C++ mt19937 一致。

    Returns:
        输出栅格路径。
    """
    rows, valid, template = _feature_rows(image_path)
    if len(rows) < classes:
        raise ValueError("有效像元少于类别数，无法做 k-means")
    model = call(
        "kmeans",
        rows=rows,
        classes=classes,
        max_iterations=max_iterations,
        change_threshold=change_threshold,
        seed=seed,
    )
    array = _scatter(valid, model.predict(rows), 0)
    return _write_classes(template, array, output_path, 0, "kmeans")


def isodata_classify(
    image_path: str,
    output_path: str,
    initial_classes: int = 5,
    max_classes: int = 10,
    max_iterations: int = 50,
    min_cluster_size: int = 20,
    change_threshold: float = 0.001,
    merge_distance: float = 1.0,
    split_std: float = 1.0,
    seed: int = 12345,
) -> str:
    """对多波段影像做 ISODATA。类别号从 1 开始，无效像元为 0。

    Args:
        image_path: 多波段 GeoTIFF。
        output_path: 整数类别栅格。
        initial_classes: 初始类别数。
        max_classes: 分裂后允许的最多类别数。
        max_iterations: 最大迭代次数。
        min_cluster_size: 小簇会被删除，像元改派到最近的簇。
        change_threshold: 标签变化比例阈值。
        merge_distance: 标准化空间中的合并距离。
        split_std: 触发分裂的标准差。
        seed: 随机种子。

    Returns:
        输出栅格路径。
    """
    rows, valid, template = _feature_rows(image_path)
    if not rows:
        raise ValueError("影像中没有可用于聚类的有效像元")
    model = call(
        "isodata",
        rows=rows,
        initial_classes=initial_classes,
        max_classes=max_classes,
        max_iterations=max_iterations,
        min_cluster_size=min_cluster_size,
        change_threshold=change_threshold,
        merge_distance=merge_distance,
        split_std=split_std,
        seed=seed,
    )
    array = _scatter(valid, model.predict(rows), 0)
    return _write_classes(template, array, output_path, 0, "isodata")


def majority_filter(input_path: str, output_path: str, kernel_size: int = 3, band: int = 1) -> str:
    """对整数类别栅格做奇数窗口多数滤波。票数相同则保留较小的类别号。

    Args:
        input_path: 整数类别 GeoTIFF。
        output_path: 滤波结果。
        kernel_size: 奇数窗口边长，至少为 3。
        band: 波段号。

    Returns:
        输出栅格路径。
    """
    source = read_band(input_path, band)
    if not is_integer_raster(source):
        raise ValueError("多数滤波需要整数类别栅格")
    classes = [int(value) for value in source.values.reshape(-1).tolist()]
    filtered = call("majority_filter", class_map=classes, width=source.width, kernel_size=kernel_size)
    array = np.asarray(filtered, dtype=source.dtype).reshape(source.height, source.width)
    return write_raster(
        output_path,
        array,
        transform=source.transform,
        crs=source.crs,
        nodata=source.nodata,
        descriptions=["majority"],
    )


def remove_small_patches(input_path: str, output_path: str, min_pixels: int, band: int = 1) -> str:
    """去掉四连通小斑块，并入相邻的非 0 类别。类别 0 保持不动。

    Args:
        input_path: 整数类别 GeoTIFF。
        output_path: 结果栅格。
        min_pixels: 小于该像元数的斑块会被合并。
        band: 波段号。

    Returns:
        输出栅格路径。
    """
    source = read_band(input_path, band)
    if not is_integer_raster(source):
        raise ValueError("小斑块去除需要整数类别栅格")
    classes = [int(value) for value in source.values.reshape(-1).tolist()]
    cleaned = call("remove_small_patches", class_map=classes, width=source.width, min_pixels=min_pixels)
    array = np.asarray(cleaned, dtype=source.dtype).reshape(source.height, source.width)
    return write_raster(
        output_path,
        array,
        transform=source.transform,
        crs=source.crs,
        nodata=source.nodata,
        descriptions=["patches"],
    )


def _accuracy_payload(metric) -> dict:
    return {
        "overall": float(metric.overall),
        "kappa": float(metric.kappa),
        "total": int(metric.total),
        "correct": int(metric.correct),
        "matrix": [[int(value) for value in row] for row in metric.matrix],
        "user_accuracy": [float(metric.user_accuracy(index)) for index in range(metric.class_count)],
        "producer_accuracy": [float(metric.producer_accuracy(index)) for index in range(metric.class_count)],
    }


def evaluate_accuracy_rasters(truth_path: str, predicted_path: str, class_count: int) -> dict:
    """比较两幅同网格的类别栅格，计算总体精度、Kappa、用户精度和生产者精度。

    混淆矩阵的行是预测类别，列是参考类别。NoData 像元不计入。类别编号要落在 0 到 class_count-1。

    Args:
        truth_path: 参考类别栅格。
        predicted_path: 预测类别栅格。
        class_count: 类别数。

    Returns:
        overall、kappa、total、correct、matrix、user_accuracy、producer_accuracy。
    """
    truth = read_band(truth_path, 1)
    predicted = read_band(predicted_path, 1)
    assert_same_grid(truth, predicted)
    pairs: list[tuple[int, int]] = []
    for left, right in zip(truth.values.reshape(-1).tolist(), predicted.values.reshape(-1).tolist()):
        if not _plain_pixel(float(left), truth.nodata) or not _plain_pixel(float(right), predicted.nodata):
            continue
        pairs.append((int(left), int(right)))
    return _accuracy_payload(call("accuracy", pairs=pairs, class_count=class_count))


def evaluate_accuracy_pairs(pairs_path: str, class_count: int) -> dict:
    """从 JSON 样本对计算精度。每项是 [参考类别, 预测类别]。

    Args:
        pairs_path: JSON 数组，例如 [[0, 0], [1, 1]]。
        class_count: 类别数。

    Returns:
        与 evaluate_accuracy_rasters 相同的指标字典。
    """
    payload = load_json(pairs_path)
    if not isinstance(payload, list):
        raise ValueError("样本对 JSON 必须是数组")
    pairs = [(int(item[0]), int(item[1])) for item in payload]
    return _accuracy_payload(call("accuracy", pairs=pairs, class_count=class_count))


def _rows_from_json(path: str) -> list[list[float]]:
    payload = load_json(path)
    if isinstance(payload, dict):
        payload = payload.get("rows")
    if not isinstance(payload, list) or not payload:
        raise ValueError("样本 JSON 需要 rows 数组，或直接写成二维数组")
    return [[float(value) for value in row] for row in payload]


def svm_standardize(samples_path: str, output_path: str) -> str:
    """按 OpenCV meanStdDev 的方式计算每列均值和总体标准差。

    标准差小于 1e-6 时记为 1。不需要安装之外的桌面程序。

    Args:
        samples_path: {"rows": [[...], ...]} 或直接的二维数组。
        output_path: 写出 mean 和 stdev 的 JSON。

    Returns:
        输出 JSON 路径。
    """
    scaler = call("svm_standardize", rows=_rows_from_json(samples_path))
    return dump_json(
        output_path,
        {"mean": [float(value) for value in scaler.mean], "stdev": [float(value) for value in scaler.stdev]},
    )


def _read_standardization(path: str) -> Standardization:
    payload = load_json(path)
    return Standardization(
        mean=[float(value) for value in payload["mean"]],
        stdev=[float(value) for value in payload["stdev"]],
    )


def svm_train(
    samples_path: str,
    model_path: str,
    standardization_path: str = "",
    kernel: str = "rbf",
    c: float = 10.0,
    gamma: float = 0.5,
    degree: float = 3.0,
    coef0: float = 0.0,
    max_iterations: int = 1000,
    epsilon: float = 1e-6,
    standardize: bool = True,
) -> str:
    """训练 OpenCV C_SVC，并把模型写到 model_path。

    样本 JSON 格式为 {"rows": [[...]], "labels": [1, 1, 2]}。
    默认先做列标准化。standardize 为 True 时必须提供 standardization_path。
    内核只能是 linear、rbf 或 poly。

    Args:
        samples_path: 含 rows 和 labels 的 JSON。
        model_path: OpenCV 模型输出路径。
        standardization_path: 标准化参数 JSON。不做标准化时可留空。
        kernel: linear、rbf 或 poly。
        c: 惩罚系数，默认 10。
        gamma: RBF 或多项式核的 gamma，默认 0.5。
        degree: 多项式次数，默认 3。
        coef0: 多项式核系数，默认 0。
        max_iterations: 最大迭代次数。
        epsilon: 停止精度。
        standardize: 是否在训练前标准化。

    Returns:
        模型文件路径。
    """
    if kernel not in {"linear", "rbf", "poly"}:
        raise ValueError("kernel 只能是 linear、rbf 或 poly")
    payload = load_json(samples_path)
    if not isinstance(payload, dict) or "rows" not in payload or "labels" not in payload:
        raise ValueError("SVM 样本 JSON 必须包含 rows 和 labels")
    rows = [[float(value) for value in row] for row in payload["rows"]]
    labels = [int(value) for value in payload["labels"]]
    model, scaler = call(
        "svm_train",
        rows=rows,
        labels=labels,
        kernel=kernel,
        c=c,
        gamma=gamma,
        degree=degree,
        coef0=coef0,
        max_iterations=max_iterations,
        epsilon=epsilon,
        standardize=standardize,
    )
    Path(model_path).parent.mkdir(parents=True, exist_ok=True)
    model.save(model_path)
    if standardize:
        if not standardization_path:
            raise ValueError("standardize=True 时必须提供 standardization_path")
        if scaler is None:
            raise ValueError("训练没有返回标准化参数")
        dump_json(
            standardization_path,
            {"mean": [float(value) for value in scaler.mean], "stdev": [float(value) for value in scaler.stdev]},
        )
    return str(model_path)


def svm_predict_raster(
    image_path: str,
    model_path: str,
    output_path: str,
    standardization_path: str = "",
    unassigned: int = 0,
) -> str:
    """用已保存的 OpenCV SVM 模型预测整幅影像。

    训练时如果做了标准化，这里必须传入同一个 standardization_path。
    无效像元写成 unassigned。

    Args:
        image_path: 多波段 GeoTIFF。
        model_path: svm_train 保存的模型。
        output_path: 整数类别栅格。
        standardization_path: 标准化 JSON。模型未标准化时留空。
        unassigned: 无效像元的值。

    Returns:
        输出栅格路径。
    """
    import cv2

    rows, valid, template = _feature_rows(image_path)
    if not rows:
        return _write_classes(template, _scatter(valid, [], unassigned), output_path, unassigned, "svm")
    features = rows
    if standardization_path:
        features = _read_standardization(standardization_path).apply(rows)
    model = cv2.ml.SVM_load(model_path)
    matrix = np.asarray(features, dtype=np.float32)
    _code, result = model.predict(matrix)
    labels = [int(value) for value in np.asarray(result).reshape(-1).tolist()]
    array = _scatter(valid, labels, unassigned)
    return _write_classes(template, array, output_path, unassigned, "svm")
