# AGENTS.md

## 仓库结构

- `src/rs_algorithms/`：从 GeoDa 桌面 C++ 抽出的遥感算法，只做数组计算。
  - 当前模块：`indices`（NDVI/NDWI/EVI/SAVI 逐像元内核）、`numeric`（数组准备与
    NoData 掩膜）、`radiometry`（Landsat C2 定标系数与 `calibrate_band`）、
    `scene_metadata`（Landsat MTL / 哨兵 XML / 高分 XML 的定标系数与波段描述解析，
    供 IndexService 使用）、`display`（伪彩与拉伸色带）、`stats`（快视图统计）、
    `geometry`（点在多边形内判断）、`landsat`（Landsat 波段号与光谱角色）、
    `hrcfr/`（高分耕地提取：config、inference、model 与权重）。
  - 大气校正、正射、配准、波段运算、镶嵌、分类等旧算法已经删除，不要再引用。
  - `catalog.py`（`CATALOG`、`call`、`describe`）是 `list_algorithms()` 背后的
    算法清单，只登记四个指数内核。
  - `vendor/sixs/` 只保留旧版 6SV 可执行文件作为历史资源；产品不再有大气校正
    入口，任何代码路径都不会运行它。
  - `test_algorithms.py` 与 `test_hrcfr.py` 是包内测试，由仓库根目录的 pytest
    `testpaths` 一并运行。
- `src/rs_agent/`：把算法变成可按文件调用的工具和桌面应用。
  - `tools/` 只放普通 Python 函数；`tools/__init__.py` 的 `TOOLS` 列表才是真正
    注册给智能体的工具，只在别处新增函数不会暴露出去。
  - `agent.py` 构造 Pydantic AI 智能体并保存 `INSTRUCTIONS`；`cli.py` 实现
    `rs-agent` 命令行。
  - `io/raster.py` 是栅格工具共用的 rasterio 读写适配层；`io/jsondata.py` 是
    JSON 原子写盘。
  - `services/indices.py` 是 `IndexService`：组合向量化指数内核、反射率定标、
    分块读写与元数据解析，桌面两条路径共用。
  - `desktop/` 里的 `tasks.py` / `conversations.py` / `raster_metadata.py` /
    `preview.py` / `reporting.py` / `chat_service.py` 不依赖 Qt，被 Electron
    sidecar 复用。目录里仍保留 PySide6 旧窗口与 `rs-agent-desktop` 入口及配套
    测试；产品对外只宣传 Electron 桌面，README 只写 Electron，不要把旧入口
    加回用户文档，也不要在没明确要求时删除旧窗口代码。
  - 算法登记表 `algorithm_registry.py` 只描述 NDVI、NDWI、EVI、SAVI；
    `algorithm_workflow.py` 是 NDWI/EVI/SAVI 的桌面纯逻辑，旧整景请求只会得到
    明确中文错误（`SceneJob` / `execute_scene_job`）。
  - `chat_service.py` + `chat_write_guard.py` + `conversation_context.py` 是
    桌面对话层：工具白名单、写盘沙箱（输出只允许当前任务 `results/`）与上下文
    注入都在这里。
- `desktop-shell/`：Electron 新桌面壳（实验）。`renderer/` 是界面（`app.js`、
  `intent.js`、`rich-text.js`、`canvas-view.js`、`states.js`、
  `persist-cards-generation.js`），`src/` 是主进程与启动器，`sidecar/server.py`
  是本地 HTTP 服务，复用 `rs_agent.desktop` 的任务/对话/预览/对话逻辑，不另写
  一套文件格式。测试在 `desktop-shell/test/`，用 `node --test` 运行。

## 安装与验证

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
pytest
```

- `dev` 只额外安装 pytest；只装运行时依赖的环境跑不了测试。
- 在仓库根目录运行 pytest：`testpaths` 同时覆盖 `tests/` 和 `src/rs_algorithms/`，
  测试也从这里导入 `tests.raster_factory`。
- 单个测试：`python -m pytest tests/test_raster_tools.py -k ndvi` 或
  `python -m pytest tests/test_tools.py::test_tool_modules_do_not_import_agent`。
- 仓库没有 lint、formatter 或 typecheck 配置；pytest 就是验证手段。
- `python -m rs_agent.cli --tools`、`python examples/run_agent.py`、
  `python examples/run_raster_tools.py` 不需要 `MODEL` 或密钥。
- `MODEL` 只从环境变量读取。`.env` 不会自动加载；使用
  `set -a; source .env; set +a`。
- Electron 壳：`cd desktop-shell && npm install`，`npm start` 经
  `node src/launch.js` 启动；`npm test` 跑 `test/*.test.js`。隐藏窗验收测试会
  拉起真实 Electron + sidecar，每个测试必须用独立的临时 `RS_AGENT_WORKSPACE_ROOT`
  和 `XDG_CONFIG_HOME`，否则共享的 `recent-tasks.json` 会把旧任务带进断言。

## 测试强制的约束

- 工具模块不能导入 `pydantic_ai` 或 `rs_agent.agent`；`tests/test_tools.py` 会
  AST 扫描 `src/rs_agent/tools/`。工具要保持不依赖大模型也能调用和测试。
- 新工具必须加入 `src/rs_agent/tools/__init__.py` 的 `TOOLS`；测试会在没有模型
  凭据的情况下检查注册结果。
- `--tools` 和 `--help` 任何时候都不能要求密钥；没有 `MODEL` 时提问必须在发起
  网络请求前以 `未设置 MODEL` 退出。
- 测试用 `tests/raster_factory.py` 现场生成小 GeoTIFF，不依赖提交的数据文件。

## 必须保留的栅格行为

- 栅格工具按文件路径读写 GeoTIFF；不要引入 `scene_id`、GeoDa 桌面调用或
  `geoda_index_cli`。
- 输入必须已经具有相同的行列、仿射变换和 CRS。`assert_same_grid` 会直接报错
  而不是重投影；不要偷偷加重投影。
- 指数工具会拒绝整数影像，除非传入 `calibration_confirmed=True` 以及
  `scale`/`offset`，或者输入已由 `radiometric_calibration` 生成。
- 波段号从 1 开始。指数/定标输出默认 float32、NoData 为 `-9999`。
- 与桌面端的一致性很重要：逐像元的 Python 循环和舍入是有意保留的，不要随手
  向量化或“整理”公式。
- 对话写盘沙箱（`chat_write_guard.py`）只允许输出写进当前任务 `results/`，
  新增会写盘的对话工具时要在 `WRITE_TOOL_INPUTS` 登记它的输入路径参数名。

## HRCFR、6S 与打包注意事项

- 高分耕地提取在 CPU 上推理，权重是约 282 MB 的
  `src/rs_algorithms/hrcfr/weights/Cropland67.pth`，已按 Git LFS 存储
  （`.gitattributes` 里的 `filter=lfs` 行）。克隆前先装 git-lfs，再 `git lfs pull`；
  个人免费版 Gitee 不支持 LFS（企业版可用），GitHub 免费 1 GB 配额可用。
- 捆绑的 6SV 可执行文件只能在 Linux x86_64 上运行，且只是历史资源，产品不再
  提供大气校正入口；其他平台不要用假系数替代 6S。
- 运行时依赖在 `pyproject.toml` 中是精确锁定的版本；不要顺手升级。
- vendor 文件在 `[tool.setuptools.package-data]` 中逐项列出，6S 二进制文件在
  `.gitattributes` 中标记为 binary。新增 vendor 资源时需要在相应位置同步更新。
- `README.md` 是面向用户的中文详细文档，说明工具和输出；公开工具或行为变化时
  要同步更新。
