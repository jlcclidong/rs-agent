# rs-agent

遥感算法和 Pydantic AI 智能体在同一个仓库里。安装本仓库的依赖后，就可以按文件路径读取 GeoTIFF、调用算法并写出带地理参考和 NoData 的结果。

运行时不需要 openrs、GeoDa 桌面程序、Windows 命令行 `geoda_index_cli.exe`，也不需要本机还留着原来的桌面工程。算法来自 2026-12-01 从桌面 C++ 遥感模块抽出的 `rs_algorithms`，只做数组计算。栅格读写由本仓库的 rasterio 适配层完成。

## 环境

- Python 3.11 或更高版本
- 运行依赖固定为 `pydantic-ai==2.77.0`、`numpy==2.5.5`、`rasterio==1.5.2`、`opencv-python-headless==4.14.0.94`
- 测试依赖为 `pytest==8.4.2`

不使用 Pydantic AI Gateway、Logfire 或 pydantic-ai-harness。模型标识和接口密钥只从环境变量读取。没有密钥时，仍然可以做栅格计算、列出工具和运行测试。

捆绑的 6SV 可执行文件只适用于 Linux x86_64。详见下文「6S 平台限制」。

## 安装

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

使用 uv 时：

```bash
uv venv
source .venv/bin/activate
uv pip install -e ".[dev]"
```

## 不调用模型，直接算指数

`examples/run_raster_tools.py` 在临时目录写两幅整数 DN 影像，先做 Landsat Collection 2 地表反射率定标，再计算 NDVI，并打印坐标系和 NoData。它不请求模型。

```bash
python examples/run_raster_tools.py
```

在 Python 里对已有文件做同样的事：

```python
from rs_agent.tools.radiometry import radiometric_calibration
from rs_agent.tools.indices import compute_ndvi

red = radiometric_calibration("red_dn.tif", "red.tif", gain=0.0000275, offset=-0.2)
nir = radiometric_calibration("nir_dn.tif", "nir.tif", gain=0.0000275, offset=-0.2)
compute_ndvi(red, nir, "ndvi.tif")
```

定标结果已经是浮点反射率，接着算指数时不用再确认。如果仍想对整数影像直接算指数，必须显式确认，并给出 scale 和 offset：

```python
compute_ndvi(
    "red_dn.tif",
    "nir_dn.tif",
    "ndvi.tif",
    scale=0.0000275,
    offset=-0.2,
    calibration_confirmed=True,
)
```

浮点反射率省略这两个参数即可。`red_band`、`nir_band` 从 1 开始，用来选择多波段文件里的波段。两幅输入必须已经在同一网格上，工具不会偷偷重投影。

NDWI、EVI、SAVI 分别是 `compute_ndwi`、`compute_evi`、`compute_savi`，整数影像同样要先确认辐射定标。

## 配置模型

复制 `.env.example` 为 `.env`。`.env` 已被 git 忽略。

```bash
cp .env.example .env
set -a
source .env
set +a
```

| 变量 | 作用 |
| --- | --- |
| `MODEL` | Pydantic AI 的模型标识，例如 `openai:gpt-4.1` |
| `OPENAI_API_KEY` | 使用 `openai:` 模型时的密钥。Pydantic AI 会自行读取 |

没有这些变量时，不能向模型发请求。栅格工具不读取它们。

## 运行智能体

列出已注册工具，不请求模型：

```bash
rs-agent --tools
python examples/run_agent.py
```

单次提问：

```bash
rs-agent "请对 red.tif 和 nir.tif 计算 NDVI，结果写到 ndvi.tif"
```

简易交互模式（空行忽略，输入 `exit` 或 `quit` 退出）：

```bash
rs-agent
```

也可以：

```bash
python -m rs_agent.cli --tools
python examples/run_agent.py --run "请调用已注册工具，对 red.tif 和 nir.tif 计算 NDVI 并写到 ndvi.tif"
```

`examples/run_agent.py` 默认只构造智能体并打印工具名。加上 `--run` 才会请求模型，因此需要 `MODEL` 和对应密钥。

