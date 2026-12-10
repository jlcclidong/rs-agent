'use strict';

/**
 * 切片 A3：右栏「文件夹 / 核对画布」分段与任务真实文件的隐藏窗验收。
 *
 * 每个进程都用临时 RS_AGENT_WORKSPACE_ROOT，窗口 show:false，不发键鼠。
 * 文件夹夹具全部现场生成，不依赖仓库里的样例大图或用户已有任务。
 */

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { launch } = require('../src/launch');
const { createReflectanceFixture } = require('./fixture-raster');

const ROOT = path.resolve(__dirname, '..');

function captureSink() {
  let text = '';
  return {
    write(chunk) {
      text += String(chunk);
      return true;
    },
    text() {
      return text;
    },
  };
}

function parseWorkspaceResult(output) {
  const line = output
    .split(/\r?\n/)
    .find((item) => item.startsWith('WORKSPACE_RESULT '));
  assert.ok(line, `隐藏窗钩子未输出 WORKSPACE_RESULT：\n${output}`);
  return JSON.parse(line.slice('WORKSPACE_RESULT '.length));
}

async function runWorkspace(steps, { workspaceRoot, configHome } = {}) {
  const work = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-a3-folder-'));
  const root = workspaceRoot || path.join(work, 'workspace');
  // 始终隔离 userData，避免读到开发机上的最近任务（例如用户真实任务）。
  const isolatedConfigHome = configHome || path.join(work, 'config');
  const spec = path.join(work, 'probe.json');
  fs.writeFileSync(spec, JSON.stringify({ steps }), 'utf8');
  const sink = captureSink();
  const env = {
    ...process.env,
    RS_AGENT_WORKSPACE_ROOT: root,
    XDG_CONFIG_HOME: isolatedConfigHome,
  };
  const code = await launch({
    appPath: ROOT,
    userArgs: [`--workspace-probe=${spec}`],
    env,
    stdout: sink,
    stderr: sink,
    forwardSignals: false,
    logger: { info() {}, warn() {}, error() {} },
  });
  fs.rmSync(work, { recursive: true, force: true });
  return { code, output: sink.text(), payload: parseWorkspaceResult(sink.text()) };
}

/**
 * 直接按 tasks.py 的磁盘约定造一个任务，避免为了造夹具再拉一次 Electron。
 */
function seedTask(workspaceRoot, name, taskId) {
  const root = path.join(workspaceRoot, taskId);
  for (const directory of ['input', 'results', 'reports', 'conversations']) {
    fs.mkdirSync(path.join(root, directory), { recursive: true });
  }
  const metadata = {
    task_id: taskId,
    name,
    root,
    created_at: new Date().toISOString(),
  };
  fs.writeFileSync(path.join(root, 'task.json'), `${JSON.stringify(metadata, null, 2)}\n`, 'utf8');
  fs.writeFileSync(path.join(root, 'layers.json'), '{"layers":[]}\n', 'utf8');
  return root;
}

/**
 * 按 conversations.py 的磁盘约定造一段已有对话，索引和正文都要有，
 * 这样左栏与正文都能像真实历史一样被读出来。
 */
function seedConversation(taskRoot, title, conversationId) {
  const timestamp = new Date().toISOString();
  const conversation = {
    conversation_id: conversationId,
    title,
    created_at: timestamp,
    updated_at: timestamp,
    messages: [
      { role: 'user', content: '你看看植被情况', created_at: timestamp },
      {
        role: 'assistant',
        content: '这是已有对话正文，首开影像不应清掉。',
        created_at: timestamp,
      },
    ],
  };
  fs.writeFileSync(
    path.join(taskRoot, 'conversations', `${conversationId}.json`),
    `${JSON.stringify(conversation, null, 2)}\n`,
    'utf8',
  );
  fs.writeFileSync(
    path.join(taskRoot, 'conversations', 'index.json'),
    `${JSON.stringify({
      conversations: [{
        conversation_id: conversationId,
        title,
        created_at: timestamp,
        updated_at: timestamp,
        message_count: conversation.messages.length,
      }],
    }, null, 2)}\n`,
    'utf8',
  );
  return conversation;
}

