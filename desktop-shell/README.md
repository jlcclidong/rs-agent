# rs-agent 新桌面壳（第二版 · 实验）

这是「温润留白」桌面壳的第二版，按李东 2026-12-04 确认的六张效果图实现。Electron 承载界面，本地 sidecar 提供可被前端调用的本地计算服务：健康检查、打开/检查一景、经 `IndexService` 计算 NDVI / NDWI / EVI / SAVI、从真实影像或计算结果生成预览，以及经 `POST /agent/chat` 真发 OpenAI 兼容对话。现有 PySide6 桌面入口保持不变。切片 5 已把「打开文件 → 真实快视图」接到主进程和画布；切片 6 又把「看看植被/水体」等对话意图接到方案卡，**只有用户确认后才真正开算**，打开流程仍然不会自动计算。切片 A2 把任务与对话落到真实工作区：任务 JSON 由 Python `tasks.py` / `conversations.py` 唯一约定，Electron 主进程和 sidecar 都不另写一套格式。切片 B4+B2/B3 让非指数对话经 sidecar 真发、同一任务多段对话回看磁盘历史，并支持 `@` 引用当前任务文件。

本版包含：

- 菜单只有「文件 | 视图 | 设置 | 帮助」，不再有「指数」或空的「编辑」菜单；
- 三栏工作区：任务与对话列表 | 对话（第一工作区）| 文件夹 / 核对画布分段；
- 右栏一次只显示一个全高视图，用分段控件在「文件夹」和「核对画布」间切换；
- 左栏任务像文件夹一样可展开，展开后只挂对话，不挂影像；
- 先给可执行方案，确认后再开算；
- 方案卡先写数据、指数、波段、云掩膜四项决策，公式与还原细节收进「计算细节」；
- 结果卡保留琥珀警示和「不能当作植被覆盖度百分比」声明；
- 窗底只有一行状态，不在标题栏或侧栏重复模型绿点；
- 核对画布顶栏是单行 24px 紧凑芯片，缩放百分比只出现在画井里；画布支持滚轮缩放与按住拖平移，范围 8%–4000%；
- 空态不放假历史，作曲框始终可用；
- 离线状态提供「看看植被情况」「看看水体」两个意图式快捷入口。

从「文件 → 打开影像…」、空态「打开 GeoTIFF」或拖放打开真实栅格后，主进程先 `POST /scene/open` 检查可读性，再 `POST /preview` 生成新预览；画布显示这次 sidecar 返回的 PNG，而不是 `assets/scene-truecolor.png` 等长春示意静帧。打开失败会显示明确的失败态，不会拿示意静帧冒充刚打开的文件。

仍保留六张效果图对应的评审示意态（`start:result` / `start:compare` 等），它们使用打包示意静帧，并明确标注「评审示意 · 不是真实结果」，不代表已打开用户文件或已算完真实结果。真实打开后的方案/结果使用单独的实况卡片，不会和示意态混成同一种状态。本片不实现 WebGL 分块画布、「复制可重复命令」或推送。

## 环境

- Node.js 22.12 或更高版本（Electron 45 的要求；本机 Node v26.13.1 可用）
- npm 10 或更高版本
- Python 3.11 或更高版本，并使用仓库根目录已执行过 `pip install -e .` 的 `.venv`。sidecar 需要其中的 `rasterio`、`numpy` 和 editable 安装的 `rs_agent`；不要再为 sidecar 另建虚拟环境或在运行时 pip install。sidecar 本身不依赖 PySide6，也不会导入 Qt 窗口入口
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

## 打开真实影像（切片 5）

「文件 → 打开影像…」和空态「打开 GeoTIFF」由主进程弹出系统打开对话框；拖放文件时，渲染进程用 preload 的 `getPathForFile()` 取得绝对路径，再走同一条打开路径。主进程随后：

1. 等待 sidecar 就绪（`/health` 已通过）；
2. `POST /scene/open`，请求体为 `{"path":"/abs/foo.tif"}`；
3. 在当前任务 `<task_root>/previews/<会话ID>/open-<序号>-<时间戳>/` 下创建本次打开专用的预览目录；没有当前任务时不写全局预览缓存；
4. `POST /preview`，请求体为 `{"source_path":"/abs/foo.tif","results_dir":"...","png":true}`；预览 GeoTIFF 和 PNG 都是新文件，不覆盖源影像；
5. 把 sidecar 返回的 PNG 读成 `data:image/png;base64,...`，广播给渲染进程更新画布与来源信息。

这一步只预览，不调用 `/index/compute`，也不发送 `roles_confirmed`。打开失败（路径不存在、`raster_unreadable`、sidecar 未就绪或预览失败）时，画布显示「未能打开影像」并给出原因，不会回退成长春示意静帧。

隐藏窗验收钩子：preload 暴露 `window.rsAgent.openRaster(absolutePath)`，跳过系统对话框但走完全相同的 IPC → `/scene/open` → `/preview` 路径。主进程还支持 `node src/launch.js --open-probe=/abs/foo.tif`：以 `show: false` 创建 1480×900 窗口，调用上面的钩子并打印一行 `OPEN_RESULT`，不向 DISPLAY 发送键鼠。拖放使用 `window.rsAgent.getPathForFile(file)`。

## 对话确认后真算（切片 6）

