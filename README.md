# rs-agent

遥感算法和 Pydantic AI 智能体在同一个仓库里。安装本仓库的依赖后，就可以按文件路径读取 GeoTIFF、调用算法并写出带地理参考和 NoData 的结果。

运行时不需要 openrs、GeoDa 桌面程序、Windows 命令行 `geoda_index_cli.exe`，也不需要本机还留着原来的桌面工程。算法来自 2026-12-01 从桌面 C++ 遥感模块抽出的 `rs_algorithms`，只做数组计算。栅格读写由本仓库的 rasterio 适配层完成。

## 环境

- Python 3.11 或更高版本
- 运行依赖固定为 `pydantic-ai==2.77.0`、`numpy==2.5.5`、`rasterio==1.5.2`、`opencv-python-headless==4.14.0.94`、`torch==2.15.0`
- 测试依赖为 `pytest==8.4.2`
- 桌面工作站依赖为可选的 `PySide6==6.8.3`，只在安装 `desktop` extra 时引入
- 高分耕地提取（HRCFR）在 CPU 上推理；PyTorch 请优先使用官方 CPU 轮子：
  `pip install torch==2.15.0 --index-url https://download.pytorch.org/whl/cpu`

不使用 Pydantic AI Gateway、Logfire 或 pydantic-ai-harness。模型标识和接口密钥只从环境变量读取。没有密钥时，仍然可以做栅格计算、列出工具和运行测试。

捆绑的 6SV 可执行文件只适用于 Linux x86_64。详见下文「旧版 6S 资源」。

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

## 桌面影像工作站（覆盖到第四阶段）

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

第四阶段桌面工作站提供：

- 新建/打开任务，任务文件夹固定包含 `input/`、`results/`、`reports/`、`conversations/`；
- 打开本地 GeoTIFF 并登记为输入图层；原文件只读，不会被覆盖；
- 查看图层列表、真实元数据、快视图、比例尺、总览和状态栏；
- 按文件实际波段切换灰度、真彩色、假彩色或自定义波段；
- 线性分位拉伸（默认 2–98%）；导出当前快视图为新的 GeoTIFF，并登记为结果图层；
- 算法登记表（`src/rs_agent/desktop/algorithm_registry.py`）只描述 NDVI、NDWI、EVI、SAVI：专业中文名称、输入角色、网格要求、定标要求、结果类型和复用的指数工具；
- 「处理 → 计算指数 / NDVI…」覆盖 NDVI、NDWI、EVI、SAVI：
  - NDVI 继续使用 Phase 3 的 `NdviWizard`、`NdviJob`、`NdviRunResult` 与 `execute_ndvi_job` 公开路径，不重写主路径；
  - NDWI、EVI、SAVI 复用同一套「角色绑定 → 只读网格预检 → 显式对齐 → 定标引导 → 调用已有工具 → 写结果」流程；
  - 两个单波段 tif 或一个多波段文件都可以；文件名、图层角色和波段描述用于预填，用户选择优先；
  - 桌面向导在网格不一致时先显示差异，并询问把其它输入重采样到哪个参考角色网格，或先检查文件并中止；工具/Service 的指数路径在同一 CRS 下默认重采样到更高分辨率参考波段并在结果里写明，不同 CRS 仍停问；不会修改 `assert_same_grid` 的硬错误语义，也不会自动重投影；
  - 整数 DN 会先引导辐射定标：调用已有 `radiometric_calibration` 写出 float32 新文件，再计算指数；高级选项可直接确认 `scale/offset`，参数会写入「这次用了什么」与任务 `reports/`；
  - 指数结果写入任务 `results/`，文件名唯一，并登记为 `result` 角色图层；
