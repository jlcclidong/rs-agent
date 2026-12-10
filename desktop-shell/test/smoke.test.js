'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const net = require('node:net');
const path = require('node:path');
const readline = require('node:readline');
const { spawn, spawnSync } = require('node:child_process');
const { createSidecar, probeHealth } = require('../src/sidecar');

const ROOT = path.resolve(__dirname, '..');
const SIDECAR = path.join(ROOT, 'sidecar', 'server.py');

function pythonPath() {
  if (process.env.RS_AGENT_PYTHON) {
    return process.env.RS_AGENT_PYTHON;
  }
  const venv = path.resolve(ROOT, '..', '.venv', 'bin', 'python');
  return fs.existsSync(venv) ? venv : 'python3';
}

function waitForListening(proc, timeoutMs = 6000) {
  return new Promise((resolve, reject) => {
    let settled = false;
    const timer = setTimeout(() => {
      if (!settled) {
        settled = true;
        reject(new Error('sidecar 启动超时'));
      }
    }, timeoutMs);
    const lines = readline.createInterface({ input: proc.stdout });
    lines.on('line', (line) => {
      if (settled) {
        return;
      }
      try {
        const message = JSON.parse(line);
        if (message.event === 'listening' && Number.isInteger(message.port)) {
          settled = true;
          clearTimeout(timer);
          resolve(message);
        }
      } catch {
        // sidecar 可能先打印别的日志，忽略非 JSON 行。
      }
    });
    proc.once('error', (err) => {
      if (!settled) {
        settled = true;
        clearTimeout(timer);
        reject(err);
      }
    });
    proc.once('exit', (code) => {
      if (!settled) {
        settled = true;
        clearTimeout(timer);
        reject(new Error(`sidecar 提前退出：${code}`));
      }
    });
  });
}

function closedPort() {
  return new Promise((resolve, reject) => {
    const server = net.createServer();
    server.once('error', reject);
    server.listen(0, '127.0.0.1', () => {
      const { port } = server.address();
      server.close(() => resolve(port));
    });
  });
}

test('sidecar 健康检查端点可在无显示环境下访问', async (t) => {
  const proc = spawn(pythonPath(), [SIDECAR, '--host', '127.0.0.1', '--port', '0'], {
    stdio: ['ignore', 'pipe', 'pipe'],
  });
  t.after(() => {
    if (!proc.killed) {
      proc.kill('SIGTERM');
    }
  });

  const listening = await waitForListening(proc);
  assert.equal(listening.host, '127.0.0.1');
  assert.ok(listening.port > 0);

  const result = await probeHealth(listening.port, { timeout: 2000 });
  assert.equal(result.ok, true);
  assert.equal(result.payload.service, 'rs-agent-sidecar');
  assert.equal(result.payload.mode, 'index-service');
  assert.equal(result.payload.ok, true);
});

test('sidecar 管理器能启动、就绪并停止', async (t) => {
  const manager = createSidecar({
    pythonPath: pythonPath(),
    logger: { info() {}, warn() {} },
  });
  t.after(() => manager.stop());

  const ready = await new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error('等待 sidecar 就绪超时')), 9000);
    const off = manager.onStatusChange((status) => {
      if (status.state === 'ready') {
        clearTimeout(timer);
        off();
        resolve(status);
      } else if (status.state === 'failed') {
        clearTimeout(timer);
        off();
        reject(new Error(status.detail));
      }
    });
    manager.start();
  });

  assert.equal(ready.ok, true);
  assert.ok(ready.port > 0);
  assert.match(ready.detail, /已连接/);

  await manager.stop();
  assert.equal(manager.getStatus().state, 'stopped');
});

test('sidecar 启动失败不会抛出，也不会打崩调用方', async () => {
  const manager = createSidecar({
    spawnImpl: () => {
      throw new Error('模拟：找不到 Python');
    },
    logger: { info() {}, warn() {} },
  });
  assert.doesNotThrow(() => manager.start());
  const status = manager.getStatus();
  assert.equal(status.state, 'failed');
  assert.equal(status.ok, false);
  assert.match(status.detail, /静态预览/);
});

test('健康检查在服务未启动时返回失败而不是抛异常', async () => {
  const port = await closedPort();
  const result = await probeHealth(port, { timeout: 400 });
  assert.equal(result.ok, false);
  assert.ok(result.error);
});

