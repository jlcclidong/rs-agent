'use strict';

/**
 * 隐藏 Electron 窗口里的任务 / 对话 / 影像生命周期验收。
 *
 * 通过 --workspace-probe 拉起真实主进程与 sidecar，但不 show 窗口、不发键鼠。
 * 工作区根用临时 RS_AGENT_WORKSPACE_ROOT，避免污染用户真实任务目录。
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

async function runWorkspace(steps) {
  const work = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-a2-ui-'));
  const workspaceRoot = path.join(work, 'workspace');
  const configHome = path.join(work, 'config');
  fs.mkdirSync(configHome, { recursive: true });
  const spec = path.join(work, 'probe.json');
  fs.writeFileSync(spec, JSON.stringify({ steps }), 'utf8');
  const sink = captureSink();
  const code = await launch({
    appPath: ROOT,
    userArgs: [`--workspace-probe=${spec}`],
    env: {
      ...process.env,
      RS_AGENT_WORKSPACE_ROOT: workspaceRoot,
      // userData（recent-tasks.json、模型配置）必须指向临时目录，避免旧任务污染断言。
      XDG_CONFIG_HOME: configHome,
    },
    stdout: sink,
    stderr: sink,
    forwardSignals: false,
    logger: { info() {}, warn() {}, error() {} },
  });
  return {
    code,
    output: sink.text(),
    work,
    workspaceRoot,
    payload: parseWorkspaceResult(sink.text()),
  };
}

test('隐藏窗：多个任务列出且展开只挂对话；无任务开影像建未命名任务，已有任务不重复建', {
  timeout: 180000,
}, async (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-a2-fixture-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const fixture = createReflectanceFixture(path.join(dir, 'reflectance-4band.tif'));

  const run = await runWorkspace([
    { type: 'taskCreate', name: '任务甲' },
    { type: 'taskCreate', name: '任务乙' },
    { type: 'conversationCreate', title: '乙的第一段' },
    { type: 'conversationCreate', title: '乙的第二段' },
    { type: 'open', path: fixture },
    { type: 'conversationCreate', title: '影像之后的新对话' },
    { type: 'intent', text: '看看植被情况' },
    { type: 'planCalibrationConfirm', options: { confirmed: true } },
    { type: 'confirm' },
    { type: 'conversationCreate', title: '结果之后的新对话' },
    { type: 'workspace' },
  ]);
  t.after(() => fs.rmSync(run.work, { recursive: true, force: true }));
  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);

  const steps = run.payload.steps;
  const firstTask = steps[0].response;
  assert.equal(firstTask.ok, true);
  assert.equal(firstTask.task.name, '任务甲');
  for (const directory of ['input', 'results', 'reports', 'conversations']) {
    assert.ok(fs.statSync(path.join(firstTask.task.root, directory)).isDirectory());
  }

  const afterTwo = steps[1].snapshot;
  assert.equal(afterTwo.taskRowCount, 2, '左栏应同时看见两个任务');
  assert.deepEqual(new Set(afterTwo.taskNames), new Set(['任务甲', '任务乙']));
  assert.equal(afterTwo.currentTaskName, '任务乙', '当前任务应高亮');
  assert.equal(afterTwo.taskRailEmptyVisible, false);

  const afterConversations = steps[3].snapshot;
  assert.equal(afterConversations.conversationItems.length, 2, '当前任务下应挂两段对话');
  assert.ok(afterConversations.conversationItems.every((item) => item.taskId === afterTwo.currentTaskId));
  assert.doesNotMatch(afterConversations.taskListText, /\.tif/i, '任务列表下不应挂影像');

  const afterOpen = steps[4].snapshot;
  assert.equal(afterOpen.openState, 'opened');
  assert.equal(afterOpen.openedRasterPath, fixture);
  assert.equal(afterOpen.sceneSrcKind, 'data-url');
  assert.equal(afterOpen.taskRowCount, 2, '已有任务时打开影像不能再建任务');
  assert.doesNotMatch(afterOpen.taskListText, /reflectance-4band\.tif/i);

  const afterNewChat = steps[5].snapshot;
  assert.equal(afterNewChat.openState, 'opened', '新对话不得清掉已打开影像');
  assert.equal(afterNewChat.openedRasterPath, fixture);
  assert.equal(afterNewChat.sceneSrcKind, 'data-url');
  assert.equal(afterNewChat.conversationItems.length, 3, '新对话应挂到当前任务下');
  assert.equal(afterNewChat.taskRowCount, 2, '新对话不能新建任务');
  assert.notEqual(afterNewChat.currentConversationId, afterConversations.currentConversationId);

  const afterResult = steps[8].snapshot;
  assert.equal(afterResult.hasLiveResult, true, '确认后应有真实结果');
  assert.equal(afterResult.resultPaneVisible, true);
  assert.equal(afterResult.resultSrcKind, 'data-url');

  const afterResultChat = steps[9].snapshot;
  assert.equal(afterResultChat.hasLiveResult, false, '新对话不得沿用上一段对话的 liveResult');
  assert.equal(afterResultChat.resultPaneVisible, false);
  assert.equal(afterResultChat.openState, 'opened');
  assert.equal(afterResultChat.openedRasterPath, fixture);
  assert.equal(afterResultChat.conversationItems.length, 4);

  const workspace = steps[10];
  assert.equal(workspace.info.workspace_root, run.workspaceRoot);
  assert.equal(workspace.listing.workspace_root, run.workspaceRoot);
  assert.equal(workspace.listing.tasks.length, 2);
  assert.notEqual(workspace.info.workspace_root, path.join(run.work, 'rs-agent-desktop-shell'));
});

test('隐藏窗：没有任务时打开影像才建「未命名任务」，再次打开不新建', {
  timeout: 180000,
}, async (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-a2-unnamed-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const fixture = createReflectanceFixture(path.join(dir, 'scene.tif'));

  const run = await runWorkspace([
    { type: 'workspace' },
    { type: 'open', path: fixture },
    { type: 'open', path: fixture },
  ]);
  t.after(() => fs.rmSync(run.work, { recursive: true, force: true }));
  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);

  const before = run.payload.steps[0].snapshot;
  assert.equal(before.taskRowCount, 0);
  assert.equal(before.taskRailEmptyVisible, true);
  assert.equal(before.newChatDisabled, true);

  const firstOpen = run.payload.steps[1].snapshot;
  assert.equal(firstOpen.openState, 'opened');
  assert.equal(firstOpen.taskRowCount, 1);
  assert.deepEqual(firstOpen.taskNames, ['未命名任务']);
  assert.equal(firstOpen.currentTaskName, '未命名任务');
  assert.equal(firstOpen.newChatDisabled, false);

  const secondOpen = run.payload.steps[2].snapshot;
  assert.equal(secondOpen.taskRowCount, 1, '已有任务时打开影像不能再建第二个任务');
  assert.equal(secondOpen.currentTaskName, '未命名任务');

  const tasks = fs.readdirSync(run.workspaceRoot, { withFileTypes: true })
    .filter((entry) => entry.isDirectory());
  assert.equal(tasks.length, 1);
  const taskRoot = path.join(run.workspaceRoot, tasks[0].name);
  assert.ok(fs.existsSync(path.join(taskRoot, 'task.json')));
  for (const directory of ['input', 'results', 'reports', 'conversations']) {
    assert.ok(fs.statSync(path.join(taskRoot, directory)).isDirectory());
  }
});