- 正射、配准、大气校正、波段运算、裁剪、镶嵌、统计、分类、彩色拉伸等旧算法已从登记表、Qt 入口、桌面壳和 `src/rs_algorithms` 中移除；它们依赖的指数定标、元数据读取和显示色带仍保留；
- 「处理 → 生成报告…」把 Markdown 任务报告写入当前任务 `reports/`，唯一文件名不覆盖历史报告；报告记录角色、文件与波段、网格是否一致或如何对齐、定标参数、输出路径与最近一次运行摘要。没有最近运行时，也会根据当前任务图层和元数据生成可读报告。报告可在内嵌预览中查看，也可用本机默认应用打开；
- 工具栏「对比」保留左右分屏，并增加滑动对比：分割线可左右拖动，一侧显示结果、一侧显示来源；两种模式只使用已生成的快视图，不为对比整幅读取；
- 在右侧「对话」中让助手调用已注册工具，请求在后台 `QThread` 中执行，长回复不冻结界面；
- 同一任务可有多段对话，消息以 JSON 写入任务文件夹的 `conversations/`，可在「历史」回看；
- 右侧对话区默认加宽且分割条可拖；在输入框键入 `@` 会列出任务文件，选入的 `@文件名` 随本轮上下文发送，不需要把所有图层都手动写成提示；
- 发送时把当前任务文件的路径、显示名、角色和基础元数据注入对话上下文，并列出可用工具目录；不再在侧栏堆叠大段能力说明；
- 新建任务时会额外扫描用户选定文件夹根这一层以及其中的 `input/`、`results/`，把已有 GeoTIFF 按原路径登记为图层（不复制、不移动，也不扫描同工作区里的其它任务子目录）；打开任务时会扫描任务自己的 `input/` 与 `results/`，两者都按绝对路径去重；
- 图层卡片右键菜单和「更多」菜单都提供「从列表移除（不删除文件）」；移除只改 `layers.json` 与界面，不会删除源文件或处理结果。

模型配置是可选的：

- 没有 `MODEL` 时窗口仍能启动，打开影像、建任务、运行 NDVI/NDWI/EVI/SAVI、生成并打开报告、预览、元数据和导出都可用；右侧对话输入和发送按钮禁用，并显示简体中文原因。
- 配置 `MODEL` 后，右侧对话可用，回复在后台线程生成。界面和日志只显示「已配置 / 未配置」，不会展示密钥值。
- 「设置 → 模型配置…」可一次填写模型标识、接口地址与密钥，并选择是否使用系统代理；保存会增量更新项目本地 `.env`，保留其它行与注释，已保存密钥留空时保持不变。
- 系统代理默认关闭；如果手动启用，`socks://` 会改写为同主机同端口的 `http://`，避免 httpx 报「Unknown scheme for proxy URL」。代理、超时、连接失败和认证失败都会显示简体中文说明。
- 桌面入口会在真正创建窗口前读取当前工作目录或项目根目录的 `.env`，只补充尚未设置的环境变量；`MainWindow` 自身不会读取仓库根目录的 `.env`，因此测试可用 `monkeypatch` 稳定控制 `MODEL`。
- 桌面入口在创建 `QApplication` 前检测 fcitx5/fcitx/ibus 并设置默认 `QT_IM_MODULE`；本机只有 fcitx5 插件时会把无效的旧名 `fcitx` 修正为 `fcitx5`，并为系统插件补一条只包含 `platforminputcontexts` 的受限 Qt 插件搜索路径，不覆盖用户已导出且可用的值；无边框窗口和对话输入框启用输入法事件，中文预编辑可用。

对话历史位于 `<任务目录>/conversations/index.json` 与 `<任务目录>/conversations/<会话标识>.json`。索引记录会话标题、时间和消息数，会话文件保存用户与助手的纯文本消息；写入采用先写临时文件再替换的方式。对话只使用任务中已登记图层的绝对路径，不会复制或覆盖 `input/` 里的原图。草稿未说话时标题为「新对话」；首句用户话落盘后，会优先用已配置模型按这句话生成约 16 个字以内的标题并替换「对话 N」，模型不可用或失败时退回首句截短标题，后续轮次不再覆盖。