test('六个评审状态由同一份清单提供，默认空态', () => {
  const states = require('../renderer/states');
  assert.deepEqual(states.STATES, [
    'empty',
    'nomodel',
    'plan',
    'plan-bands',
    'result',
    'compare',
  ]);
  assert.equal(states.DEFAULT_STATE, 'empty');
  assert.equal(states.normalizeState('plan-bands'), 'plan-bands');
  assert.equal(states.normalizeState('不存在'), 'empty');
  assert.equal(states.stateMatches('scene', 'result'), true);
  assert.equal(states.stateMatches('resultlike', 'plan'), false);
  assert.equal(states.stateMatches('compare', 'compare'), true);
  assert.equal(states.LABELS.compare, '分屏核对');
  // 方案确认态必须同时显示用户气泡。
  assert.equal(states.stateMatches('userturn', 'plan'), true);
  assert.equal(states.stateMatches('userturn', 'plan-bands'), true);
  assert.equal(states.stateMatches('userturn', 'result'), true);
  assert.equal(states.stateMatches('userturn', 'compare'), true);
  assert.equal(states.stateMatches('userturn', 'empty'), false);
});

test('plan 态显示用户气泡，水体走独立 NDWI 方案卡', () => {
  const states = require('../renderer/states');
  assert.ok(states.GROUPS.userturn.includes('plan'), 'userturn 必须包含 plan');

  const html = fs.readFileSync(path.join(ROOT, 'renderer', 'index.html'), 'utf8');
  const vegStart = html.indexOf('<article class="turn" data-states="userturn" data-index="ndvi">');
  const waterStart = html.indexOf('<article class="turn" data-states="userturn" data-index="ndwi">');
  assert.ok(vegStart >= 0, '缺少 NDVI 用户气泡');
  assert.ok(waterStart > vegStart, '缺少 NDWI 用户气泡');
  const vegBlock = html.slice(vegStart, waterStart);
  const waterBlock = html.slice(waterStart, html.indexOf('</article>', waterStart));
  assert.ok(vegBlock.includes('看看植被情况'));
  assert.ok(waterBlock.includes('看看水体'));
  assert.equal(waterBlock.includes('看看植被情况'), false);

  const ndwiStart = html.indexOf('<article class="turn" data-states="planlike" data-index="ndwi">');
  assert.ok(ndwiStart > 0, '缺少独立 NDWI 方案卡');
  const ndwi = html.slice(ndwiStart, html.indexOf('</article>', ndwiStart));
  for (const text of [
    'NDWI，看水体',
    '绿光 B3（560 nm），近红外 B8（842 nm）',
    '本次不做云掩膜',
    'NDWI = (Green − NIR) / (Green + NIR)（McFeeters）',
    'results/NDWI_S2L2A_20260918_Changchun.tif',
    '点「按 NDWI 开算」才会开始计算，不会自动开算。',
    '按 NDWI 开算',
    '调整波段',
    'data-command="run-ndwi"',
    'data-command="adjust-bands"',
  ]) {
    assert.ok(ndwi.includes(text), `NDWI 方案卡缺少：${text}`);
  }
  assert.equal(ndwi.includes('NDVI，看绿度'), false, 'NDWI 方案卡不应套用 NDVI 指数文案');
  assert.equal(ndwi.includes('data-command="run-ndvi"'), false, 'NDWI 卡不应出现 NDVI 开算按钮');

  const green = /<select id="bandGreen">\s*<option>([^<]+)<\/option>/.exec(ndwi);
  const nir = /<select id="bandNirNdwi">\s*<option>([^<]+)<\/option>/.exec(ndwi);
  assert.ok(green, 'NDWI 缺少绿光波段选择');
  assert.ok(nir, 'NDWI 缺少近红外波段选择');
  assert.match(green[1], /^B3（560 nm/);
  assert.match(nir[1], /^B8（842 nm/);

  const app = fs.readFileSync(path.join(ROOT, 'renderer', 'app.js'), 'utf8');
  const runStart = app.indexOf("case 'run-ndwi':");
  const nextCase = app.indexOf("case 'adjust-bands':", runStart);
  assert.ok(runStart > 0 && nextCase > runStart, 'app.js 缺少 run-ndwi 分支');
  const runBlock = app.slice(runStart, nextCase);
  assert.ok(runBlock.includes('尚未接入'));
  assert.equal(runBlock.includes("setState('result'"), false, 'run-ndwi 不应切到 NDVI 结果态');
  assert.ok(app.includes("case 'intent-water':"));
  assert.ok(app.includes("setIndexMode('ndwi')"));
  assert.equal(app.includes('同一景的方案示意'), false, '不应再提示水体方案沿用 NDVI 示意');
});

