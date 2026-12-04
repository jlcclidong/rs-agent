# rs-agent 新桌面壳（实验）

这是「温润留白」新桌面壳的第一刀，用 Electron 承载静态主界面，同时拉起一个只用 Python 标准库的本地 sidecar 做健康检查。它和现有的 PySide6 桌面入口并存，不替换旧入口。

本步包含：

- 自定义标题栏与「文件 | 编辑 | 视图 | 指数 | 帮助」菜单；
- 左侧对话列表、中间对话、右侧核对画布和数据架；
- 「开算前方案」和「算完结果」两个静态状态，可随时切换；
- 画布使用 `renderer/assets/` 里的示意切图，不是空白灰块；
- Electron 启动时自动启动 `sidecar/server.py`，并轮询 `GET /health`；sidecar 失败时窗口继续显示静态页面，只在界面上提示未就绪。

本步**不**读取真实影像，**不**执行真实指数计算，也**不**实现 WebGL 分块画布。

## 环境

- Node.js 22.12 或更高版本（Electron 45 的要求；本机 Node v26.13.1 可用）
- npm 10 或更高版本
- Python 3.11 或更高版本。sidecar 只用标准库，不需要安装 `rasterio`、`PySide6` 或本仓库的运行时依赖
- Linux 桌面环境；窗口控制按钮（最小化 / 最大化 / 关闭）通过 Electron IPC 工作

## 安装与启动

从仓库根目录执行：

```bash
cd desktop-shell
npm install
npm start
```

也可以直接指定初始状态：

```bash
npm run start:plan     # 开算前方案
npm run start:result   # 算完结果
```

或者用 Electron 参数：

```bash
npx electron . --state=result
```

如果 Electron 没装在 `node_modules`，先执行 `npm install`。`node_modules/` 已被忽略，不会进入版本库。

`npm start` / `npm run dev` / `npm run start:plan` / `npm run start:result` 都经过 `src/launch.js` 启动器，不需要手动追加 `--no-sandbox`。

## Linux 沙箱与软件渲染降级

Chromium 要求 Electron 自带的 `chrome-sandbox` 归 `root` 所有并带 setuid 位（权限 4755）。本机执行 `npm install` 后，这个文件通常属于普通用户且权限是 755，因此直接启动会报：

```text
The SUID sandbox helper binary was found, but is not configured correctly.
node_modules/electron/dist/chrome-sandbox 必须归 root 且 mode 4755
```

开发机上的处理方式：

- 启动器会检查 `node_modules/electron/dist/chrome-sandbox` 的属主和 setuid 位；
- 未正确配置时自动追加 `--no-sandbox --disable-setuid-sandbox`，日志出现「已降级无沙箱启动」；
- 使用者不需要每次 `npm install` 后执行 `sudo chown root` / `sudo chmod 4755`，也不应把这套 sudo 操作当成日常启动步骤；
- 已经显式传了 `--no-sandbox` 时启动器不会重复添加。

正式打包安装时不要沿用开发降级：安装包应把 `chrome-sandbox` 安装为 `root:root`、权限 4755，此时启动器检测通过，会保持 Chromium 沙箱开启。无沙箱只用于开发机 `npm install` 后的临时环境，不要写进生产默认参数。

如果首次启动仍然失败（非 0 退出、`SIGTRAP`，或日志里出现 `MESA-LOADER`、`dri_gbm.so` 权限、GPU 进程不可用等），启动器会自动降级软件渲染再试一次：

- 追加 `--disable-gpu --disable-gpu-compositing`；
- 重试进程设置环境变量 `LIBGL_ALWAYS_SOFTWARE=1`；
- 日志出现「已降级软件渲染后重试」；
- 用户正常关闭窗口（退出码 0）不会触发重试；
- 设置 `RS_AGENT_SHELL_DISABLE_RETRY=1` 可跳过软件渲染重试，便于自动化排查。

## 窗口冒烟

无需交互地确认窗口能创建、进程不再 SIGTRAP：

```bash
npm run smoke:window
```

它会以 `--smoke-test` 启动一个不显示的窗口，窗口就绪后立刻退出，返回码 0，并打印 `[smoke]` 日志。

## 两个状态怎么切换

任选一种：

1. 点「视图」菜单里的「开算前方案 / 算完结果」；
2. 在开算前方案里点「按 NDVI 开算」，切到算完结果；
3. 键盘 `Ctrl+1` / `Ctrl+2`（macOS 为 `Cmd+1` / `Cmd+2`）；
4. 启动时加 `--state=plan` / `--state=result`，或在 URL 后加 `?state=plan` / `?state=result`、`#plan` / `#result`。