指数定标、对齐和整幅计算都在独立 `QThread` 中运行，GUI 主线程只做文件头预检和界面状态更新。现有工具没有像元级进度回调，因此进度只显示开始、进行中、完成或失败，不假装支持精确百分比或强制中断。仓库目前没有附带样例栅格，因此空状态里的「样例」按钮保持禁用，请打开本地 GeoTIFF。

旧版曾捆绑 6SV 可执行文件；当前产品不再提供大气校正入口，捆绑文件只作为历史资源保留，不会被指数计算调用。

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

浮点反射率省略这两个参数即可。`red_band`、`nir_band` 从 1 开始，用来选择多波段文件里的波段。整数 DN 使用 `scale=1, offset=0` 不会被当作反射率。

NDWI、EVI、SAVI 分别是 `compute_ndwi`、`compute_evi`、`compute_savi`，整数影像同样要先确认辐射定标。

这些工具现在是 `IndexService` 的薄封装。同一 CRS 下网格不一致时，指数路径会重采样到更高分辨率参考波段，并在结果标签和返回记录里写明参考波段与方法；不同 CRS 会停问，不会偷偷重投影。`io.raster.assert_same_grid` 仍保持原来的硬错误语义，其它算法不受影响。

### IndexService

需要直接处理元数据、分块或结构化停问时，可以调用服务层：

```python
from rs_agent.services.indices import BandInput, IndexService, SceneMetadata

service = IndexService()
result = service.compute(
    "ndvi",
    {
        "red": BandInput("red", "B04.jp2", metadata_band=4),
        "nir": BandInput("nir", "B08.jp2", metadata_band=8),
    },
    roles_confirmed=True,
    metadata=SceneMetadata(product="sentinel2_l2a", sentinel_xml="MTD_MSIL2A.xml"),
)
```

- 输出默认 Float32、NoData `-9999`；不传 `output_path` 时写到当前目录 `results/` 下的唯一新文件，输出路径与任一输入相同会被拒绝。
- EVI 默认 `G=2.5, C1=6, C2=7.5, L=1`；SAVI 默认 `L=0.5`；NDWI 仍是 McFeeters `(Green - NIR) / (Green + NIR)`，B8 只是常用近红外建议，角色必须由调用方确认。
- 哨兵读取 `QUANTIFICATION_VALUE` 与分波段 `BOA_ADD_OFFSET`，按 `(DN + offset) / quantification` 还原反射率；Landsat Collection 2 SR 复用 `GAIN=0.0000275`、`OFFSET=-0.2`；也读取 GeoTIFF 的 scales/offsets。
- 波段角色未确认、EVI 缺蓝光、不同 CRS、整数 DN 缺少系数、哨兵旧产品缺 `BOA_ADD_OFFSET`、XML 与 GeoTIFF 系数冲突、Landsat C1/非 SR 等情况返回结构化 `NeedsInput`，不会自行写死。
- 像元按窗口分块读取、调用现有逐像元 `calc_*` 内核、再分块写回；不会把整幅影像压成一份 Python list。可用 `max_pixels` 设置体积上限，超限停问。
- 首版没有 SCL/QA 输入，结果记录和 GeoTIFF 标签都会写明「未做云掩膜」。
- `prepare_band` 的 `[0,1]` 裁剪和 EVI 的 `[-1,1]` 限制保持现状，本切片没有修改。

## 高分耕地提取（HRCFR）

算法包在 `src/rs_algorithms/hrcfr/`，只保留推理代码和权重 `weights/Cropland67.pth`；运行时按包自身位置找权重，不依赖启动目录或仓库外的原始算法目录。它用 rasterio 读影像、CPU 跑 PyTorch，输入取前 4 个波段，归一化、滑窗、多尺度和 argmax 保持原脚本行为。