test('两套调整波段面板都随 plan-bands 展开，且不再用滚到底露出', () => {
  const html = fs.readFileSync(path.join(ROOT, 'renderer', 'index.html'), 'utf8');
  const app = fs.readFileSync(path.join(ROOT, 'renderer', 'app.js'), 'utf8');

  for (const id of ['bandRed', 'bandNir', 'bandGreen', 'bandNirNdwi']) {
    assert.ok(html.includes(`id="${id}"`), `缺少波段选择 ${id}`);
    assert.ok(app.includes(`document.getElementById('${id}')`), `app.js 未绑定 ${id}`);
  }
  // 展开后应靠收紧后的默认布局同时露出气泡与波段，而不是滚到底。
  assert.equal(app.includes('revealPlanBands'), false, '不应再保留滚到底的 revealPlanBands');
  assert.equal(app.includes('chatScroll.scrollTop = chatScroll.scrollHeight'), false,
    '不应再用 scrollTop = scrollHeight 把气泡滚出对话区');

  const ndwiStart = html.indexOf('<article class="turn" data-states="planlike" data-index="ndwi">');
  const ndwi = html.slice(ndwiStart, html.indexOf('</article>', ndwiStart));
  assert.ok(ndwi.includes('data-states="planbands"'), 'NDWI 波段面板应随 plan-bands 展开');
  assert.ok(ndwi.includes('aria-label="调整波段"'));
});