状态切换会同步更新对话、核对区标题、工具栏着色项和数据架内容，方便逐项对照效果图。

## 本地 sidecar

Electron 主进程会自动完成这些事：

1. 优先使用环境变量 `RS_AGENT_PYTHON` 指定的 Python；
2. 否则使用仓库 `.venv/bin/python`；
3. 都没有时回退到 `python3`；
4. 以 `sidecar/server.py --host 127.0.0.1 --port 0` 启动，让系统分配空闲端口；
5. 从 sidecar 的 stdout 读取 `{"event":"listening","port":...}`，再轮询 `/health`；
6. 把结果通过 IPC 推给界面。侧栏底部和「帮助 → 本地服务状态」会显示已连接或未就绪。

手动验证健康检查：

```bash
# 终端一：从仓库根目录启动，端口固定为 43127
./.venv/bin/python desktop-shell/sidecar/server.py --port 43127

# 终端二
curl http://127.0.0.1:43127/health
# {"ok": true, "service": "rs-agent-sidecar", "mode": "static-smoke", ...}
```

sidecar 起不来、健康检查超时或中途退出时，Electron 窗口不会崩溃，只会把状态显示为「本地计算未就绪 · 静态预览」。这也是冒烟测试覆盖的路径。

## 冒烟测试

离线、无显示环境即可运行：

```bash
cd desktop-shell
npm test
```

测试覆盖：

- 实际拉起 `sidecar/server.py` 并访问 `/health`；
- sidecar 管理器的启动、就绪与停止；
- sidecar 启动失败时不抛异常、不打崩调用方；
- 服务未启动时健康检查返回失败而不是崩溃；
- 主界面 HTML 同时包含 plan / result 的关键文案、菜单、统计值和数据架；
- 温润留白色板与五张示意静帧都在仓库内；
- chrome-sandbox 未配置时自动加 `--no-sandbox`，配置正确时不关闭沙箱；
- 启动失败会以软件渲染重试，正常退出码 0 不重试；
- Electron 主进程、启动器、preload、sidecar 模块和渲染脚本通过 `node --check`。

`npm run smoke` 与 `npm test` 相同。测试默认不打开可见窗口。若在有显示环境里额外验证真实窗口，可运行：

```bash
RS_AGENT_RUN_ELECTRON_SMOKE=1 npm test
```

或直接执行 `npm run smoke:window`。

## 目录

```text
desktop-shell/
├── package.json              # npm start / npm run dev / npm test
├── package-lock.json         # 锁定 Electron 版本
├── README.md
├── sidecar/
│   └── server.py             # 标准库 HTTP 健康检查，不导入 rasterio
├── src/
│   ├── main.js               # Electron 主进程、窗口、IPC、sidecar 生命周期
│   ├── launch.js             # 启动器：沙箱检测、软件渲染重试、退出码透传
│   ├── launch-utils.js       # 可单测的沙箱判定与参数构造
│   ├── preload.js            # 受控暴露窗口控制与 sidecar 状态
│   └── sidecar.js            # 纯 Node sidecar 管理器与健康检查客户端
├── renderer/
│   ├── index.html            # 两个状态的静态结构
│   ├── styles.css            # .theme-claude 温润留白色板与布局
│   ├── app.js                # 状态切换、菜单、缩放、拖宽、sidecar 状态
│   └── assets/               # 效果图提供的示意静帧
└── test/
    ├── smoke.test.js         # node:test 冒烟测试
    └── launch.test.js        # 沙箱降级与软件渲染重试测试
```

## 与现有桌面入口的关系

旧 PySide6 桌面保持原样：

```bash
rs-agent-desktop
python -m rs_agent.desktop
```

它们的入口、`pyproject.toml` 中的 `rs-agent-desktop = "rs_agent.desktop.app:main"` 和 `desktop` extra 都没有改动。新壳是独立目录，后续接入真实计算和 WebGL 分块画布后再讨论替换。

## 已知边界

- 所有对话、方案、统计值都是效果图里的静态示意数据；
- 「打开影像」「调整波段」「生成报告」等菜单或按钮目前只给占位提示，不读写文件；
- 核对画布的缩放只是对示意图做 CSS 缩放，不代表真实地图引擎；
- 对比 / 分屏按钮只切换选中样式，不产生真实对比；
- 拖宽核对画布是可用交互，宽度会记在本机 `localStorage`。「视图 → 重置核对画布宽度」可恢复。