test('文件夹页按 input/results/reports 列真实文件；点选只预览并切到画布，不设开算来源', {
  timeout: 240000,
}, async (t) => {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-a3-list-'));
  t.after(() => fs.rmSync(base, { recursive: true, force: true }));
  const workspaceRoot = path.join(base, 'workspace');
  const taskRoot = seedTask(workspaceRoot, '文件夹核对任务', 'task-a3-list');

  const input = createReflectanceFixture(path.join(taskRoot, 'input', 'scene-in.tif'));
  const result = path.join(taskRoot, 'results', 'scene-out.tif');
  fs.copyFileSync(input, result);
  const report = path.join(taskRoot, 'reports', '核对说明.txt');
  fs.writeFileSync(report, '这是一份真实报告文件，不是示意数据。\n', 'utf8');

  const run = await runWorkspace([
    { type: 'workspace' },
    { type: 'folderList' },
    { type: 'folderSelect', path: input },
    {
      type: 'computeDirect',
      request: {
        index: 'ndvi',
        sourcePath: input,
        confirmed: true,
        bands: { red: { band: 3 }, nir: { band: 4 } },
      },
    },
  ], { workspaceRoot });
  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);

  const before = run.payload.steps[0].snapshot;
  assert.equal(before.currentTaskName, '文件夹核对任务');
  assert.equal(before.rightPaneMode, 'folder', '默认应停在文件夹页');
  assert.equal(before.folderPaneVisible, true);
  assert.equal(before.canvasPaneVisible, false);

  const listing = run.payload.steps[1].snapshot;
  assert.equal(listing.folderEmptyVisible, false, '有真实文件时不应再显示空态');
  assert.equal(listing.folderPaneVisible, true);
  assert.equal(listing.folderGroupCount, 3, '应同时出现 input / results / reports 三组');
  assert.deepEqual(listing.folderListing.input, [input]);
  assert.deepEqual(listing.folderListing.results, [result]);
  assert.deepEqual(listing.folderListing.reports, [report]);
  assert.equal(listing.folderItemCount, 3);

  const preview = run.payload.steps[2];
  assert.equal(preview.response.ok, true, `点选预览应成功：${JSON.stringify(preview.response)}`);
  const afterSelect = preview.snapshot;
  assert.equal(afterSelect.rightPaneMode, 'canvas', '点选文件后应自动切到核对画布');
  assert.equal(afterSelect.canvasPaneVisible, true);
  assert.equal(afterSelect.folderPaneVisible, false);
  assert.equal(afterSelect.viewingRasterPath, input, '画布应显示被点选文件的快视图');
  assert.equal(afterSelect.previewOnly, true, '点选是预览态');
  assert.equal(afterSelect.openedRasterPath, '', '点选不得写入开算来源');
  assert.equal(afterSelect.openState, 'preview', '主进程没有把这景设成已打开来源');
  assert.equal(afterSelect.sceneSrcKind, 'data-url');

  const computed = run.payload.steps[3];
  assert.equal(computed.response.ok, false);
  assert.equal(computed.response.needs_input, true);
  assert.equal(computed.response.reason, 'raster_not_opened',
    '文件夹点选不是开算来源，直接 compute 应停问');
  assert.equal(computed.snapshot.openedRasterPath, '');
  assert.equal(run.payload.computeRequests.length, 1);
  assert.equal(run.payload.computeRequests[0].roles_confirmed, true);
});

test('没有任务或空的未命名任务默认停在文件夹空态，不编造假文件或空画布', {
  timeout: 240000,
}, async (t) => {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-a3-empty-'));
  t.after(() => fs.rmSync(base, { recursive: true, force: true }));
  const workspaceRoot = path.join(base, 'workspace');

  const run = await runWorkspace([
    { type: 'workspace' },
    { type: 'taskCreate', name: '未命名任务' },
    { type: 'folderList' },
  ], { workspaceRoot });
  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);

  const withoutTask = run.payload.steps[0].snapshot;
  assert.equal(withoutTask.currentTaskId, '');
  assert.equal(withoutTask.rightPaneMode, 'folder');
  assert.equal(withoutTask.folderPaneVisible, true);
  assert.equal(withoutTask.canvasPaneVisible, false);
  assert.equal(withoutTask.folderEmptyVisible, true);

  const created = run.payload.steps[1];
  assert.equal(created.response.ok, true);
  const task = created.response.task;
  for (const directory of ['input', 'results', 'reports', 'conversations']) {
    const entries = fs.readdirSync(path.join(task.root, directory));
    assert.deepEqual(entries, [], `${directory}/ 不应有假文件`);
  }
  assert.equal(created.snapshot.currentTaskName, '未命名任务');
  assert.equal(created.snapshot.rightPaneMode, 'folder', '空的未命名任务仍停在文件夹页');
  assert.equal(created.snapshot.folderEmptyVisible, true);
  assert.equal(created.snapshot.canvasPaneVisible, false);

  const listed = run.payload.steps[2].snapshot;
  assert.equal(listed.folderEmptyVisible, true);
  assert.equal(listed.folderItemCount, 0);
  assert.equal(listed.folderGroupCount, 0, '空任务不伪造三类文件组');
});