打开真实影像后，用「看看植被情况」「看看水体」快捷按钮，或直接在作曲框里输入同样的说法，都会经过 `renderer/intent.js` 的**同一套关键词规则**：植被/NDVI → NDVI，水体/NDWI → NDWI，输入 EVI 或 SAVI 也会出对应方案卡。「帮我计算指数」「算指数」「计算指数」这类没有点名指数的说法同样直接出方案卡，但指数下拉保持未选，列出 NDVI、NDWI、EVI、SAVI 由用户自己选，不自动开算。关键词方案卡固定先于大模型，不调用旧 Agent 的指数计算工具；只有其它自然语言对话才在有 `MODEL` 时经 sidecar `POST /agent/chat` 真发。

流程固定为：

1. 先把用户气泡和方案卡写进对话；方案卡先列数据、指数、波段角色、云掩膜，公式与还原细节收在「计算细节」折叠里；
2. 主按钮写「按 NDVI 开算」（或 NDWI / EVI / SAVI），旁边是弱文本「调整波段」；主按钮是否可点由「角色/波段齐全 + 网格门禁」共同决定。方案卡只负责公式和波段记录，**不会自动开算**；
3. 只有用户点主按钮时，渲染进程才通过 `rsAgent.computeIndex()` 请求主进程，主进程再 `POST /index/compute`；
4. 主进程显式把 `roles_confirmed` 设为 JSON 布尔 `true`，并使用已打开影像的绝对路径和用户确认的波段号；方案卡按文件头/产品元数据判断系数：浮点不显示输入框并按 `scale=1`、`offset=0` 计算，整数有可靠系数时直接用元数据，整数缺可靠系数时在卡上显示 `scale`/`offset`（默认 `0.0001` / `0`，可改），开算请求带上这组系数并把本次点击作为 `calibration_confirmed`；
5. 真算结果写入当前任务的 `results/`（`<task_root>/results`），结果快视图单独写到 `<task_root>/previews/<会话ID>/preview-<序号>-<时间戳>/`；输出新 GeoTIFF，不覆盖源影像；
6. 成功后，结果卡的尺寸、有效像元、最小/最大、均值、标准差和输出路径都来自这次计算结果；画布与总览改用本次结果经 `POST /preview`（`png: true`）生成的真实 PNG，右栏自动切到「核对画布」。已算完的方案卡留在对话里，计算按钮、指数和每个角色的影像/波段下拉全部锁定，切走再切回或整窗重启后仍保持只读。

同一段对话里多次开算（换一景、换一组角色或换指数）时，结果卡按发生顺序追加保留，旧卡仍可在对话流里只读回看；画布和「当前结果」只切到最新一景，不会清掉或隐藏已有结果卡。重启后仍不重建结果卡，历史只保留写入对话的文本摘要。

角色未齐、或还没有打开真实影像时，主进程只返回停问，不访问 sidecar。不同 CRS、同 CRS 但网格不同且未确认重采样、缺蓝光的 EVI 等仍会在**开算前就停在方案卡**；网格重采样确认保留。方案卡不再有定标勾选框：只按文件头和产品元数据判断系数，不根据像元数值是否落在 0–1 猜测。浮点不显示系数输入框，按 `scale=1`、`offset=0` 计算；整数有可靠系数时直接用元数据，缺可靠系数时显示 `scale`/`offset` 两个输入框（默认 `0.0001` / `0`，用户可改），开算时按卡上系数计算并把本次点击作为确认，结果记录如实写实际使用的系数。两类路径都不会调用 `radiometric_calibration` 或写回源文件。`NeedsInput` 仍会原样展示，不会暗降为 NDVI，也不会写出假结果。NDVI 结果卡使用「绿度代理」措辞，不把它说成植被覆盖度百分比。

「与来源对比」使用本次真实结果写入时冻结的来源快照和本次真实结果图；之后打开或预览其它影像不会改写这次对比的来源侧。结果卡只保留与来源对比，不提供尚未接线的报告入口。

## 任务与对话（切片 A2）

工作区根必须与 Qt 桌面端一致：

```text
$XDG_DATA_HOME/rs-agent/rs-agent/workspace
# 默认即 ~/.local/share/rs-agent/rs-agent/workspace
```

Electron **不用** `app.getPath('userData')`（通常 `~/.config/rs-agent-desktop-shell`）当任务目录。主进程只在 userData 里保存最近任务路径偏好。测试或本地验收可用 `RS_AGENT_WORKSPACE_ROOT` 指向临时目录；省略时 sidecar 使用上面的 XDG 默认根，并在响应里回传实际使用的 `workspace_root`。

