# rs-agent 新桌面壳（第二版 · 实验）

这是「温润留白」桌面壳的第二版，按李东 2026-12-04 确认的六张效果图实现。它只用 Electron 承载静态界面，并拉起一个只依赖 Python 标准库的本地 sidecar 做健康检查；现有 PySide6 桌面入口保持不变。

本版包含：

- 菜单只有「文件 | 编辑 | 视图 | 帮助」，不再有「指数」菜单；
- 三栏工作区：对话列表 | 对话（第一工作区）| 核对画布与数据架；
- 先给可执行方案，确认后再开算；
- 方案卡先写数据、指数、波段、云掩膜四项决策，公式与还原细节收进「计算细节」；
- 结果卡保留琥珀警示和「不能当作植被覆盖度百分比」声明；
- 窗底只有一行状态，不在标题栏或侧栏重复模型绿点；
- 核对画布顶栏是单行 24px 紧凑芯片，缩放百分比只出现在画井里；
- 空态不放假历史，作曲框始终可用；
- 离线状态提供「看看植被情况」「看看水体」两个意图式快捷入口。

本步**不**读取真实影像，**不**执行真实指数计算，**不**实现 IndexService / WebGL 分块画布，也**不**实现「复制可重复命令」。画布与统计值都是第二版效果图里的长春示意数据。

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

`npm start` 和 `npm run dev` 都通过启动器 `node src/launch.js` 启动，不要改成裸 `electron .`。启动器会保留沙箱检测与软件渲染自动降级。

如果 Electron 没装在 `node_modules`，先执行 `npm install`。`node_modules/` 已被忽略，不会进入版本库。

## 六个评审状态怎么切

产品窗口里**没有**「审阅切换」栏。六个状态只用于对照第二版效果图，入口是启动参数、URL query / hash 和键盘快捷键。

### 1. npm 脚本

```bash
cd /home/li/rsagent/desktop-shell
npm start                 # 默认空态
npm run start:empty       # 01-empty.png
npm run start:nomodel     # 02-nomodel.png
npm run start:plan        # 03-plan.png
npm run start:plan-bands  # 03b-plan-bands.png
npm run start:result      # 04-result.png
npm run start:compare     # 05-compare.png
```

### 2. 启动参数 / 环境变量

```bash
node src/launch.js --state=empty
node src/launch.js --state=nomodel
node src/launch.js --state=plan
node src/launch.js --state=plan-bands
node src/launch.js --state=result
node src/launch.js --state=compare

RS_AGENT_SHELL_STATE=compare npm start
```

### 3. URL query / hash

在 Electron 窗口的 `file://` 页面地址后追加：

```text
?state=empty
?state=nomodel
?state=plan
?state=plan-bands
?state=result
?state=compare

#state=empty
#state=nomodel
#state=plan
#state=plan-bands
#state=result
#state=compare
```

也支持短写法 `#plan`、`#result` 等。状态切换会同步更新 URL query，不出现产品内的审阅工具条。

### 4. 键盘快捷键（评审用）

`Ctrl+1` 空态、`Ctrl+2` 未配置模型、`Ctrl+3` 方案确认、`Ctrl+4` 展开调整波段、`Ctrl+5` 结果、`Ctrl+6` 分屏核对。快捷键只给评审使用，不在界面里宣传。

这些都是评审入口，**不是产品界面**。产品里只保留正常的「文件 / 编辑 / 视图 / 帮助」菜单和对话内操作。

## 对照六张效果图验收

在 `desktop-shell/` 下用隐藏窗口或正常启动逐态核对。建议先看结构，再看细节：

1. **01-empty.png（空态）**：左栏只有「+ 新对话」「对话」和一句空态说明，没有假历史；中栏标题「新对话」，正文「打开一景影像，开始核对」；作曲框占位「也可以先问我能做什么」；右栏画井里只有「打开影像后，这里用来预览画面、核对计算结果。」；数据架写「还没有图层。打开 GeoTIFF 后会出现在这里。」；窗底「模型已就绪，计算在本地完成」。
2. **02-nomodel.png（未配置模型）**：左栏出现四条既有对话，当前项「长春植被情况」；中栏说明已打开 `S2L2A_20260918_Changchun.tif` 且「当前未配置对话模型」；作曲框上方出现「看看植被情况」「看看水体」；右栏显示真彩长春示意图、「真彩 · 源影像」、`拉伸 · 线性 2-98%`、`真彩 · B4/B3/B2`；窗底「未配置模型，可用离线指令」。
3. **03-plan.png（方案确认）**：中栏先给 NDVI 方案；方案卡四行决策为数据、指数、波段、云掩膜；「计算细节」默认折叠，里面才有公式、DN 还原、`QUANTIFICATION_VALUE`、NoData 和输出路径；主按钮「按 NDVI 开算」，旁边弱文本「调整波段」；下方一行「若要换一种算法，直接在下面说即可。」。
4. **03b-plan-bands.png**：在方案卡下出现「调整波段」面板，红光默认 `B4（665 nm，第 3 波段）`，近红外默认 `B8（842 nm，第 4 波段）`。
5. **04-result.png（结果）**：结果卡标题 NDVI，右侧时间「2026-12-04 14:32，本地」；有效像元 `13,247,891（95.8%）`、最小/最大 `−0.184 / 0.863`、均值 `0.218`、标准差 `0.146`；琥珀警示「未做云掩膜」；保留「不能当作植被覆盖度百分比」；主操作「与来源对比」，次操作「生成报告」；「这次用了什么」默认折叠；右栏切到「NDVI · 结果图层」和「伪彩色 · NDVI」。
6. **05-compare.png（分屏核对）**：右栏标题「真彩 · NDVI」，画井左右分屏并分别标「真彩」「NDVI」，工具栏右侧「分屏」变为「退出分屏」；中栏仍是同一张结果卡。