test('文件夹点选 tif 先切画布显示加载；连续点两个文件只保留最后一次', {
  timeout: 240000,
}, async (t) => {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-a3-folder-loading-'));
  t.after(() => fs.rmSync(base, { recursive: true, force: true }));
  const workspaceRoot = path.join(base, 'workspace');
  const taskRoot = seedTask(workspaceRoot, '加载动画任务', 'task-loading');
  const first = createReflectanceFixture(path.join(taskRoot, 'input', 'first.tif'));
  const second = createReflectanceFixture(path.join(taskRoot, 'input', 'second.tif'));
  const missing = path.join(taskRoot, 'input', '已经被删掉.tif');

  const run = await runWorkspace([
    { type: 'taskSelect', taskId: 'task-loading' },
    { type: 'folderList' },
    { type: 'folderClickPending', path: first },
    { type: 'folderClickPending', path: second },
    { type: 'folderWait' },
    { type: 'folderSelect', path: missing },
  ], { workspaceRoot });
  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);

  const listed = run.payload.steps[1].snapshot;
  assert.equal(listed.folderItemCount, 2);

  const firstClick = run.payload.steps[2].snapshot;
  assert.equal(firstClick.rightPaneMode, 'canvas', '点击后应立即切到核对画布');
  assert.equal(firstClick.canvasPaneVisible, true);
  assert.equal(firstClick.canvasLoadingVisible, true, '预览返回前应显示加载动画');
  assert.equal(firstClick.canvasLoadingPath, first);
  assert.match(firstClick.canvasLoadingText, /正在加载/);

  const secondClick = run.payload.steps[3].snapshot;
  assert.equal(secondClick.rightPaneMode, 'canvas');
  assert.equal(secondClick.canvasLoadingVisible, true);
  assert.equal(secondClick.canvasLoadingPath, second, '连续点击时以最后一次点击为准');

  const settled = run.payload.steps[4].snapshot;
  assert.equal(settled.canvasLoadingVisible, false, '预览完成后应结束加载动画');
  assert.equal(settled.viewingRasterPath, second, '只显示最后一次点击的预览');
  assert.equal(settled.previewOnly, true);

  const failed = run.payload.steps[5];
  assert.equal(failed.response.ok, false, '不存在的文件应明确失败');
  assert.match(failed.response.message || '', /不存在|不可访问|无法读取/);
  assert.equal(failed.snapshot.canvasLoadingVisible, false, '失败后也必须结束加载动画');
  assert.match(failed.snapshot.toastText || '', /不存在|不可访问|无法读取/);
});