权重约 282 MB，超过各代码托管平台 100 MB 的普通文件上限，因此以 **Git LFS** 存储。克隆或拉取本仓库前请先安装 [git-lfs](https://git-lfs.com)（`git lfs install`），否则拿到的只是一个 134 字节的指针文件，高分耕地提取会在加载权重时报错；装好 git-lfs 后在仓库内执行 `git lfs pull` 即可得到真实权重。

```python
from rs_algorithms.hrcfr import extract_cropland

result = extract_cropland("输入影像.tif", "results")
print(result.classification_path)  # 单波段 uint8，像元值 0/1/2
print(result.preview_path)         # 0 黑、1 绿、2 棕的三色预览图
```

- 输入少于 4 个波段会抛出中文 `ValueError`，不会用错误波段硬算。
- 输入有 CRS 时复制 CRS 与仿射变换；输入没有地理参考时不写伪造的 CRS 或 GeoTransform。
- 三色预览用 OpenCV 按 RGB→BGR 写出 JPEG；不做任何色带拉伸，也不做形态学后处理。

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
| `compute_ndvi` / `compute_ndwi` / `compute_evi` / `compute_savi` | IndexService 薄封装：反射率定标、分块读写、写出带地理参考的 float32 |
| `radiometric_calibration` | `DN * gain + offset`，写出 float32，NoData 为 -9999；供整数 DN 指数计算前定标 |
| `point_in_polygon` / `landsat_band_role` | 纯计算辅助函数 |
| `list_algorithms` | 列出保留的四个指数内核 |

完整名单用 `rs-agent --tools` 或 `list_algorithms()` 查看。

算法按像元在 Python 里循环，是为了保持和桌面程序一致的舍入。大影像会比较慢，这是当前实现的限制。

## 已接入的算法

下面 4 项在 `rs_algorithms` 里是 ready，对应桌面端遥感菜单的 NDVI、NDWI、EVI、SAVI。

| 名称 | 工具 |
| --- | --- |
| ndvi、ndwi、evi、savi | `compute_ndvi`、`compute_ndwi`、`compute_evi`、`compute_savi` |

指数核的逐像元规则与 `BuildTools/RemoteSensing/RSIndexCalculator.cpp` 对齐：先掩掉输入 NoData 再做 `value*scale+offset`；定标后反射率截到 `[0,1]`；NDVI/NDWI/SAVI 分母绝对值小于 `1e-10`、EVI 分母绝对值小于 `0.05` 时输出 NoData；EVI 结果截到 `[-1,1]`；输出 NoData 为 `-9999`。源影像未声明 NoData 且参与计算的各角色都为 0 时，结果也写 NoData `-9999`（EVI、SAVI 与 NDVI 一致），只有部分波段为 0 的像元仍按公式计算。红光和近红外可以来自两个分开的单波段文件。

## 旧版 6S 资源

`src/rs_algorithms/vendor/sixs/linux-x86_64/` 仍保存旧版 6SV 1.1 可执行文件与许可证，但当前产品不再提供大气校正入口，指数计算不会运行它。需要 6S 的用户请直接使用独立工具或自行编译 [6SV](https://github.com/robintw/6S)。

## 测试

```bash
pytest
```

测试不调用真实大模型，也不需要接口密钥。它们会运行保留的 `rs_algorithms` 指数内核用例，并检查 GeoTIFF 读写、指数、辐射定标和工具注册。桌面测试会在 `QT_QPA_PLATFORM=offscreen` 下构造窗口，因此需要先安装 `.[dev,desktop]`；指数主路径测试用 `tests/raster_factory.py` 在临时目录生成同网格/异网格、多波段、整数和浮点夹具，检查角色绑定、网格预检、对齐侧车、定标引导、结果路径与 worker。对话 worker 使用 `pydantic_ai.models.test.TestModel`，不会发起网络请求。

## 代码在哪里

- `src/rs_algorithms/`：抽出的数组算法，不读文件、不启动 GeoDa
- `src/rs_agent/io/`：rasterio 读写适配
- `src/rs_agent/tools/`：给人和智能体调用的普通函数
- `src/rs_agent/desktop/`：桌面任务、图层、元数据、快视图、算法登记、报告与 PySide6 窗口
  - `algorithm_registry.py`：四个指数算法的标识、中文能力、输入角色、网格/定标要求与工具映射
  - `algorithm_workflow.py`：NDWI/EVI/SAVI 的桌面纯逻辑；旧整景流程只保留明确报错
  - `algorithm_worker.py`：在 QThread 中执行通用算法
  - `algorithm_dialog.py`：按登记表启动的指数向导
  - `reporting.py`：任务 Markdown 报告生成
  - `report_dialog.py`：报告内嵌预览与默认应用打开
  - `grid_preflight.py`：只读文件头的网格比较
  - `alignment.py`：用户确认后的重采样与侧车记录
  - `ndvi_workflow.py`：NDVI 角色推断、定标校验、结果写入与运行记录
  - `compute_worker.py`：在 QThread 中执行 NDVI 定标、对齐和计算
- `src/rs_agent/agent.py`：把这些函数注册为 Pydantic AI 工具

## 新桌面壳（实验）

仓库里新增了独立的 Electron 桌面壳 `desktop-shell/`，用「温润留白」主界面展示开算前方案与算完结果两个静态状态。它的本地 sidecar 提供健康检查、打开检查、经 `IndexService` 计算四指数、真实预览接口、高分耕地提取接口和 `POST /agent/chat` 对话代理；从菜单或拖放打开真实栅格后，画布会显示 sidecar 生成的快视图，打开流程不会自动开算。「文件 → 新建任务…」直接选择任意文件夹，选中的文件夹就是任务目录：sidecar 就地补齐任务子目录、登记其中已有影像，对话和结果都写在这里，不复制原件，也不在应用工作区另建镜像；已有 `task.json` 时直接打开；「打开任务…」只打开已有任务文件夹，普通文件夹会提示不是任务，不再导入。显示快视图写在当前任务 `previews/`，正式结果仍在 `results/`。打开后用「看看植被情况」「看看水体」、作曲框里的 EVI / SAVI 写法，或「帮我计算指数」「算指数」这类泛指数说法，都会先出方案卡；泛指数说法不预选指数，由用户在 NDVI、NDWI、EVI、SAVI 中自己选。只有用户确认后才经 `POST /index/compute` 在本地真算，结果卡和画布使用这次输出。说出「提取耕地」「高分耕地提取」或「HRCFR」时先出专用方案卡；用户点「按高分耕地提取开算」后，sidecar 经 `POST /hrcfr/compute` 调用 `src/rs_algorithms/hrcfr/` 做 CPU 推理，把单波段分类 GeoTIFF（0/1/2）和三色预览图写入当前任务 `results/`，不在指数下拉里出现，也不套指数色带。关键词方案卡始终先于大模型；其它自然语言在有 `MODEL` 时经 sidecar 发给 OpenAI 兼容接口，像素留在本地处理，但文件路径与元数据会进入对话上下文。助手回复按安全 Markdown 子集渲染（段落、`-` / `1.` 列表、`**粗体**`、`` `行内代码` ``）；整句问「你能做什么」「你是谁」「介绍一下你自己」时直接返回固定中文能力说明，不调用模型。左栏可在同一任务下切换多段真历史，`@` 可引用当前任务真实文件。任务行也有删除 `×`：用户自选文件夹形成的任务只取消登记（移除应用写入的 `task.json` / `layers.json`，保留原影像和结果），只有应用工作区内自建的任务目录才连同目录删除。评审示意态仍明确标注「不是真实结果」。它不替换上面的 PySide6 桌面入口。

```bash
cd desktop-shell
npm install
npm start
```

切到算完结果：`npm run start:result`，或启动后在「视图」菜单切换。完整说明、状态切换方式和冒烟测试命令见 [`desktop-shell/README.md`](desktop-shell/README.md)。