- 「文件 → 新建任务…」直接弹出系统文件夹选择框，选中的文件夹就是任务目录：经 sidecar `POST /task/create-in-folder` 就地补齐 `input/`、`results/`、`reports/`、`conversations/`，写出 `task.json` 与 `layers.json`，并扫描登记文件夹根一层及其中 `input/`、`results/` 已有 GeoTIFF。原件不复制、不移动；对话和结果都写在该文件夹。文件夹已有本应用 `task.json` 时直接打开；取消选择框不建任务。应用工作区不再另建镜像。
- 「文件 → 打开任务…」只打开已经有本应用 `task.json` 的任务；选到普通文件夹时明确提示「不是任务」，不会在应用工作区新建导入任务，也不会建镜像。工作区外且 `task.json` 带 `write_in_place: true` 的任务原地打开；旧的外部导入任务仍按原规则复用工作区镜像，源目录只读。打开已有任务时缺子目录会按需补齐，坏图层或坏对话只记 warning，不让整任务失败。
- 文件夹页「刷新」真实扫描任务根这一层、`input/`、`results/`、`reports/`：补登记新拷入的影像，移除磁盘上已不存在的 `layers.json` 登记；任务根这一层的影像按输入影像登记，`previews/` 不进列表也不登记为可开算影像。工作区外的 `write_in_place` 原位任务同样可补登记和清失效登记；旧外部镜像只改镜像自己的 `layers.json`，绝不回写源目录。
- 左栏可滚动列出工作区内多个任务；任务行像文件夹，展开后只显示该任务的对话。当前任务和当前对话分别高亮。
- 任务行和对话行都有 `×`，删除前会先确认。用户「新建任务」直选文件夹形成的 `write_in_place` 任务（以及工作区外的任务）只取消登记：移除应用写入的 `task.json`、`layers.json` 并移出最近任务列表，文件夹里的原始影像、结果和对话保留；只有应用工作区内自建的任务目录才会连同目录一起删除。工作区根本身拒绝作为任务删除，避免递归删掉用户目录。
- 「＋ 新对话 / 新建对话」只对当前任务调用 `conversations.create_conversation`；它**不会**清掉已打开影像、结果或右侧画布。切换任务时对话列表跟着换，旧任务的影像会从画布清掉；主进程同时清空 `openedRaster`，不会拿上一个任务的影像继续开算。
- 草稿在没说话前仍叫「新对话」；第一句用户话落盘后，用已配置的模型根据这句话生成约 16 个字以内的短标题，替换「对话 N」，左侧列表和顶部标题都显示该标题。只在首轮生成一次，后续轮次不重起、不覆盖；未配置模型或调用失败时静默退回首句截短标题，标题生成不阻塞正常回复。
- 启动时先恢复当前任务：`recent-tasks.json` 中 `task.json` 可读的最近一项优先（包括用户自选文件夹里的任务），否则选工作区列表里最近创建的任务；工作区为空且没有可恢复任务时才保持无当前任务。左栏会选中并高亮同一个任务。
- 没有任务时打开影像，主进程先经 sidecar 建「未命名任务」，再走 `/scene/open` → `/preview`；已有任务（含启动恢复的任务）时打开影像不会新建第二个任务，只把影像 `register_layer` 进当前任务；追加第二景不会清空该任务已有真结果或对话。工作区根不会作为 `extra_roots` 传给图层扫描。

### 右栏文件夹与核对画布（切片 A3）

- 右栏用分段控件在「文件夹」和「核对画布」两个全高视图间切换，一次只显示一个；旧的底部常驻数据架已移除，画布底部只保留比例尺、色带和「查看任务文件夹」；「查看任务文件夹」经 preload 调用主进程 `shell.openPath`，用系统文件管理器打开当前任务的真实目录，没有当前任务时只给中文提示，不假装打开。
- 文件夹页标题旁有「刷新」按钮：点击重新扫描当前任务的 `input/`、`results/`、`reports/`；仍在的文件保留勾选，已不存在的文件自动取消勾选。没有当前任务时按钮只重画空态，不报错。
- 文件夹页合并列出当前任务 `input/`、`results/`、`reports/` 里的真实文件与 `layers.json` 中已登记的图层；`reports/` 可以为空组。打开影像后源文件仍在原处，但会以「已打开/可预览」出现在输入组，同一路径在目录与图层注册表里只显示一次。没有任务或空的「未命名任务」默认停在真实文件夹空态，不编造假文件，也不拿空画布撑满。
- 切换任务时右栏重新列出新当前任务的文件夹，同时清掉上一任务的画布、预览与主进程 `openedRaster`；新对话仍不清影像和结果。
- 文件夹里点选影像只经 sidecar `/scene/open` + `/preview` 生成预览并自动切到「核对画布」；它**不是**「设为计算来源」，不会写入主进程 `openedRaster`，也不会进入 `/index/compute` 的开算路径。
- 开算来源来自「文件 → 打开影像…」后在方案卡上确认，或来自对话里 `@` 明确引用当前任务文件；成功写出真实结果后右栏自动切到核对画布。结果写到当前任务 `results/`，文件夹页列出任务目录真实文件与已登记图层，不扫描预览缓存。
- sidecar 新增 `POST /layer/list` 与 `POST /layer/register`：前者返回图层注册表和三类目录的真实文件，后者调用 `tasks.register_layer`，只登记路径，不复制、移动或覆盖原始影像。打开任务时可用已有的 `register_discovered_layers` 补登记任务 `input/results` 中未登记的 GeoTIFF，范围不含工作区根和预览缓存。
- 选取普通文件夹导入任务时，`POST /task/import-folder` 在工作区新建任务并调用 `register_discovered_layers(..., extra_roots=[源文件夹])`，只把源路径写入任务 `layers.json`；右栏文件夹页会把已登记图层与任务目录文件合并展示。源文件夹已有 `task.json` 时直接打开，不重复建任务。

主进程、preload 与渲染进程只传递 sidecar DTO，不写 `task.json`、`layers.json` 或对话文件。sidecar 在 `ThreadingHTTPServer` 外围用一把全局任务写锁串行化任务 JSON 的读改写。

### 核对画布手势（切片 A4）

