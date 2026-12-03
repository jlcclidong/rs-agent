# rs-agent

遥感算法和 Pydantic AI 智能体在同一个仓库里。安装本仓库的依赖后，就可以按文件路径读取 GeoTIFF、调用算法并写出带地理参考和 NoData 的结果。

运行时不需要 openrs、GeoDa 桌面程序、Windows 命令行 `geoda_index_cli.exe`，也不需要本机还留着原来的桌面工程。算法来自 2026-12-01 从桌面 C++ 遥感模块抽出的 `rs_algorithms`，只做数组计算。栅格读写由本仓库的 rasterio 适配层完成。

## 环境

- Python 3.11 或更高版本
- 运行依赖固定为 `pydantic-ai==2.77.0`、`numpy==2.5.5`、`rasterio==1.5.2`、`opencv-python-headless==4.14.0.94`
- 测试依赖为 `pytest==8.4.2`
- 桌面工作站依赖为可选的 `PySide6==6.8.3`，只在安装 `desktop` extra 时引入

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

## 桌面影像工作站（第三阶段）

桌面壳是同一个 `rs-agent` 包里的可选组件，安装时不会让纯命令行环境强依赖 Qt：

```bash
pip install -e ".[desktop]"
# 需要同时跑测试时：
pip install -e ".[dev,desktop]"
```

启动窗口：

```bash
rs-agent-desktop
# 或者：
python -m rs_agent.desktop
# 启动时直接打开一幅 GeoTIFF：
rs-agent-desktop /data/影像.tif
```

无显示器环境可做离屏启动冒烟：

```bash
QT_QPA_PLATFORM=offscreen rs-agent-desktop --smoke-test
QT_QPA_PLATFORM=offscreen python -m rs_agent.desktop --smoke-test
```

`--smoke-test` 会创建窗口、处理一次事件后正常退出，返回码为 0。`--help` 只打印用法，不要求图形环境。

第三阶段提供：

- 新建/打开任务，任务文件夹固定包含 `input/`、`results/`、`reports/`、`conversations/`；
- 打开本地 GeoTIFF 并登记为输入图层；原文件只读，不会被覆盖；
- 查看图层列表、真实元数据、快视图、比例尺、总览和状态栏；
- 按文件实际波段切换灰度、真彩色、假彩色或自定义波段；
- 线性分位拉伸（默认 2–98%）；
- 导出当前快视图为新的 GeoTIFF，并登记为结果图层；
- 在「处理 → 计算指数 / NDVI…」中完成 NDVI 主路径：
  - 两个单波段 tif 或一个多波段文件都可以，红光/近红外既可以来自不同图层，也可以来自同一文件的不同波段；
  - 文件芯片支持为每个已挂文件指定红光、近红外等角色；文件名、图层角色和波段描述会用于预填，但用户选择优先；
  - 只读文件头做网格预检；网格不一致时显示差异，并询问把红光还是近红外重采样到对方网格，或先检查文件并中止；
  - 用户确认后由后台线程写出新的对齐文件到任务 `results/`，侧车 JSON 记录来源路径、波段、方向和重采样方法，源文件不覆盖；
  - 整数 DN 会先引导辐射定标：调用已有 `radiometric_calibration` 写出 float32 新文件，再计算 NDVI；高级选项可直接确认 `scale/offset`，参数会写入「这次用了什么」与任务 `reports/`；
  - NDVI 结果写入任务 `results/`，文件名唯一，并登记为 `result` 角色图层；
  - 工具栏「对比」可用结果与来源分屏对照；右侧「这次用了什么」可展开查看角色、网格、定标参数与输出路径；
- 在右侧「对话」中让助手调用已注册工具，请求在后台 `QThread` 中执行，长回复不冻结界面；
- 同一任务可有多段对话，消息以 JSON 写入任务文件夹的 `conversations/`，可在「履历」回看；
- 发送时把当前任务已挂文件的路径、显示名、角色和基础元数据注入对话上下文，并列出可用工具目录。

模型配置是可选的：

- 没有 `MODEL` 时窗口仍能启动，NDVI 主路径、打开影像、任务、预览、元数据和导出都可用；右侧对话输入和发送按钮禁用，并显示简体中文原因。
- 配置 `MODEL` 后，右侧对话可用，回复在后台线程生成。界面和日志只显示「已配置 / 未配置」，不会展示密钥值。
- 桌面入口会在真正创建窗口前读取当前工作目录或项目根目录的 `.env`，只补充尚未设置的环境变量；`MainWindow` 自身不会读取仓库根目录的 `.env`，因此测试可用 `monkeypatch` 稳定控制 `MODEL`。

对话历史位于 `<任务目录>/conversations/index.json` 与 `<任务目录>/conversations/<会话标识>.json`。索引记录会话标题、时间和消息数，会话文件保存用户与助手的纯文本消息；写入采用先写临时文件再替换的方式。对话只使用任务中已登记图层的绝对路径，不会复制或覆盖 `input/` 里的原图。

NDVI 的定标、对齐和整幅计算都在独立 `QThread` 中运行，GUI 主线程只做文件头预检和界面状态更新。现有工具没有像元级进度回调，因此进度只显示开始、进行中、完成或失败，不假装支持精确百分比或强制中断。仓库目前没有附带样例栅格，因此空状态里的「样例」按钮保持禁用，请打开本地 GeoTIFF。

桌面字体优先使用 Noto Sans CJK SC，并回退到 Noto Sans、Segoe UI、微软雅黑等本机字体；字体缺失时使用 Qt 默认字体。窗口支持 Linux 与 Windows，在无显示器测试中使用 Qt 的 `offscreen` 平台插件。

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

桌面入口会自动读取当前工作目录或项目根目录的 `.env`，只补充尚未存在的变量；命令行用法仍可按上面的方式手动加载。界面只显示模型「已配置 / 未配置」，不会显示任何密钥值。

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

测试不调用真实大模型，也不需要接口密钥。它们会运行抽出的 `rs_algorithms` 原有用例，并检查 GeoTIFF 读写、指数、辐射定标和工具注册。桌面测试会在 `QT_QPA_PLATFORM=offscreen` 下构造窗口，因此需要先安装 `.[dev,desktop]`；NDVI 主路径测试用 `tests/raster_factory.py` 在临时目录生成同网格/异网格、多波段、整数和浮点夹具，检查角色绑定、网格预检、对齐侧车、定标引导、结果路径与 worker；对话 worker 使用 `pydantic_ai.models.test.TestModel`，不会发起网络请求。当前环境如果是 Linux x86_64，还会实际运行捆绑的 6S。

## 代码在哪里

- `src/rs_algorithms/`：抽出的数组算法，不读文件、不启动 GeoDa
- `src/rs_agent/io/`：rasterio 读写适配
- `src/rs_agent/tools/`：给人和智能体调用的普通函数
- `src/rs_agent/desktop/`：桌面任务、图层、元数据、快视图、NDVI 主路径与 PySide6 窗口
  - `grid_preflight.py`：只读文件头的网格比较
  - `alignment.py`：用户确认后的重采样与侧车记录
  - `ndvi_workflow.py`：角色推断、定标校验、结果写入与运行记录
  - `compute_worker.py`：在 QThread 中执行定标、对齐和 NDVI
- `src/rs_agent/agent.py`：把这些函数注册为 Pydantic AI 工具