test('刷新真实扫描任务根、input、results、reports，补登记根影像并清掉失效登记', {
  timeout: 240000,
}, async (t) => {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-a3-folder-refresh-'));
  t.after(() => fs.rmSync(base, { recursive: true, force: true }));
  const workspaceRoot = path.join(base, 'workspace');
  const taskRoot = seedTask(workspaceRoot, '刷新扫描任务', 'task-refresh');
  const inputScene = createReflectanceFixture(path.join(taskRoot, 'input', 'input.tif'));
  const rootScene = createReflectanceFixture(path.join(taskRoot, '根目录影像.tif'));
  const resultScene = path.join(taskRoot, 'results', 'result.tif');
  fs.copyFileSync(inputScene, resultScene);
  const report = path.join(taskRoot, 'reports', '说明.txt');
  fs.writeFileSync(report, '真实报告\n', 'utf8');
  const previewScene = createReflectanceFixture(
    path.join(taskRoot, 'previews', 'session', 'display.tif'),
  );
  const missing = path.join(taskRoot, 'input', '已经被用户删掉.tif');
  fs.writeFileSync(
    path.join(taskRoot, 'layers.json'),
    `${JSON.stringify({
      layers: [{
        layer_id: 'stale-layer',
        path: missing,
        display_name: '已经被用户删掉.tif',
        role: 'input',
        added_at: new Date().toISOString(),
      }],
    }, null, 2)}\n`,
    'utf8',
  );

  const run = await runWorkspace([
    { type: 'taskSelect', taskId: 'task-refresh' },
    { type: 'folderList' },
    { type: 'folderList' },
  ], { workspaceRoot });
  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);

  const listed = run.payload.steps[2].snapshot;
  assert.deepEqual(listed.folderListing.input.sort(), [rootScene, inputScene].sort(),
    '任务根这一层和 input/ 的影像都应出现在输入组');
  assert.deepEqual(listed.folderListing.results, [resultScene]);
  assert.deepEqual(listed.folderListing.reports, [report]);
  assert.equal(
    listed.folderListing.input.includes(previewScene)
      || listed.folderListing.results.includes(previewScene),
    false,
    'previews/ 不得出现在文件夹列表',
  );
  assert.equal(listed.folderRefreshInHead, true, '重画后刷新按钮仍在「文件夹」标题旁');
  assert.equal(listed.folderRefreshInResults, false, '刷新按钮不得被移回结果分组');

  const layers = JSON.parse(fs.readFileSync(path.join(taskRoot, 'layers.json'), 'utf8')).layers;
  const layerPaths = layers.map((layer) => path.resolve(layer.path));
  assert.ok(layerPaths.includes(path.resolve(rootScene)), '根目录影像应补登记');
  assert.ok(layerPaths.includes(path.resolve(inputScene)), 'input/ 影像应补登记');
  assert.ok(layerPaths.includes(path.resolve(resultScene)), 'results/ 影像应按结果补登记');
  assert.equal(layerPaths.includes(path.resolve(missing)), false, '失效登记应被移除');
  assert.equal(layerPaths.includes(path.resolve(previewScene)), false,
    'previews/ 不得登记为可开算影像');
  assert.equal(fs.existsSync(inputScene), true, '清理登记不得删除磁盘影像');
  assert.equal(fs.existsSync(previewScene), true, 'previews/ 里的显示缓存不得被删除');
});

test('没有当前任务时点选预览失败，且不写 userData 全局预览缓存', {
  timeout: 240000,
}, async (t) => {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-a3-preview-no-task-'));
  t.after(() => fs.rmSync(base, { recursive: true, force: true }));
  const workspaceRoot = path.join(base, 'workspace');
  const configHome = path.join(base, 'config');
  const fixture = createReflectanceFixture(path.join(base, 'scenes', 'no-task.tif'));

  const run = await runWorkspace([
    { type: 'workspace' },
    { type: 'preview', path: fixture },
  ], { workspaceRoot, configHome });
  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);

  const before = run.payload.steps[0].snapshot;
  assert.equal(before.currentTaskId, '');
  const preview = run.payload.steps[1].response;
  assert.equal(preview.ok, false, '没有当前任务时不应生成显示预览');
  assert.match(preview.message || '', /还没有当前任务|previews/);

  const hasPreviewCacheDir = (directory) => {
    if (!fs.existsSync(directory)) {
      return false;
    }
    for (const entry of fs.readdirSync(directory, { withFileTypes: true })) {
      if (!entry.isDirectory()) {
        continue;
      }
      if (entry.name === 'previews' || hasPreviewCacheDir(path.join(directory, entry.name))) {
        return true;
      }
    }
    return false;
  };
  assert.equal(hasPreviewCacheDir(configHome), false,
    '没有任务时不得回落到 userData/previews 全局缓存');
});

