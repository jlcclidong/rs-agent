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

`atmospheric_landsat8` 在原清单里是 external，原因是整景读写还在桌面程序里。本仓库用 rasterio 补上了读写：`atmospheric_landsat8_scene` 调用包内 Landsat-8 光谱响应和像元公式。它不解析 MTL，太阳几何、增益和偏置要由调用方传入。

## 暂未接入的 external 项

这些项没有做成可用工具，调用 `rs_algorithms.call` 仍会抛出 `AlgorithmUnavailable`。

| 名称 | 原因 |
| --- | --- |
| atmospheric_sentinel2 | 整景流程需要哨兵光谱响应和元数据来生成 6S 输入，这些表没有在抽出的包里。像元公式可以用 `apply_reflectance_atmosphere`，已有的 6S 输入文本可以用 `run_sixs` |
| atmospheric_gf | 高分光谱响应来自桌面程序的外部配置，包内没有这份配置。系数算好之后，同样只用 `apply_reflectance_atmosphere` |
| ortho_correction | 桌面正射使用 GDAL 的 RPC/DEM 重采样，并可叠加参考影像匹配。几何模型和匹配参数都在桌面工程里，这里没有可对照的样例，不能把另一种重采样说成已经接上 |
| rpc_refinement | 相似变换和仿射变换调用 OpenCV RANSAC，抽出的包只实现了平移。平移用 `rpc_fit_translation` 和 `rpc_apply_bias` |
| reference_matching | 特征检测和 RANSAC 在 `ReferenceImageMatcher` 里，依赖桌面程序使用的 OpenCV 流程，包内没有这份实现 |

## 6S 平台限制

`src/rs_algorithms/vendor/sixs/linux-x86_64/sixs` 是 Linux x86_64 的 6SV 1.1 可执行文件。同目录的 `lib/libgfortran.so.5` 只在启动这个程序时通过 `LD_LIBRARY_PATH` 注入，不替换系统库。许可证在 `vendor/sixs/linux-x86_64/licenses/`。

在 Linux x86_64 上，`run_sixs`、`run_sixs_landsat8` 和 `atmospheric_landsat8_scene` 会自动使用这份程序。其他系统会提示找不到 6S：需要自行编译 [6SV](https://github.com/robintw/6S)，或把 `sixsV1.1` 放到 `PATH`，也可以把可执行文件路径传给 `executable`。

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