- **滚轮缩放**：在画布 viewport 内滚动会拦截页面滚动，并围绕指针位置缩放；缩放基准是「适应窗口」，范围与旧桌面 `PreviewCanvas` 一致，为 **8%–4000%**（`0.08`–`40.0`）。
- **按住拖平移**：只响应 viewport 内的主键拖动；开放手形提示可拖，按住后变为闭合手形。`eaaedb3a` 删除的平移按钮没有加回来，顶栏仍是单行 `[−] [+] [适应]`。
- **适应**：把相对缩放重置为 100%，清空平移，影像重新居中适应 viewport；`+` / `−` 以 1.25 倍为一档。
- **状态集中**：缩放、平移与适应基准都在 `renderer/canvas-view.js` 的同一个 `CanvasView` 里；左右分屏、滑动对比与真实结果图共用同一套变换，两张图始终应用相同的 `transform`。
- **预览尺寸诚实**：sidecar 快视图默认最长边从 1024 提高到 **2048**，仍按 `out_shape` / 分块读取写出 PNG，不把整幅影像转成 Python list；超过 2048 的源影像会在画井 HUD 标注「预览 · 非原始分辨率」，悬停可看到实际预览尺寸与源影像尺寸，避免把放大后的快视图误认为全分辨率像素。
- **比例尺随缩放**：底部比例尺按影像像元地面分辨率和当前画布缩放选 1/2/5 的整数距离（如 100 m、500 m、1 km），条宽随距离反算；投影坐标系直接读像元大小，经纬度坐标系按影像中心纬度近似换算为米并在悬停说明。没有 CRS 或像元大小时如实写「无地理参考」。
- **鹰眼随视口**：右上角鹰眼框不再写死 CSS，而是按当前缩放和平移计算视口在整幅影像中的位置与大小；放大后框变小，平移后框跟着移动。

### 分屏与滑动对比（切片 B5）

- **两种模式**：顶栏「对比」进入或退出对比；「分屏 / 滑动」按钮在同一行内切换模式。分屏左右并排，滑动在同一视口内拖动分割线；两种模式都不增加平移按钮。
- **左右语义**：滑动对比左侧显示本次结果、右侧显示来源快照；分割线默认 50%，拖动范围夹在 **5%–95%**，并带可点手柄和 `ew-resize` 水平拖动光标。
- **来源快照**：结果写入时把当时的 `sourceLayerId`、来源文件名和已有来源快视图冻结进 `liveResult`；对比只读这份快照，不用后续的 `openedRaster` / `viewingRaster` / 场景方案卡来改写来源，也不为对比重新整幅读取原始影像。
- **手势共用**：对比态下滚轮缩放、按住拖平移和顶栏 `−` / `+` / 适应仍作用于同一个 `canvas-view`；分割线命中区优先接管拖动，不会误触发平移。
- **无结果**：对比入口保持禁用；经命令入口触发时只给诚实中文提示，不假装已经进入对比。

## 对话真发、多段历史与 @ 引用（切片 B4 + B2/B3）

- **有模型配置时**：渲染进程只把文本和 `@` 路径交给主进程，主进程转发 sidecar `POST /agent/chat`，由 Python 侧经 OpenAI 兼容接口真发；Node / Electron 不直接发模型 HTTP。没有 `MODEL` 时发送按钮保持禁用并显示中文原因，任务、文件夹、画布和本地指数计算不受影响。
- **指数路径不可绕过**：关键词方案卡固定先于 LLM；对话工具白名单明确排除 `compute_ndvi` / `compute_ndwi` / `compute_evi` / `compute_savi`，也不宣传正射、配准、大气校正等已排除能力。EVI 缺蓝光仍停问，只有用户在方案卡上确认后才走 `IndexService`。
- **回答格式与固定能力说明**：助手回复按安全 Markdown 子集渲染，支持段落、`-` / `1.` 列表、`**粗体**` 和 `` `行内代码` ``，原始 HTML 与链接保持纯文本。整句问「你能做什么」「你是谁」「介绍一下你自己」等能力/身份问题时，sidecar 直接返回统一中文说明，不调用模型；带具体任务、指数名词或文件名的问题仍交给模型。
- **历史落盘**：用户消息与助手回复由 sidecar 写入当前任务下当前对话；方案卡的可见摘要也写进同一段历史。左栏任务下列出该任务的多段对话，切换时从磁盘重新加载消息；「＋ 新对话」只新建当前任务的对话，不清影像、结果、文件夹页。隔离重启后对话列表与历史仍在。
- **@ 引用**：在作曲框输入 `@` 会经 sidecar/工作区列出当前任务 `input/results/reports` 的真实文件；选中后显示可移除芯片，发送时把路径注入对话或方案卡。若用 `@` 指定了另一景影像，方案卡和 `POST /index/compute` 的每个角色都会同时带路径与波段，并校验路径属于当前任务；不再把所有角色都绑到同一个 `openedRaster`。文件夹里点选仍只是预览，不设开算来源。
- **隐私文案**：像素始终在本地处理，但对话会带上文件路径和元数据，因此界面不再写「计算在本地完成，不上传影像」这种容易误解为“什么都没出本机”的说法。

## 六个评审状态怎么切

产品窗口里**没有**「审阅切换」栏。六个状态只用于对照第二版效果图，入口只保留启动参数和 URL query / hash；产品窗不再响应 `Ctrl/Cmd+1..6` 切态。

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

### 4. 键盘快捷键（已移除）

产品窗**不再**用 `Ctrl/Cmd+1..6` 切换六个评审状态，按数字键不会改动当前状态、已打开影像或结果。评审态只从上面的启动参数和 URL query / hash 进入。

启动参数和 URL query / hash 仍是评审入口，**不是产品界面**。`Escape` 仍用于关闭菜单和对话框，属于正常产品操作。除此之外，产品里只保留正常的「文件 / 视图 / 设置 / 帮助」菜单和对话内操作。

## 对照六张效果图验收

在 `desktop-shell/` 下用隐藏窗口或正常启动逐态核对。建议先看结构，再看细节：