智能体被要求：做栅格或地理空间计算时必须调用已注册工具；工具按文件路径读写，不使用 scene_id；整数影像算指数前必须确认辐射定标；工具失败时如实说明，不要编造栅格结果。

## 工具怎么按文件调用

工具都是普通 Python 函数，定义在 `src/rs_agent/tools/`。这些模块不导入 `Agent`，也不导入 `pydantic_ai`，所以可以单独测试。智能体在 `src/rs_agent/agent.py` 里用 `tools=[...]` 注册它们。

常用文件工具：

| 工具 | 作用 |
| --- | --- |
| `radiometric_calibration` | `DN * gain + offset`，写出 float32，NoData 为 -9999 |
| `compute_ndvi` / `compute_ndwi` / `compute_evi` / `compute_savi` | 读波段、计算指数、写出带地理参考的 float32 |
| `band_math` | 对多波段文件求表达式，`B1` 是第 1 波段 |
| `kmeans_classify` / `isodata_classify` | 多波段聚类，类别从 1 开始，无效像元为 0 |
| `mlc_train` / `mlc_predict` | 最大似然。样本 JSON 含 `class_id` 和 `features` |
| `svm_train` / `svm_predict_raster` | OpenCV C_SVC。样本 JSON 含 `rows` 和 `labels` |
| `mosaic_rasters` / `feather_rasters` | 同一网格上镶嵌或按距离羽化 |
| `clip_raster` / `select_raster_bands` | 像元窗口裁剪、按波段号重排 |
| `raster_stats` / `raster_percentile` / `raster_histogram` | 统计，不写栅格 |
| `run_sixs` / `run_sixs_landsat8` | 只返回 xa、xb、xc |
| `apply_landsat8_atmosphere` / `apply_reflectance_atmosphere` | 把已有 6S 系数套到整幅栅格 |
| `atmospheric_landsat8_scene` | 读 DN、跑 Landsat-8 6S、写出反射率。不解析 MTL |

完整名单用 `rs-agent --tools` 或 `list_algorithms()` 查看。`list_algorithms()` 还会给出每项在桌面工程里的来源，以及它是 ready 还是 external。

算法按像元在 Python 里循环，是为了保持和桌面程序一致的舍入。大影像会比较慢，这是当前实现的限制。

## 已接入的算法

下面 31 项在 `rs_algorithms` 里是 ready。本仓库都能调用；需要栅格的项走「读文件 → 计算 → 写文件」。

| 名称 | 工具 |
| --- | --- |
| ndvi、ndwi、evi、savi | `compute_ndvi`、`compute_ndwi`、`compute_evi`、`compute_savi` |
| radiometric_calibration | `radiometric_calibration` |
| band_math | `band_math` |
| mlc_train、mlc_predict | `mlc_train`、`mlc_train_from_labels`、`mlc_predict` |
| kmeans、isodata | `kmeans_classify`、`isodata_classify` |
| majority_filter、remove_small_patches | 同名文件工具 |
| accuracy | `evaluate_accuracy_rasters`、`evaluate_accuracy_pairs` |
| mosaic、feather | `mosaic_rasters`、`feather_rasters` |
| clip、select_bands | `clip_raster`、`select_raster_bands` |
| stats、percentile、histogram | `raster_stats`、`raster_percentile`、`raster_histogram` |
| color_stretch | `color_stretch` |
| svm_standardize、svm_train | `svm_standardize`、`svm_train`，预测用 `svm_predict_raster` |
| atmospheric_landsat8_apply、atmospheric_reflectance_apply | `apply_landsat8_atmosphere`、`apply_reflectance_atmosphere` |
| sixs、sixs_landsat8 | `run_sixs`、`run_sixs_landsat8` |
| rpc_translation、rpc_apply | `rpc_fit_translation`、`rpc_apply_bias` |
| point_in_polygon、landsat_band_role | 同名工具 |

`atmospheric_landsat8_scene` 仍保留，用来在已经知道增益、偏置和太阳几何时校正单个波段。

## 整景大气校正、正射和自动配准

这些入口按文件或目录调用，并已经注册为智能体工具。