test('同一任务追加第二景不清结果与对话；确认开算后自动切到核对画布', {
  timeout: 240000,
}, async (t) => {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-a3-append-'));
  t.after(() => fs.rmSync(base, { recursive: true, force: true }));
  const workspaceRoot = path.join(base, 'workspace');
  const scenes = path.join(base, 'scenes');
  const firstScene = createReflectanceFixture(path.join(scenes, 'scene-a.tif'));
  const secondScene = createReflectanceFixture(path.join(scenes, 'scene-b.tif'));

  const run = await runWorkspace([
    { type: 'taskCreate', name: '追加影像任务' },
    { type: 'conversationCreate', title: '保留这段对话' },
    { type: 'open', path: firstScene },
    { type: 'intent', text: '看看植被情况' },
    { type: 'rightPane', mode: 'folder' },
    { type: 'planCalibrationConfirm', options: { confirmed: true } },
    { type: 'confirm' },
    { type: 'open', path: secondScene },
  ], { workspaceRoot });
  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);

  const steps = run.payload.steps;
  const conversation = steps[1].snapshot;
  const conversationId = conversation.currentConversationId;
  assert.ok(conversationId, '应已创建一段真实对话');

  const afterResult = steps[6].snapshot;
  assert.equal(afterResult.hasLiveResult, true);
  assert.equal(afterResult.resultVisible, true);
  assert.equal(afterResult.resultIndex, 'ndvi');
  assert.equal(afterResult.rightPaneMode, 'canvas', '写出真实结果后右栏应自动切到核对画布');
  assert.equal(afterResult.currentConversationId, conversationId);
  assert.match(afterResult.liveText, /已按确认的方案算完 NDVI/);
  const conversationCount = afterResult.conversationItems.length;

  const afterSecondOpen = steps[7].snapshot;
  assert.equal(afterSecondOpen.taskRowCount, 1, '同一任务追加影像不得新建任务');
  assert.equal(afterSecondOpen.currentTaskName, '追加影像任务');
  assert.equal(afterSecondOpen.hasLiveResult, true, '追加第二景不得清掉真结果');
  assert.equal(afterSecondOpen.liveResultRetained, true);
  assert.equal(afterSecondOpen.resultVisible, true);
  assert.equal(afterSecondOpen.resultCount, 1, '追加第二景不得删除或隐藏旧结果卡');
  assert.equal(afterSecondOpen.resultOutputPath, afterResult.resultOutputPath);
  assert.equal(afterSecondOpen.currentConversationId, conversationId, '追加第二景不得清掉当前对话');
  assert.equal(afterSecondOpen.conversationItems.length, conversationCount);
  assert.equal(afterSecondOpen.liveText, afterResult.liveText, '追加第二景不得清空对话正文');
  assert.equal(afterSecondOpen.openedRasterPath, secondScene, '后一次打开可作为后续方案卡的数据源');
  assert.equal(afterSecondOpen.viewingRasterPath, secondScene);
  assert.equal(afterSecondOpen.previewOnly, false);
  assert.equal(afterSecondOpen.rightPaneMode, 'canvas');

  // 打开第二景确实追加进任务图层，但源影像没有被复制或移动。
  const taskRoot = afterSecondOpen.currentTaskRoot;
  const layers = JSON.parse(fs.readFileSync(path.join(taskRoot, 'layers.json'), 'utf8')).layers;
  const paths = layers.map((layer) => layer.path);
  assert.ok(paths.includes(firstScene), '第一景应已登记进任务');
  assert.ok(paths.includes(secondScene), '第二景应追加登记进任务');
  assert.ok(fs.existsSync(firstScene));
  assert.ok(fs.existsSync(secondScene));
  assert.deepEqual(fs.readdirSync(path.join(taskRoot, 'input')), [], '登记不应复制源影像到 input/');
  assert.equal(run.payload.computeRequests.length, 1);
});