test('主界面按第二版结构组织，菜单为文件、视图、设置、帮助', () => {
  const html = fs.readFileSync(path.join(ROOT, 'renderer', 'index.html'), 'utf8');
  const rendererApp = fs.readFileSync(path.join(ROOT, 'renderer', 'app.js'), 'utf8');
  const menuLabels = [...html.matchAll(/<button class="menu-trigger"[^>]*>([^<]+)<\/button>/g)]
    .map((match) => match[1]);
  assert.deepEqual(menuLabels, ['文件', '视图', '设置', '帮助']);
  assert.equal(html.includes('data-menu="edit"'), false, '不应再保留空的「编辑」菜单');
  assert.equal(html.includes('data-menu="indices"'), false, '不应再有「指数」菜单');
  assert.equal(html.includes('data-command="placeholder"'), false, '不应再有静态占位入口');
  for (const label of ['撤销', '重做', '复制', '粘贴']) {
    assert.equal(html.includes(`>${label}<`), false, `编辑菜单不应再有「${label}」`);
  }
  assert.equal(rendererApp.includes("case 'placeholder'"), false, '不应再处理静态占位命令');
  assert.equal(rendererApp.includes('该菜单项为静态占位'), false, '不应再弹出静态占位提示');
  const settingsStart = html.indexOf('data-menu="settings"');
  assert.notEqual(settingsStart, -1, '应有「设置」菜单');
  const settingsPop = html.slice(settingsStart, html.indexOf('</div>', settingsStart));
  assert.ok(settingsPop.includes('data-command="model-config"'), '设置菜单应提供模型配置');
  assert.ok(settingsPop.includes('模型配置…'));
  assert.equal(html.includes('data-command="index-savi"'), false, '不应有「改用 SAVI」按钮');
  assert.equal(html.includes('data-command="index-evi"'), false, '不应有「改用 EVI」按钮');
  assert.equal(html.includes('>查看图层<'), false, '结果卡不应有「查看图层」');
  assert.equal(html.includes('>改用 SAVI<'), false, '方案卡不应有并列的「改用 SAVI」按钮');
  assert.equal(html.includes('>改用 EVI<'), false, '方案卡不应有并列的「改用 EVI」按钮');
  assert.equal(html.includes('与真彩分屏'), false, '结果态不应多出第二行分屏按钮');

  const required = [
    '<title>rs-agent</title>',
    '未配置模型 · 本地计算服务未就绪',
    '像素在本地处理；对话时文件路径与元数据会进入模型上下文',
    '打开一景影像，开始核对',
    '打开 GeoTIFF',
    '也可以先问我能做什么',
    '询问这景影像，或 @ 引用图层',
    '打开影像后，这里用来预览画面、核对计算结果。',
    '还没有任务。新建任务，或打开一景影像开始；这里会列出任务的 input、results 与 reports 文件。',
    '按任务目录列真实文件',
    '查看任务文件夹',
    '还没有任务。新建任务，或打开一景影像开始。',
    '新建任务…',
    '打开任务…',
    '当前画布上已打开这景 Sentinel-2 L2A',
    'S2L2A_20260918_Changchun.tif，当前画布上的这一景',
    'NDVI，看绿度',
    '红光 B4（665 nm），近红外 B8（842 nm）',
    '本次不做云掩膜',
    '计算细节',
    'QUANTIFICATION_VALUE',
    'NoData = −9999',
    'results/NDVI_S2L2A_20260918_Changchun.tif',
    '点「按 NDVI 开算」才会开始计算，不会自动开算。',
    '按 NDVI 开算',
    '调整波段',
    '若要换一种算法，直接在下面说即可。',
    '看看植被情况',
    '看看水体',
    'NDVI',
    '2026-12-04 14:32，本地',
    '已按确认的方案算完 NDVI，结果已写入右侧核对画布。',
    '13,247,891',
    '（95.8%）',
    '−0.184 / 0.863',
    '0.218',
    '0.146',
    '未做云掩膜。无效像元 4.2%',
    '不能当作植被覆盖度百分比',
    '与来源对比',
    '这次用了什么',
    '首版支持 NDVI / NDWI / EVI / SAVI',
    '核对画布',
    '拖曳边缘可调宽',
    '快视图 <span id="zoomLabel">100</span>% · <span id="hudResolution">无地理参考</span>',
    '拉伸 · 线性 2-98%（非数据改写）',
    '真彩 · (R,G,B)=B4/B3/B2',
    '伪彩色 · NDVI',
    'NDVI · 结果图层',
    '真彩 · 源影像',
    'EPSG:32651',
    '4096 × 3472',
  ];
  for (const text of required) {
    assert.ok(html.includes(text), `缺少关键文案：${text}`);
  }

  // 状态栏不能再假装模型已就绪；左栏也不能再出现与磁盘任务无关的示意历史。
  assert.equal(html.includes('模型已就绪'), false, '状态栏不应显示「模型已就绪」');
  assert.equal(html.includes('并可生成报告'), false, '结果卡不应承诺生成报告');
  assert.equal(html.includes('生成报告'), false, '不应保留「生成报告」入口');
  assert.equal(html.includes('make-report'), false, '不应保留 make-report 命令');
  assert.equal(html.includes('data-states="history"'), false, '不应再保留 history 组合态');
  assert.equal(html.includes('thread-list'), false, '左栏不应再保留假历史列表');
  for (const fakeThread of ['长春植被情况', '净月潭水体范围', '秋季两期绿度对比', '伊通河岸带']) {
    assert.equal(html.includes(fakeThread), false, `左栏不应再出现示意历史：${fakeThread}`);
  }
  assert.equal(html.includes('model-pill'), false);
  assert.equal(html.includes('sidecarDot'), false);
  assert.equal(html.includes('sidecarText'), false);
  assert.equal(html.includes('长春 · Sentinel-2 L2A</title>'), false, '窗口标题应只是 rs-agent');

  const app = fs.readFileSync(path.join(ROOT, 'renderer', 'app.js'), 'utf8');
  const mainFile = fs.readFileSync(path.join(ROOT, 'src', 'main.js'), 'utf8');
  assert.ok(app.includes('＋ 新对话'), '当前任务下应提供「＋ 新对话」');
  assert.ok(app.includes("case 'new-task':"), '文件菜单应接入新建任务');
  assert.ok(app.includes("case 'open-task':"), '文件菜单应接入打开任务');
  assert.equal(html.includes('data-command="import-folder"'), false,
    '文件菜单不应再保留「导入文件夹」');
  assert.equal(html.includes('导入文件夹…'), false, '文件菜单文案不应再出现「导入文件夹…」');
  assert.equal(app.includes("case 'import-folder':"), false,
    '渲染进程不应再保留可触发的「导入文件夹」菜单命令');
  assert.ok(app.includes('createConversation('), '新对话应经 sidecar 落盘');
  assert.equal(mainFile.includes('打开或导入任务文件夹'), false,
    '「打开任务」对话框不应再声称可以导入');
  assert.ok(mainFile.includes('选择的文件夹不是任务'), '「打开任务」应提示普通文件夹不是任务');
  assert.equal(mainFile.includes("task:import-folder-dialog"), false,
    '主进程不应再保留导入文件夹对话框入口');

  // 刷新按钮固定在「文件夹」标题旁，而不是结果分组或空态里。
  const folderPaneHtml = html.slice(html.indexOf('id="folderPane"'), html.indexOf('id="canvasPane"'));
  assert.ok(folderPaneHtml.includes('id="folderRefreshBtn"'), '刷新按钮应在文件夹页最上方');
  assert.ok(
    folderPaneHtml.indexOf('id="folderRefreshBtn"') < folderPaneHtml.indexOf('<h3>结果</h3>'),
    '刷新按钮不应再挂在结果分组',
  );
  assert.ok(app.includes('canvasLoading'), '核对画布应有点选加载动画节点');

  // 产品窗口内部不应出现审阅切换栏。
  for (const forbidden of ['审阅切换', 'review-dock', 'review-list', '此栏只给评审切换状态']) {
    assert.equal(html.includes(forbidden), false, `产品界面不应包含 ${forbidden}`);
  }
});