1. **01-empty.png（空态）**：左栏只有「+ 新对话」「任务」和一句空态说明，没有假历史；中栏标题「新对话」，正文「打开一景影像，开始核对」；作曲框占位「也可以先问我能做什么」；右栏默认停在「文件夹」页并显示真实空态「还没有任务。新建任务，或打开一景影像开始；这里会列出任务的 input、results 与 reports 文件。」；窗底按真实模型 / 服务状态显示「未配置模型 · 本地计算服务未就绪」或「未配置模型，可用离线指数指令 · 本地计算服务已连接」。
2. **02-nomodel.png（未配置模型）**：左栏仍只有空态说明，不展示与磁盘任务无关的示意历史；中栏说明已打开 `S2L2A_20260918_Changchun.tif` 且「当前未配置对话模型」；作曲框上方出现「看看植被情况」「看看水体」；右栏显示真彩长春示意图、「真彩 · 源影像」、`拉伸 · 线性 2-98%`、`真彩 · B4/B3/B2`；窗底显示「未配置模型，可用离线指数指令 · 本地计算服务已连接 · 已打开影像」（服务未就绪时如实写未就绪）。
3. **03-plan.png（方案确认）**：中栏先给 NDVI 方案；方案卡四行决策为数据、指数、波段、云掩膜；「计算细节」默认折叠，里面才有公式、DN 还原、`QUANTIFICATION_VALUE`、NoData 和输出路径；主按钮「按 NDVI 开算」，旁边弱文本「调整波段」；下方一行「若要换一种算法，直接在下面说即可。」。
4. **03b-plan-bands.png**：在方案卡下出现「调整波段」面板，红光默认 `B4（665 nm，第 3 波段）`，近红外默认 `B8（842 nm，第 4 波段）`。
5. **04-result.png（结果）**：结果卡标题 NDVI，右侧时间「2026-12-04 14:32，本地」；卡面显示尺寸、有效像元 `13,247,891（95.8%）`、最小/最大 `−0.184 / 0.863`、均值 `0.218`、标准差 `0.146`；植被指数结果快视图与文件夹里再次点开的结果 tif 都用 Vegetation 色带（棕 139,90,43 → 绿 0,200,0）并按有效像元 2%–98% 分位拉伸，NDWI 保持 Water 色带但同样按 2%–98% 拉伸；琥珀警示「未做云掩膜」；保留「不能当作植被覆盖度百分比」；主操作只保留「与来源对比」；「这次用了什么」默认折叠；右栏切到「NDVI · 结果图层」和「伪彩色 · NDVI」。
6. **05-compare.png（分屏核对）**：右栏标题「真彩 · NDVI」，画井左右分屏并分别标「真彩」「NDVI」，工具栏右侧「分屏」变为「退出分屏」；中栏仍是同一张结果卡。

通用检查：

- 菜单只有文件、视图、设置、帮助；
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

sidecar 只监听 `127.0.0.1`，启动后先在 **stdout** 打印一行握手 JSON，之后才惰性导入 rasterio / numpy / `rs_agent`，访问日志仍走 stderr：

```json
{"event":"listening","host":"127.0.0.1","port":43127}
```

Electron 主进程会自动完成这些事：

1. 优先使用环境变量 `RS_AGENT_PYTHON` 指定的 Python；
2. 否则使用仓库 `.venv/bin/python`；
3. 都没有时回退到 `python3`；
4. 以 `sidecar/server.py --host 127.0.0.1 --port 0` 启动，让系统分配空闲端口；
5. 从 sidecar 的 stdout 读取 `{"event":"listening","port":...}`，再轮询 `/health`；
6. 把结果通过 IPC 推给界面。窗底状态栏的 tooltip 和「帮助 → 本地服务状态」会显示已连接或未就绪。

主进程启动时按 **进程环境 > 用户配置 > 仓库 `.env`** 的顺序只补缺失变量；用户配置写在 `app.getPath('userData')/config/model.env`（目录 0700、文件 0600），仓库 `.env` 只作最后兜底，不写回。不引入 python-dotenv；sidecar 的 `/config/model/*` 只处理主进程显式传入的用户文件路径。计算路径仍只使用传入的绝对路径和仓库 `.venv`。

### 模型配置（切片 A1）

「设置 → 模型配置…」打开温润留白样式的对话框，字段对应 `MODEL`、`OPENAI_BASE_URL`、`OPENAI_API_KEY` 与 `RSAGENT_USE_SYSTEM_PROXY`。密钥输入框使用 password，只显示「已配置/未配置」；留空保存不会覆盖已有密钥，清空模型标识则立即禁用发送。界面摘要、`app:info.model`、IPC 响应、日志和状态栏都只给非敏感状态，不回传密钥。未配置 `MODEL` 时状态栏继续写「未配置模型…」，发送按钮禁用；任务、文件夹、画布、离线指令与本地指数计算仍可用。配置不会写入仓库或任务工作区。

### HTTP 接口

所有接口请求与响应都是 JSON。手动验证：

```bash
# 终端一：从仓库根目录启动，端口固定为 43127
./.venv/bin/python desktop-shell/sidecar/server.py --port 43127

# 终端二
curl http://127.0.0.1:43127/health
# {"ok":true,"service":"rs-agent-sidecar","mode":"index-service","pid":...,"time":...}
```

`mode` 已从旧的 `static-smoke` 改为 `index-service`。

#### `POST /config/model/get` / `POST /config/model/save`

模型配置接口必须显式传 `env_path`（Electron 传入用户配置目录）。`get` 返回模型标识、接口地址与 `configured` / `apiKeyConfigured` / `useSystemProxy` 布尔状态；`save` 接受 `model`、`base_url`、`api_key`、`use_system_proxy`，空密钥不覆盖旧密钥，`MODEL` 可写空，保存后目录/文件权限收紧到 0700/0600。响应与日志不回传或打印密钥。