test('已有任务首次打开影像保留对话正文与左栏对话', {
  timeout: 240000,
}, async (t) => {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-a3-first-open-'));
  t.after(() => fs.rmSync(base, { recursive: true, force: true }));
  const workspaceRoot = path.join(base, 'workspace');
  const configHome = path.join(base, 'config');
  const taskRoot = seedTask(workspaceRoot, '已有对话任务', 'task-existing');
  const conversation = seedConversation(taskRoot, '历史对话应保留', 'conv-existing');
  const fixture = createReflectanceFixture(path.join(base, 'scenes', 'scene-a.tif'));

  const run = await runWorkspace([
    { type: 'workspace' },
    { type: 'taskSelect', taskId: 'task-existing' },
    { type: 'conversationOpen', conversationId: conversation.conversation_id },
    { type: 'open', path: fixture },
  ], { workspaceRoot, configHome });
  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);

  const steps = run.payload.steps;
  const beforeOpen = steps[2].snapshot;
  assert.equal(beforeOpen.currentConversationId, conversation.conversation_id);
  assert.match(beforeOpen.liveText, /这是已有对话正文/);
  assert.ok(
    beforeOpen.conversationItems.some((item) => item.id === conversation.conversation_id),
    '已有对话应出现在左栏',
  );

  const afterOpen = steps[3].snapshot;
  assert.equal(afterOpen.openState, 'opened');
  assert.equal(afterOpen.openedRasterPath, fixture);
  assert.equal(afterOpen.taskRowCount, 1, '同一任务首次打开影像不得新建任务');
  assert.equal(afterOpen.currentTaskName, '已有对话任务');
  assert.equal(
    afterOpen.currentConversationId,
    conversation.conversation_id,
    '同任务首次打开影像不得清掉当前对话',
  );
  assert.match(
    afterOpen.liveText,
    /这是已有对话正文/,
    '同任务首次打开影像不得清空对话正文',
  );
  assert.ok(afterOpen.conversationItems.length > 0, '同任务首次打开影像后左栏仍应列出对话');
  assert.ok(
    afterOpen.conversationItems.some((item) => item.id === conversation.conversation_id),
    '同任务首次打开影像后左栏仍应包含原对话',
  );
  assert.equal(afterOpen.hasLiveResult, beforeOpen.hasLiveResult);
});

test('打开影像后文件夹页列出已登记图层，且不复制原件到 input/', {
  timeout: 240000,
}, async (t) => {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-folder-open-'));
  t.after(() => fs.rmSync(base, { recursive: true, force: true }));
  const workspaceRoot = path.join(base, 'workspace');
  const fixture = createReflectanceFixture(path.join(base, 'scenes', 'opened-scene.tif'));

  const run = await runWorkspace([
    { type: 'open', path: fixture },
    { type: 'folderList' },
    { type: 'rightPane', mode: 'folder' },
  ], { workspaceRoot });
  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);

  const steps = run.payload.steps;
  const opened = steps[0].snapshot;
  assert.equal(opened.openState, 'opened');
  const taskRoot = opened.currentTaskRoot;
  assert.ok(taskRoot, '打开影像后应有当前任务');
  assert.equal(opened.folderItemCount, 1, '打开成功后应自动刷新文件夹页，无需手动切页');

  // 打开成功但文件夹仍为空，就是用户报告的真实失败语义。
  const listed = steps[1].snapshot;
  assert.equal(listed.folderEmptyVisible, false, '打开影像后文件夹页不应仍是空态');
  assert.ok(listed.folderListing, '文件夹页应拿到图层与目录合并后的列表');
  assert.ok(
    listed.folderListing.registered.includes(fixture),
    `已登记图层应出现在文件夹页：${JSON.stringify(listed.folderListing)}`,
  );
  assert.ok(
    listed.folderListing.input.includes(fixture),
    '打开的外部影像应按 input 角色归入文件夹「输入」组',
  );
  assert.equal(listed.folderItemCount, 1, '同一路径不应重复列出');

  const visibleFolder = steps[2].snapshot;
  assert.equal(visibleFolder.rightPaneMode, 'folder');
  assert.equal(visibleFolder.folderPaneVisible, true);
  assert.equal(visibleFolder.folderItemCount, 1, '切到文件夹页仍能看到这张影像');

  // 只登记路径：源文件仍在原处，任务 input/ 里没有复制品或符号链接。
  assert.ok(fs.existsSync(fixture), '打开影像不得移动或删除源文件');
  const layers = JSON.parse(fs.readFileSync(path.join(taskRoot, 'layers.json'), 'utf8')).layers;
  assert.ok(
    layers.some((layer) => path.resolve(layer.path) === path.resolve(fixture)),
    'layers.json 应保存该影像路径',
  );
  assert.deepEqual(
    fs.readdirSync(path.join(taskRoot, 'input')),
    [],
    '登记图层不得把源影像复制或链接进 input/',
  );
});
