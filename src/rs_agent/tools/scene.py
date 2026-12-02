"""整景大气校正、正射、匹配和 RPC 精化的文件工具。"""

from __future__ import annotations

from rs_algorithms import call


def atmospheric_correction_landsat8(input_dir: str, output_dir: str, executable: str = "") -> dict:
    """对 Landsat-8 产品目录做完整大气校正。

    自动寻找 MTL.txt 以及 _B1.TIF 到 _B7.TIF。太阳天顶角为 90 减太阳高度角。
    气溶胶光学厚度默认 0.14497，平均高程默认 0.496，与桌面一致。
    结果是各波段 BandN_SR.tif 和 Landsat8_SR_Stacked.tif，int16，NoData 为 -9999。

    Args:
        input_dir: 产品目录。
        output_dir: 输出目录，不存在时会创建。
        executable: 可选的 6S 程序。留空则使用捆绑的 Linux x86_64 程序。

    Returns:
        包含 bands、stacked 和解析出的太阳几何、大气模式。
    """
    return call(
        "atmospheric_landsat8",
        input_dir=input_dir,
        output_dir=output_dir,
        executable=executable or None,
    )


def atmospheric_correction_sentinel2(
    tile_path: str,
    xml_path: str,
    output_dir: str,
    executable: str = "",
) -> dict:
    """对哨兵-2 瓦片做大气校正。

    在 IMG_DATA 中查找 B02、B03、B04、B05、B06、B07、B08、B8A、B11、B12 的 JP2。
    光谱响应用源码里的 S2A 表。表观反射率是 DN/10000。
    输出各波段 _SR.tif 和 Sentinel2_SR_Stacked.tif。

    Args:
        tile_path: 瓦片目录或 IMG_DATA 目录。
        xml_path: 元数据 XML。
        output_dir: 输出目录。
        executable: 可选的 6S 程序。

    Returns:
        bands、stacked 和波段名。
    """
    return call(
        "atmospheric_sentinel2",
        tile_path=tile_path,
        xml_path=xml_path,
        output_dir=output_dir,
        executable=executable or None,
    )


def atmospheric_correction_gf(
    tiff_path: str,
    xml_path: str,
    output_path: str = "",
    config_path: str = "",
    executable: str = "",
) -> str:
    """对高分 TIFF 和同目录 XML 做大气校正。

    默认使用仓库里的 RadiometricCorrectionParameter.json，也可以用 config_path 覆盖。
    像元公式与桌面一致：先除以 10000，再套 6S 系数。XML 里的增益会被读出，
    但桌面写像元时没有使用它。未指定输出时写到 {stem}_corrected.tiff。

    Args:
        tiff_path: 高分 GeoTIFF。
        xml_path: 同名或配套 XML。
        output_path: 输出路径。留空则用默认文件名。
        config_path: 可选的辐射参数 JSON。
        executable: 可选的 6S 程序。

    Returns:
        输出 TIFF 路径。
    """
    return call(
        "atmospheric_gf",
        tiff_path=tiff_path,
        xml_path=xml_path,
        output_path=output_path,
        config_path=config_path,
        executable=executable or None,
    )


def orthorectify(
    input_path: str,
    dem_path: str,
    output_path: str,
    resolution: float = 0.0,
    reference_path: str = "",
    resample: str = "bilinear",
    dem_height_datum: str = "ellipsoidal",
    remove_black_edge: bool = False,
) -> str:
    """用 RPC 和 DEM 做正射。

    参考影像如果提供，只用来决定投影坐标系和分辨率，不参与匹配。
    resample 可以是 nearest、bilinear 或 cubic。
    dem_height_datum 为 ellipsoidal 时不做垂直基准改正，为 orthometric 时请求 GDAL 做垂直基准转换。
    remove_black_edge 与桌面一样是空接口，传入 True 也不会裁黑边。

    Args:
        input_path: 带 RPC 的影像。
        dem_path: DEM。
        output_path: 输出 GeoTIFF，不能已存在。
        resolution: 输出分辨率。小于等于 0 时从参考影像读取。
        reference_path: 可选参考影像。
        resample: nearest、bilinear 或 cubic。
        dem_height_datum: ellipsoidal 或 orthometric。
        remove_black_edge: 保留参数，当前不裁剪。

    Returns:
        输出路径。
    """
    return call(
        "ortho_correction",
        input_path=input_path,
        dem_path=dem_path,
        output_path=output_path,
        resolution=resolution,
        reference_path=reference_path,
        resample=resample,
        dem_height_datum=dem_height_datum,
        remove_black_edge=remove_black_edge,
    )