test('窗底状态栏由模型、sidecar、影像与真实结果共同驱动', () => {
  const html = fs.readFileSync(path.join(ROOT, 'renderer', 'index.html'), 'utf8');
  const app = fs.readFileSync(path.join(ROOT, 'renderer', 'app.js'), 'utf8');
  const main = fs.readFileSync(path.join(ROOT, 'src', 'main.js'), 'utf8');
  const states = fs.readFileSync(path.join(ROOT, 'renderer', 'states.js'), 'utf8');

  assert.ok(html.includes('id="statusModel"'), '状态栏应有可更新的状态文案节点');
  assert.ok(app.includes('function updateStatusLine()'), '渲染进程应集中更新状态栏');
  assert.ok(app.includes("getInfo()"), '渲染进程应从 app:info 读取模型摘要');
  assert.ok(app.includes('applyModelSummary(info?.model)'), '模型是否配置应来自 app:info');
  assert.ok(app.includes('本地计算服务已连接'), '服务就绪时应有诚实文案');
  assert.ok(app.includes('本地计算服务未就绪'), '服务未就绪时不应写成已连接');
  assert.ok(app.includes('已完成本地 ${liveResult.indexName} 计算'), '真算完成后才写已完成计算');
  assert.ok(app.includes('评审示意 · 不是真实结果'), '评审示意态不能被写成真实结果');
  assert.equal(app.includes('模型已就绪'), false, '未配置模型时不能冒充已就绪');
  assert.equal(app.includes('生成报告'), false, '渲染进程不应保留生成报告入口');
  assert.equal(app.includes('data-live-report'), false, '结果卡动态按钮不应再有报告入口');
  assert.equal(app.includes('thread-list'), false, '渲染进程不应再依赖假历史列表');
  assert.equal(states.includes('history:'), false, 'states.js 不应残留 history 组合名');

  assert.ok(main.includes('model: modelSummary(process.env)'), 'app:info 应提供非敏感模型摘要');
  assert.ok(main.includes('loadStartupEnvironment'), '启动应按优先级补充模型环境');
  assert.ok(main.includes("'model:get-config'"), '主进程应提供模型配置读取 IPC');
  assert.ok(main.includes("'model:save-config'"), '主进程应提供模型配置保存 IPC');
  assert.equal(main.includes('dotenv'), false, '不应引入 dotenv');
  assert.ok(html.includes('评审示意 · 不是真实结果'), '评审静帧仍需保留示意标记');
});