通用检查：

- 菜单只有文件、编辑、视图、帮助；
- 画布工具行是 `[-] [+] [适应]` + 拉伸/显示芯片，缩放百分比只在画井 HUD；
- 结果态没有「查看图层」，也没有第二行「与真彩分屏」大按钮；
- 窗底只出现一次模型状态；
- 六个状态里都不出现未标注的「审阅切换」工具条；
- 色板为窗纸 `#f6f3ec`、近黑主按钮 `#1c1a16`、强调 `#c45e3e`、画井 `#2a2722`，默认画布列宽 34rem，芯片高 24px，字体优先 Noto Sans CJK SC。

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

它会以 `--smoke-test` 启动一个不显示的窗口，窗口就绪后立刻退出，返回码 0，并打印 `[smoke]` 日志。`--smoke-test` 和启动器的自动降级行为都保留。

## 本地 sidecar

Electron 主进程会自动完成这些事：

1. 优先使用环境变量 `RS_AGENT_PYTHON` 指定的 Python；
2. 否则使用仓库 `.venv/bin/python`；
3. 都没有时回退到 `python3`；
4. 以 `sidecar/server.py --host 127.0.0.1 --port 0` 启动，让系统分配空闲端口；
5. 从 sidecar 的 stdout 读取 `{"event":"listening","port":...}`，再轮询 `/health`；
6. 把结果通过 IPC 推给界面。窗底状态栏的 tooltip 和「帮助 → 本地服务状态」会显示已连接或未就绪。

手动验证健康检查：

```bash
# 终端一：从仓库根目录启动，端口固定为 43127
./.venv/bin/python desktop-shell/sidecar/server.py --port 43127

# 终端二
curl http://127.0.0.1:43127/health
# {"ok": true, "service": "rs-agent-sidecar", "mode": "static-smoke", ...}
```

sidecar 起不来、健康检查超时或中途退出时，Electron 窗口不会崩溃，静态界面仍可继续显示。

## 测试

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
- 六个评审状态由 `renderer/states.js` 统一提供，默认空态；
- 菜单只有文件、编辑、视图、帮助，且不再有「指数」菜单或并列的「改用 SAVI / EVI」按钮；
- 六张效果图对应的关键文案、方案卡/结果卡结构、数据架和窗底状态；
- 画布顶栏没有把「100%」夹在缩放按钮中间，分屏文案为「退出分屏」；
- 空态无假历史，产品窗口没有审阅切换栏；
- 第二版色板、34rem 画布列宽、24px 芯片与示意静帧都在仓库内；
- 六个 npm 启动脚本都经过 `node src/launch.js`；
- chrome-sandbox 未配置时自动加 `--no-sandbox`，配置正确时不关闭沙箱；
- 启动失败会以软件渲染重试，正常退出码 0 不重试；
- Electron 主进程、启动器、preload、sidecar 模块和渲染脚本通过 `node --check`。

`npm run smoke` 与 `npm test` 相同。测试默认不打开可见窗口。若在有显示环境里额外验证真实窗口，可运行：

```bash
RS_AGENT_RUN_ELECTRON_SMOKE=1 npm test
```

或直接执行：

```bash
npm run smoke:window
```

## 目录

```text
desktop-shell/
├── package.json              # npm start / 六个评审状态 / npm test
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
│   ├── index.html            # 第二版静态结构与六态共用 DOM
│   ├── states.js             # 六个评审状态的唯一清单
│   ├── styles.css            # 窗纸色板、三栏布局、24px 芯片与画井
│   ├── app.js                # 状态切换、菜单、缩放、拖宽、sidecar 状态
│   └── assets/               # 效果图提供的示意静帧
└── test/
    ├── smoke.test.js         # 第二版结构/文案与 sidecar 冒烟测试
    └── launch.test.js        # 沙箱降级、软件渲染重试与启动脚本测试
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
- 「打开影像」「调整波段」「生成报告」等按钮目前只给占位提示，不读写文件；打开/拖放会载入既有长春示意静帧，文案没有写成产品只能打开这一景；
- 核对画布的缩放只是对示意图做 CSS 缩放，不代表真实地图引擎；
- 对比 / 分屏只在结果与分屏状态之间切换，不产生真实像素对比；
- 拖宽核对画布是可用交互，宽度会记在本机 `localStorage`；「视图 → 重置核对画布宽度」可恢复；
- 首版功能仍是 NDVI / NDWI / EVI / SAVI 四个指数，但本切片不把它们做成常驻菜单入口；「帮助」里只做说明。