def match_reference_image(
    baseline_path: str,
    reference_path: str,
    maximum_features: int = 8000,
    ratio_threshold: float = 0.75,
    grid_rows: int = 5,
    grid_columns: int = 5,
    minimum_occupied_grid_cells: int = 8,
    minimum_matches_after_filtering: int = 20,
    minimum_ransac_inlier_ratio: float = 0.35,
    random_seed: int = 20260804,
) -> dict:
    """用 SIFT 在正射结果和参考影像之间找同名点。

    默认参数与 AutomaticMatchingOptions 一致。返回的点可交给 refine_with_gcps。

    Args:
        baseline_path: 第一阶段正射结果。
        reference_path: 参考影像。
        maximum_features: SIFT 最大特征数。
        ratio_threshold: Lowe 比例阈值。
        grid_rows: 空间网格行数。
        grid_columns: 空间网格列数。
        minimum_occupied_grid_cells: 最少占用格子数。
        minimum_matches_after_filtering: 筛选后最少点数。
        minimum_ransac_inlier_ratio: RANSAC 内点比例下限。
        random_seed: 固定随机种子。

    Returns:
        同名点和匹配统计。
    """
    return call(
        "reference_matching",
        baseline_path=baseline_path,
        reference_path=reference_path,
        maximum_features=maximum_features,
        ratio_threshold=ratio_threshold,
        grid_rows=grid_rows,
        grid_columns=grid_columns,
        minimum_occupied_grid_cells=minimum_occupied_grid_cells,
        minimum_matches_after_filtering=minimum_matches_after_filtering,
        minimum_ransac_inlier_ratio=minimum_ransac_inlier_ratio,
        random_seed=random_seed,
    )


def refine_with_gcps(
    baseline_path: str,
    reference_path: str,
    output_path: str,
    gcp_csv: str = "",
    model: str = "translation",
    ransac_threshold_pixels: float = 2.0,
    minimum_adjustment_points: int = 6,
    minimum_independent_points: int = 5,
) -> dict:
    """用 GCP CSV 做平移、相似或仿射精化。

    CSV 表头为 id,name,role,ortho_pixel,ortho_line,reference_pixel,reference_line,score。
    role 用 adjustment 或 independent。默认只改 GeoTransform，不第二次重采样。

    Args:
        baseline_path: 第一阶段正射结果。
        reference_path: 参考影像。
        output_path: 改正后的影像，不能已存在。
        gcp_csv: 控制点 CSV。
        model: translation、similarity 或 affine。
        ransac_threshold_pixels: 以输出像元为单位的阈值。
        minimum_adjustment_points: 最少拟合点。
        minimum_independent_points: 最少独立检查点。

    Returns:
        模型参数和独立点精度。
    """
    return call(
        "rpc_refinement",
        baseline_path=baseline_path,
        reference_path=reference_path,
        output_path=output_path,
        gcp_csv=gcp_csv,
        model=model,
        ransac_threshold_pixels=ransac_threshold_pixels,
        minimum_adjustment_points=minimum_adjustment_points,
        minimum_independent_points=minimum_independent_points,
    )


def orthorectify_and_register(
    input_path: str,
    dem_path: str,
    reference_path: str,
    output_path: str,
    resolution: float = 0.0,
    resample: str = "bilinear",
    model: str = "translation",
    dem_height_datum: str = "ellipsoidal",
) -> dict:
    """先正射，再用参考影像自动配准并改正地理参考。

    没有人工检查点时，独立点误差只作为内部质量控制，不能当成正式精度。
    若改正没有改善独立点误差，结果文件会被删除并报错。

    Args:
        input_path: 带 RPC 的原始影像。
        dem_path: DEM。
        reference_path: 参考影像，同时提供坐标系、分辨率和匹配纹理。
        output_path: 最终输出，不能已存在。
        resolution: 输出分辨率。小于等于 0 时用参考影像的分辨率。
        resample: nearest、bilinear 或 cubic。
        model: translation、similarity 或 affine。
        dem_height_datum: ellipsoidal 或 orthometric。

    Returns:
        基准影像、改正影像、模型参数和精度。
    """
    return call(
        "automatic_refinement",
        input_path=input_path,
        dem_path=dem_path,
        reference_path=reference_path,
        output_path=output_path,
        resolution=resolution,
        resample=resample,
        model=model,
        dem_height_datum=dem_height_datum,
    )