#### `POST /scene/open`

打开并检查一景。`path` 用于单文件；`bands` 用于按角色检查单文件或多文件，只读文件头，不读整幅像元。

```json
{
  "path": "/abs/scene.tif"
}
```

或：

```json
{
  "bands": {
    "red": {"path": "/abs/scene.tif", "band": 3},
    "nir": {"path": "/abs/scene.tif", "band": 4}
  }
}
```

成功时返回 `scene.files[].metadata`（尺寸、CRS、dtype、波段数、NoData、transform、标签等）、`scene.bands[]`，以及按已提供角色判断的 `available_indices`。文件里真正写了的 scale/offset 才以数字返回；未写时 rasterio 的 `1.0/0.0` 按“没有标签”处理，`scale` / `offset` 为 `null`，`scale_offset_present` 为 `false`。坏路径返回 HTTP 400 和 `{"ok":false,"error":"raster_unreadable",...}`。

#### `POST /index/compute`

薄封装 `IndexService.compute`，不另写公式。请求字段：

```json
{
  "index": "evi",
  "bands": {
    "blue": {"path": "/abs/B02.tif", "band": 1},
    "red": {"path": "/abs/B04.tif", "band": 1},
    "nir": {"path": "/abs/B08.tif", "band": 1}
  },
  "roles_confirmed": true,
  "calibration_confirmed": false,
  "metadata": {"product": "sentinel2_l2a", "sentinel_xml": "/abs/MTD_MSIL2A.xml"},
  "output_path": "/abs/results/evi.tif",
  "results_dir": "/abs/results",
  "params": {"g": 2.5, "c1": 6, "c2": 7.5, "soil_l": 1},
  "chunk_size": 512,
  "max_pixels": 250000000
}
```

`bands` 里的每一项还可带 `scale`、`offset`、`product`、`metadata_path`、`metadata_band`。不传系数时，整数 DN 按 openrs 遥感菜单默认 `scale=1`、`offset=0` 直接计算；显式给出整数 DN 的 `scale`/`offset` 时仍必须同时带 `calibration_confirmed: true`。省略 `output_path` 时沿用 `IndexService` 的默认行为，写到 `results/` 下带时间戳和随机后缀的新文件；显式输出与任一输入 `resolve()` 相同会停问，不覆盖输入。默认输出 Float32、NoData `-9999`；EVI 2.5/6/7.5/1、SAVI L=0.5、NDWI 仍为 McFeeters。源影像未声明 NoData 时，参与计算的各角色都为 0 的像元按 NoData `-9999` 写出（EVI、SAVI 与 NDVI 一致）；只有部分波段为 0 的像元仍按公式计算。快视图把 NoData 涂纯黑 `(0,0,0)`，2%–98% 分位只统计有效像元。

成功时返回 `{"ok":true, ...IndexResult.to_dict()}` 并写出真实 GeoTIFF。需要确认时保留 Service 的完整结构：

```json
{
  "ok": false,
  "needs_input": true,
  "reason": "evi_missing_blue",
  "message": "EVI 需要蓝光波段；缺少蓝光时停止询问，不会暗降为 NDVI。",
  "missing": ["blue"],
  "known": {"index": "evi", "provided_roles": ["nir", "red"]}
}
```

波段角色未确认、EVI 缺蓝光、`max_pixels` 超限、不同 CRS、网格冲突且未确认重采样等都由 `IndexService` 返回 `NeedsInput`，sidecar 不会自行推进或暗降为 NDVI。

#### `POST /preview`

直接调用无 Qt 依赖的 `rs_agent.desktop.preview.build_preview`，从真实影像或本次计算结果按目标尺寸降采样，再用 `write_preview_geotiff` 另存新 GeoTIFF。

```json
{
  "source_path": "/abs/results/evi.tif",
  "max_size": 1024,
  "bands": [1],
  "percentiles": [2, 98],
  "results_dir": "/abs/previews",
  "png": true
}
```

`path` 可作为 `source_path` 的别名。省略 `output_path` 时在 `results_dir`（或当前目录 `results/`）下生成唯一文件名；显式 `output_path` 已存在或等于源影像时拒绝覆盖。成功返回 `source_path`、`preview_path`、源尺寸、预览尺寸、波段、拉伸区间等，便于核对预览确实来自该景或该次计算结果。

Chromium 的 `<img>` 不能直接显示 GeoTIFF，因此布尔字段 `"png": true` 会额外写出一份新 PNG（同样在 `results_dir` 下，文件名唯一），并在响应里返回 `preview_png_path`。字符串 `"true"` 不触发这个扩展，保持旧行为。

#### 工作区 / 任务 / 对话

这些接口只做 HTTP 适配，实际落盘始终复用 `rs_agent.desktop.tasks` 与 `rs_agent.desktop.conversations`。`workspace_root` / `task_root` / `task_dir` 都由调用方显式传入；省略 `workspace_root` 时使用与 Qt 对齐的默认工作区根。

