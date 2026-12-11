# rs-agent

可独立安装的遥感智能体：NDVI / NDWI / EVI / SAVI 指数计算、高分耕地提取（HRCFR）、任务管理与对话助手。算法按 GeoTIFF 文件路径读写，输出带地理参考和 NoData 的新文件，不覆盖源影像；提供命令行、PySide6 桌面工作站和 Electron 桌面壳三种入口。

## 环境

- Python 3.11 或更高版本；运行依赖版本在 `pyproject.toml` 中精确锁定。
- PyTorch 建议使用官方 CPU 轮子：`pip install torch==2.15.0 --index-url https://download.pytorch.org/whl/cpu`
- Electron 桌面壳需要 Node.js 22.12 或更高版本。
- 克隆前请先安装 [git-lfs](https://git-lfs.com)：高分耕地权重约 282 MB，经 Git LFS 存储。未装 git-lfs 时克隆只会得到一个指针文件；装好后执行 `git lfs pull` 即可取得真实权重。

## 安装

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"           # dev 额外安装 pytest
pip install -e ".[dev,desktop]"   # 需要 PySide6 桌面工作站时
```

## 快速开始

```bash
# 不需要模型和密钥：在临时目录做定标 + NDVI 演示
python examples/run_raster_tools.py

# 列出已注册工具
rs-agent --tools

# 单次提问（需要 MODEL，见「配置模型」）
rs-agent "对 red.tif 和 nir.tif 计算 NDVI，结果写到 ndvi.tif"

# PySide6 桌面工作站
rs-agent-desktop                 # 或 python -m rs_agent.desktop
rs-agent-desktop /data/影像.tif   # 启动并直接打开一幅 GeoTIFF
```

`rs-agent` 不带参数时进入简易交互模式，输入 `exit` 或 `quit` 退出。`examples/run_agent.py` 默认只构造智能体并列出工具，加 `--run` 才请求模型。

## 指数计算（NDVI / NDWI / EVI / SAVI）

四个指数是普通 Python 函数，按文件路径进出，输出 Float32 GeoTIFF、NoData `-9999`，波段号从 1 开始：

```python
from rs_agent.tools.radiometry import radiometric_calibration
from rs_agent.tools.indices import compute_ndvi

# 整数 DN 先定标为反射率，再计算指数
red = radiometric_calibration("red_dn.tif", "red.tif", gain=0.0000275, offset=-0.2)
nir = radiometric_calibration("nir_dn.tif", "nir.tif", gain=0.0000275, offset=-0.2)
compute_ndvi(red, nir, "ndvi.tif")

# 也可以对整数影像显式确认系数后直接计算
compute_ndvi(
    "red_dn.tif", "nir_dn.tif", "ndvi.tif",
    scale=0.0000275, offset=-0.2, calibration_confirmed=True,
)
```

NDWI、EVI、SAVI 对应 `compute_ndwi`、`compute_evi`、`compute_savi`，规则相同；浮点反射率可省略 scale/offset。

计算规则与输出约定：

- 输入必须同一行列、仿射变换和 CRS。同 CRS 网格不一致时重采样到更高分辨率的参考波段并在结果中写明；不同 CRS 直接停问，不会自动重投影。
- 整数 DN 不会被视为反射率：要么先 `radiometric_calibration`，要么显式 `calibration_confirmed=True` 并给出 `scale`/`offset`。
- 逐像元计算：先掩输入 NoData，再做 `value*scale+offset`；定标后反射率截到 `[0,1]`；NDVI/NDWI/SAVI 分母绝对值小于 `1e-10`、EVI 分母绝对值小于 `0.05` 时输出 NoData；EVI 结果截到 `[-1,1]`；源影像未声明 NoData 且参与波段全为 0 的像元也写 NoData。
- 为保持与桌面端一致的舍入，指数核按像元执行，大影像会较慢。

需要元数据系数（哨兵 XML、Landsat MTL）、分块读写或结构化停问时，用服务层：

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

参数未确认（波段角色不明、EVI 缺蓝光、不同 CRS、整数缺系数等）时返回结构化 `NeedsInput`，不会猜测写死。默认系数：EVI `G=2.5, C1=6, C2=7.5, L=1`；SAVI `L=0.5`；NDWI 为 McFeeters 形式。

## 高分耕地提取（HRCFR）

算法包在 `src/rs_algorithms/hrcfr/`，CPU 推理，输入取前 4 个波段；权重约 282 MB，经 Git LFS 分发（见「环境」）。

```python
from rs_algorithms.hrcfr import extract_cropland

result = extract_cropland("输入影像.tif", "results")
print(result.classification_path)  # 单波段 uint8，像元值 0/1/2
print(result.preview_path)         # 0 黑、1 绿、2 棕的三色预览图
```

- 输入少于 4 个波段抛出中文 `ValueError`，不会用错误波段硬算。
- 输入有 CRS 时复制 CRS 与仿射变换；无地理参考时不伪造坐标系。
- 预览图用 OpenCV 按 RGB→BGR 写出 JPEG，不做色带拉伸和形态学后处理。

## 桌面工作站（PySide6）

安装 `desktop` extra 后运行 `rs-agent-desktop`。无显示器环境可用 `QT_QPA_PLATFORM=offscreen rs-agent-desktop --smoke-test` 做冒烟。

- **任务**：任务文件夹固定包含 `input/`、`results/`、`reports/`、`conversations/`；新建任务可扫描选定文件夹登记已有 GeoTIFF，不复制、不移动原件。
- **影像**：打开 GeoTIFF 登记为图层，查看元数据、快视图、比例尺、总览；按波段切换真彩 / 假彩 / 自定义显示，线性分位拉伸（默认 2–98%），可导出当前快视图为新 GeoTIFF。
- **指数**：「处理 → 计算指数」先绑定角色、预检网格；网格不一致时询问对齐方式；整数 DN 先引导定标。结果写入任务 `results/` 并登记为结果图层，同时把「这次用了什么」写入 `reports/`。
- **报告**：Markdown 任务报告写入 `reports/`，文件名唯一不覆盖历史报告，可内嵌预览或用系统应用打开。
- **对比**：结果与来源可分屏或滑动对比，只使用已生成的快视图。
- **对话**：配置 `MODEL` 后可与助手对话，`@` 引用任务文件；同一任务多段对话，历史落盘在 `conversations/`。没有 `MODEL` 时影像、任务、指数、报告全部可用，仅对话禁用并说明原因。
- **模型配置**：「设置 → 模型配置…」填写模型标识、接口地址与密钥，写入项目本地 `.env`；界面只显示「已配置 / 未配置」，不回显密钥。

## Electron 桌面壳（实验）

```bash
cd desktop-shell
npm install
npm start
```

「温润留白」界面，本地 sidecar 复用与 Qt 端相同的任务、对话与算法逻辑：

- 打开影像只生成预览，不自动开算。说「看看植被情况」「算 NDVI」「帮我计算指数」等先出方案卡，点「按 … 开算」后才真正计算，结果写入当前任务 `results/`。
- 说「提取耕地」「高分耕地提取」出专用方案卡，确认后在本地 CPU 推理，写出分类图和三色预览。
- 其它自然语言对话需要 `MODEL`，经 OpenAI 兼容接口发送；像素始终本地处理，只有文件路径与元数据进入对话上下文。
- 预览态、启动脚本与验收方式详见 [`desktop-shell/README.md`](desktop-shell/README.md)。

## 配置模型

复制 `.env.example` 为 `.env`（已被 git 忽略）：

```bash
cp .env.example .env
set -a; source .env; set +a
```

| 变量 | 作用 |
| --- | --- |
| `MODEL` | Pydantic AI 模型标识，例如 `openai:gpt-4.1` |
| `OPENAI_API_KEY` | OpenAI 兼容接口密钥 |
| `OPENAI_BASE_URL` | 自定义接口地址 |
| `RSAGENT_USE_SYSTEM_PROXY` | 是否使用系统代理，默认 `0` |

没有 `MODEL` 时不能请求模型；栅格计算、桌面工作站和测试都不受影响。

## 工具一览

| 工具 | 作用 |
| --- | --- |
| `compute_ndvi` / `compute_ndwi` / `compute_evi` / `compute_savi` | 指数计算，写出带地理参考的 float32 |
| `radiometric_calibration` | `DN * gain + offset`，写出 float32，NoData 为 -9999 |
| `point_in_polygon` / `landsat_band_role` | 纯计算辅助函数 |
| `list_algorithms` | 列出保留的四个指数内核 |

工具定义在 `src/rs_agent/tools/`，是可直接调用的普通函数；智能体在 `src/rs_agent/agent.py` 注册它们。完整名单用 `rs-agent --tools` 查看。

## 测试

```bash
pytest                          # 不请求真实模型，不需要接口密钥
cd desktop-shell && npm test    # Electron 壳（需要先 npm install 与可用的 .venv）
```

Python 桌面测试在 `QT_QPA_PLATFORM=offscreen` 下构造窗口，需要 `.[dev,desktop]`；测试夹具由 `tests/raster_factory.py` 现场生成，不依赖提交的数据文件。

## 目录结构

```text
src/rs_algorithms/      数组级算法：indices、radiometry、scene_metadata、display、stats、hrcfr/
src/rs_agent/io/        rasterio 读写适配层
src/rs_agent/services/  IndexService：定标、元数据系数、分块读写
src/rs_agent/tools/     按文件路径调用的普通函数与 TOOLS 注册表
src/rs_agent/desktop/   PySide6 桌面工作站（含 Electron sidecar 共用的任务/对话模块）
src/rs_agent/agent.py   Pydantic AI 智能体与工具注册
desktop-shell/          Electron 桌面壳与本地 sidecar
tests/                  pytest 测试与栅格夹具工厂
```

## 范围与历史资源

当前版本只提供 NDVI、NDWI、EVI、SAVI 指数计算与高分耕地提取；正射、配准、大气校正等能力不在本产品范围内。`src/rs_algorithms/vendor/sixs/` 保留旧版 6SV 可执行文件（仅 Linux x86_64）作为历史资源，不会被任何代码调用。

## 许可证

MIT，见 [LICENSE](LICENSE)。