```text
对 /data/LC08_xxx 目录做 Landsat-8 大气校正，结果写到 /data/out
对 /data/S2_tile 和 /data/MTD.xml 做 Sentinel-2 大气校正，结果写到 /data/s2_out
用 /data/GF1.tiff 和 /data/GF1.xml 做高分大气校正
用 input.tif、dem.tif 和参考 ref.tif 做正射并自动配准，输出 ortho.tif
```

对应函数是 `atmospheric_correction_landsat8`、`atmospheric_correction_sentinel2`、`atmospheric_correction_gf`、`orthorectify` 和 `orthorectify_and_register`。

Landsat-8 会找 `MTL.txt` 和 `_B1.TIF` 到 `_B7.TIF`。太阳天顶角是 90 减太阳高度角，大气模式由纬度和月份决定。气溶胶光学厚度默认 0.14497，平均高程默认 0.496，没有另做反演。输出 `BandN_SR.tif` 和 `Landsat8_SR_Stacked.tif`，int16，NoData 为 -9999。

哨兵-2 在 `IMG_DATA` 中查找 B02、B03、B04、B05、B06、B07、B08、B8A、B11、B12。光谱响应用源码里的 S2A 表，表观反射率是 DN/10000。输出各波段和 `Sentinel2_SR_Stacked.tif`。

高分默认使用仓库里的 `RadiometricCorrectionParameter.json`，也可以传入别的配置。未指定输出时写 `{stem}_corrected.tiff`。像元先除以 10000 再套 6S 系数。XML 和 JSON 里的增益会被读出，但桌面写像元时没有使用它们，这里也没有使用。

`orthorectify` 用 RPC 和 DEM 正射。参考影像只提供坐标系和分辨率。重采样可以是 nearest、bilinear、cubic。`dem_height_datum` 为 ellipsoidal 时不做垂直基准改正，为 orthometric 时请求 GDAL 做垂直基准转换。`remove_black_edge` 与桌面一样仍是空接口，传入 True 也不会裁黑边。

`match_reference_image` 的默认参数与 AutomaticMatchingOptions 一致。`refine_with_gcps` 支持平移、相似和仿射。CSV 表头是 `id,name,role,ortho_pixel,ortho_line,reference_pixel,reference_line,score`。默认只改正 GeoTransform，不第二次重采样。

和桌面仍有这些差别：没有图形界面；6S 只捆绑 Linux x86_64；黑边裁剪没有实现；没有外部人工检查点时，自动配准的独立点误差只作内部质量控制。正射和匹配通过 rasterio、GDAL 和 OpenCV 完成，不链接桌面程序。

## 暂未接入

当前没有仍标成 external 的算法。上面写明的空接口和未使用的增益，不是用另一套重采样假装已经对齐。

## 6S 平台限制

`src/rs_algorithms/vendor/sixs/linux-x86_64/sixs` 是 Linux x86_64 的 6SV 1.1 可执行文件。同目录的 `lib/libgfortran.so.5` 只在启动这个程序时通过 `LD_LIBRARY_PATH` 注入，不替换系统库。许可证在 `vendor/sixs/linux-x86_64/licenses/`。

在 Linux x86_64 上，`run_sixs`、`run_sixs_landsat8`、`atmospheric_landsat8_scene` 以及 Landsat-8、哨兵-2、高分整景校正会自动使用这份程序。其他系统会提示找不到 6S：需要自行编译 [6SV](https://github.com/robintw/6S)，或把 `sixsV1.1` 放到 `PATH`，也可以把可执行文件路径传给 `executable`。

包内的 `vendor/sixs/examples/Example_In_1.txt` 是 6S 示例输入，用来核对 xa、xb、xc。

## 测试

```bash
pytest
```

测试不调用大模型，也不需要接口密钥。它们会运行抽出的 `rs_algorithms` 原有用例，并检查 GeoTIFF 读写、指数、辐射定标和工具注册。当前环境如果是 Linux x86_64，还会实际运行捆绑的 6S。

## 代码在哪里

- `src/rs_algorithms/`：抽出的数组算法，不读文件、不启动 GeoDa
- `src/rs_agent/io/`：rasterio 读写适配
- `src/rs_agent/tools/`：给人和智能体调用的普通函数
- `src/rs_agent/agent.py`：把这些函数注册为 Pydantic AI 工具