```text
POST /workspace/list      {"workspace_root?": "/abs/workspace"}
  -> {"ok":true,"workspace_root":"...","tasks":[{"task_id":...,"name":...,"root":...,"created_at":...}],"warnings":[]}

POST /task/create         {"workspace_root?": "/abs/workspace","name":"任务名","task_id?":"可选"}
  -> {"ok":true,"workspace_root":"...","task":{...},"conversations":[]}

POST /task/delete         {"workspace_root?": "/abs/workspace","task_root":"/abs/task"}
  -> {"ok":true,"mode":"delete|unregister|missing","task_root":"...","write_in_place":false,
      "within_workspace":true,"removed_files":[],"deleted_directory":true}
  # write_in_place 或工作区外任务只移除 task.json / layers.json；工作区内自建目录才递归删除。
  # 工作区根作为 task_root 会返回 400。

POST /workspace/open      {"task_dir":"/abs/workspace/<task_id>"}
  -> {"ok":true,"task":{...},"conversations":[...],"layers":[...],"files_by_kind":{...},"warnings":[]}

POST /layer/list          {"task_root":"/abs/task"}
  -> {"ok":true,"task":{...},"layers":[...],"files_by_kind":{"input":[...],"results":[...],"reports":[...]},"warnings":[]}

POST /layer/register      {"task_root":"/abs/task","path":"/abs/scene.tif","display_name?":"...","role?":"input"}
  -> {"ok":true,"task":{...},"layer":{...},"created":true,"layers":[...]}

POST /conversation/create {"task_root":"/abs/task","title?":"第一段"}
  -> {"ok":true,"task":{...},"conversation":{"conversation_id":...,"title":...,"messages":[],"cards":[]}}

POST /conversation/list   {"task_root":"/abs/task"} -> {"ok":true,"task":{...},"conversations":[...]}
POST /conversation/get    {"task_root":"/abs/task","conversation_id":"..."} -> {"ok":true,"task":{...},"conversation":{...}}
POST /conversation/append {"task_root":"/abs/task","conversation_id":"...","role":"user|assistant","content":"..."}
POST /conversation/cards  {"task_root":"/abs/task","conversation_id":"...","cards":[{"type":"plan",...},{"type":"result",...}]}
  -> {"ok":true,"task":{...},"conversation":{...}}
```

`conversation.cards` 保存方案卡 / 结果卡的恢复快照：方案卡记录指数、角色波段、确认状态；结果卡记录结果 GeoTIFF、预览 PNG 与来源快照路径、统计摘要。旧会话没有 `cards` 字段时按空列表读取；卡片不写入巨大 dataURL，整窗重启后由渲染进程按路径重新读取预览。

`/workspace/list` 只扫描工作区下一层含 `task.json` 的目录；坏目录跳过并写入 `warnings`。`/workspace/open`、`/layer/list` 只扫任务自身，不把工作区根当作额外扫描根；`/layer/list` 会扫任务根这一层和 `input/`、`results/`、`reports/`，不扫描 `previews/`，并在可写任务里补登记新影像、清理已不存在的登记。`/layer/register` 对同一路径去重，只登记路径，不复制、移动或覆盖原始影像。并发任务/对话请求在同一 sidecar 进程内串行执行，避免 `index.json` 被并发读改写覆盖。

sidecar 起不来、健康检查超时或中途退出时，Electron 窗口不会崩溃，静态界面仍可继续显示。

## 测试

离线、无显示环境即可运行：

```bash
cd desktop-shell
npm test
```

sidecar 的计算接口测试在仓库根目录用 pytest 运行：

```bash
QT_QPA_PLATFORM=offscreen ./.venv/bin/pytest -q tests/test_sidecar_service.py
```

测试覆盖：