test('画布顶栏是单行紧凑芯片，缩放百分比只在画井里', () => {
  const html = fs.readFileSync(path.join(ROOT, 'renderer', 'index.html'), 'utf8');
  const start = html.indexOf('<div class="toolbar"');
  const end = html.indexOf('<div class="well"');
  assert.ok(start > 0 && end > start, '应能定位画布工具栏');
  const toolbar = html.slice(start, end);

  assert.ok(toolbar.includes('id="zoomOut"'));
  assert.ok(toolbar.includes('id="zoomIn"'));
  assert.ok(toolbar.includes('id="fitBtn"'));
  assert.ok(toolbar.includes('拉伸 · 线性 2-98%（非数据改写）'));
  assert.ok(toolbar.includes('真彩 · (R,G,B)=B4/B3/B2'));
  assert.ok(toolbar.includes('伪彩色 · NDVI'));
  assert.ok(toolbar.includes('id="compareBtn"'));
  assert.ok(toolbar.includes('id="splitBtn"'));
  assert.equal(toolbar.includes('100%'), false, '缩放百分比不应夹在缩放按钮中间');
  assert.ok(html.includes('快视图 <span id="zoomLabel">100</span>% · <span id="hudResolution">无地理参考</span>'));
  assert.ok(html.includes('id="previewFlag"'), '降采样快视图应有诚实标注节点');
  assert.ok(html.includes('预览 · 非原始分辨率'));
  assert.ok(html.includes('显示拉伸不影响数据值'));
  assert.ok(html.includes('<script src="canvas-view.js"></script>'), '缩放/平移状态应集中模块');

  const app = fs.readFileSync(path.join(ROOT, 'renderer', 'app.js'), 'utf8');
  assert.ok(app.includes("'退出分屏'"));
  assert.ok(app.includes('is-split'));
  assert.ok(app.includes('data-states'));
});

test('温润留白色板、紧凑芯片与示意静帧都已落地', () => {
  const css = fs.readFileSync(path.join(ROOT, 'renderer', 'styles.css'), 'utf8').toLowerCase();
  for (const color of [
    '#e5dfd3',
    '#f6f3ec',
    '#fffcf7',
    '#f0ebe3',
    '#efeae1',
    '#1c1a16',
    '#c45e3e',
    '#2a2722',
    '#c9c0b3',
    '#ebe4d6',
    '#f4e6cf',
    '#5a3e22',
    '#eadcd0',
  ]) {
    assert.ok(css.includes(color), `色板缺少 ${color}`);
  }
  assert.ok(css.includes('--canvas-w: 34rem'), '默认画布列宽应为 34rem');
  assert.ok(css.includes('--rail-w: 13.5rem'));
  assert.ok(css.includes('--color-well: #2a2722'));
  assert.ok(css.includes('height: 1.5rem'), '芯片高度应为 24px（1.5rem）');
  assert.ok(css.includes('"noto sans cjk sc"'), '字体应优先 Noto Sans CJK SC');

  for (const name of [
    'scene-truecolor.png',
    'scene-ndvi.png',
    'overview-truecolor.png',
    'overview-ndvi.png',
    'ndvi-colorbar.png',
  ]) {
    const file = path.join(ROOT, 'renderer', 'assets', name);
    assert.ok(fs.existsSync(file), `缺少示意静帧 ${name}`);
    assert.ok(fs.statSync(file).size > 100, `示意静帧为空 ${name}`);
  }

  const html = fs.readFileSync(path.join(ROOT, 'renderer', 'index.html'), 'utf8');
  for (const name of [
    'scene-truecolor.png',
    'scene-ndvi.png',
    'overview-truecolor.png',
    'overview-ndvi.png',
    'ndvi-colorbar.png',
  ]) {
    assert.ok(html.includes(`assets/${name}`), `HTML 未引用 ${name}`);
  }
  assert.equal(html.includes('/home/li/tmp-rsagent-mockups'), false);
});

test('Electron 主进程、preload 与渲染脚本语法正确', () => {
  for (const file of [
    'src/main.js',
    'src/preload.js',
    'src/sidecar.js',
    'renderer/states.js',
    'renderer/canvas-view.js',
    'renderer/persist-cards-generation.js',
    'renderer/app.js',
  ]) {
    const result = spawnSync(process.execPath, ['--check', path.join(ROOT, file)], {
      encoding: 'utf8',
    });
    assert.equal(result.status, 0, `${file} 语法错误：${result.stderr}`);
  }
});