- 实际拉起 `sidecar/server.py` 并访问 `/health`，断言 `mode === 'index-service'`；
- 打开/检查真实小夹具 GeoTIFF，坏路径明确失败；
- 四个指数经 `/index/compute` 写出真实 GeoTIFF，不覆盖输入，默认结果路径唯一；
- 波段角色未确认、EVI 缺蓝光不暗降、`max_pixels` 超限都返回结构化 `needs_input`；
- `/preview` 从真实景或本次计算结果生成预览，不覆盖源文件；`png: true` 额外写出可显示 PNG；
- 隐藏 Electron 窗口用 `rsAgent.openRaster()` 打开临时夹具 GeoTIFF，断言画布用 sidecar PNG、来源信息用真实文件名，且不是示意静帧；
- 隐藏 Electron 窗口打开不存在的路径，断言出现明确失败态且不把示意静帧当作已打开文件；
- 隐藏 Electron 窗口打开临时浮点反射率夹具，提交 NDVI / NDWI / EVI / SAVI 意图，断言先出方案卡、确认后才计算、结果卡与画布使用本次输出；
- 隐藏窗口派发合成滚轮 / 指针事件，断言画布绕指针缩放、主键拖平移、顶栏 − / + / 适应复位，缩放夹在 8%–4000%，预览与真实结果都可操作；大栅格预览标注「预览 · 非原始分辨率」；
- sidecar 工作区/任务/对话接口用临时 `RS_AGENT_WORKSPACE_ROOT` 跑通：任务目录与 `task.json` / `layers.json` 落盘、多任务枚举、并发对话写锁、坏目录只记 warning；
- 隐藏窗口断言左栏可列多个任务、展开只挂对话；新对话不清已打开影像或结果；无任务开影像才建「未命名任务」，已有任务不重复建；
- 隐藏窗口断言右栏文件夹按 `input/results/reports` 列真实文件并合并已登记图层（打开影像后不复制原件也能看到）；点选只预览并切画布，不写 `openedRaster`；无任务或空「未命名任务」停在文件夹空态；追加第二景不清结果与对话；开算成功后自动切画布；
- 隐藏窗口断言「新建任务」以用户选中文件夹为任务根：任务子目录、`task.json`、对话和结果都落在该文件夹，已有影像只登记原路径、不复制原件，工作区不建镜像；同一文件夹已有 `task.json` 时直接打开；
- 隐藏窗口断言选取没有 `task.json` 的普通文件夹能导入为任务：工作区新建任务、源文件夹不新增文件、任务 `input/` 为空、`layers.json` 只含源绝对路径且文件夹页列出这些影像；已有 `task.json` 的文件夹走打开，不重复导入或改写元数据；
- 隔离重启断言同一工作区再次启动会恢复命名任务，已有任务时打开影像不再建「未命名任务」；切换任务后渲染画布、预览、主进程 `openedRaster` 与旧路径开算请求一起失效，右栏列出新任务文件夹；
- 默认工作区根对齐 `$XDG_DATA_HOME/rs-agent/rs-agent/workspace`，测试覆盖根回传到 DTO，且不使用 Electron userData 或仓库路径；
- EVI 缺蓝光时确认后停问，未确认直接请求计算返回 `band_roles_unconfirmed`，未打开影像时不会拿示意数据开算；
- sidecar 管理器的启动、就绪与停止；
- sidecar 启动失败时不抛异常、不打崩调用方；
- 服务未启动时健康检查返回失败而不是崩溃；
- 六个评审状态由 `renderer/states.js` 统一提供，默认空态；
- 菜单只有文件、视图、设置、帮助，且不再有「指数」菜单或并列的「改用 SAVI / EVI」按钮；
- 六张效果图对应的关键文案、方案卡/结果卡结构、右栏文件夹/画布分段和窗底状态；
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
│   └── server.py             # 本地计算服务：health / scene / index / preview / workspace / task / conversation
├── src/
│   ├── main.js               # Electron 主进程、窗口、IPC、sidecar 生命周期、任务 DTO 转发
│   ├── launch.js             # 启动器：沙箱检测、软件渲染重试、退出码透传
│   ├── launch-utils.js       # 可单测的沙箱判定与参数构造
│   ├── workspace.js          # 与 Qt 对齐的 XDG 工作区根（纯 Node，可单测）
│   ├── preload.js            # 受控暴露窗口控制、sidecar 状态、影像与任务/对话钩子
│   ├── sidecar-client.js     # 纯 Node 的 sidecar JSON HTTP 客户端
│   └── sidecar.js            # 纯 Node sidecar 管理器与健康检查客户端
├── renderer/
│   ├── index.html            # 第二版静态结构与六态共用 DOM、任务命名对话框
│   ├── states.js             # 六个评审状态的唯一清单
│   ├── intent.js             # 关键词意图与波段角色的同一套规则
│   ├── styles.css            # 窗纸色板、三栏布局、任务/对话列表、24px 芯片与画井
│   ├── app.js                # 状态切换、菜单、任务/对话、真实打开、方案确认与结果渲染
│   └── assets/               # 仅用于评审示意态的静帧
└── test/
    ├── smoke.test.js         # 第二版结构/文案与 sidecar 冒烟测试
    ├── launch.test.js        # 沙箱降级、软件渲染重试与启动脚本测试
    ├── scene-open.test.js    # /scene/open + /preview（含 PNG）纯 Node 测试
    ├── live-index.test.js    # 隐藏窗意图 → 方案卡 → /index/compute 真算测试
    ├── open-raster.test.js   # 隐藏窗 IPC 打开真实夹具/失败态测试
    ├── workspace-task.test.js # 工作区/任务/对话 sidecar 接口与并发写锁
    ├── workspace-ui.test.js  # 隐藏窗任务列表、新对话保影像与未命名任务
    ├── workspace-folder.test.js # 右栏文件夹、点选预览与追加影像不清结果
    ├── workspace-restart.test.js # 隔离重启恢复当前任务与切任务清开算来源
    ├── layout-probe.js       # 隐藏窗布局探测脚本
    └── fixture-raster.js     # 测试用临时 GeoTIFF 生成器（含浮点反射率夹具）
```

## 与现有桌面入口的关系

旧 PySide6 桌面保持原样：

```bash
rs-agent-desktop
python -m rs_agent.desktop
```

它们的入口、`pyproject.toml` 中的 `rs-agent-desktop = "rs_agent.desktop.app:main"` 和 `desktop` extra 都没有改动。新壳是独立目录，后续接入真实计算和 WebGL 分块画布后再讨论替换。

## 已知边界

- 评审态里的对话、方案、统计值仍是效果图里的静态示意数据，和刚打开的真实文件无关，并保留「评审示意」标记；
- 打开真实影像后只展示 sidecar 快视图，不在打开流程里计算指数，也不设置 `roles_confirmed`；
- 文件夹点选只预览，不会自动成为开算来源；「设为计算来源」入口本切片不做，开算仍只从方案卡确认进入；
- 计算结果写入当前任务 `results/`；显示快视图写入当前任务 `previews/`，文件夹页不列出、也不登记该目录；
- 关键词意图只做关键词/规则识别，不接大模型；其它自然语言对话在有 `MODEL` 时经 sidecar `/agent/chat` 真发。生成报告、WebGL 分块画布和推送仍不在本片范围，结果卡也不保留报告假入口；
- 核对画布的滚轮缩放与拖平移只是对预览图做 CSS 变换，不代表真实地图引擎；快视图默认 2048 像素，更大的源影像会在 HUD 标注「预览 · 非原始分辨率」；
- 对比 / 分屏 / 滑动都只对齐已生成的快视图与同一套画布手势，不做像素级差值、卷帘统计或真实地图引擎渲染；
- 拖宽核对画布是可用交互，宽度会记在本机 `localStorage`；「视图 → 重置核对画布宽度」可恢复；
- 首版功能仍是 NDVI / NDWI / EVI / SAVI 四个指数，但本切片不把它们做成常驻菜单入口；「帮助」里只做说明。
