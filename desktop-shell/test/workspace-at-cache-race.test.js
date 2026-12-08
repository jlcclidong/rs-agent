'use strict';

/**
 * @ 候选缓存与竞态：切任务、打开影像后候选必须对应当前任务；
 * 旧任务的 layer:list 晚返回时不得覆盖当前任务刚刷好的列表。
 *
 * 全部通过 src/launch.js 拉起真实隐藏 Electron 窗口（--workspace-probe），
 * 不向 DISPLAY 发送键鼠；夹具与工作区都在临时目录里。
 */

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { spawnSync } = require('node:child_process');
const { launch } = require('../src/launch');
const { createReflectanceFixture, pythonPath } = require('./fixture-raster');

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

async function runWorkspace(steps, options = {}) {
  const base = options.base || fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-at-race-'));
  const workspaceRoot = options.workspaceRoot || path.join(base, 'workspace');
  const configHome = options.configHome || path.join(base, 'config');
  fs.mkdirSync(configHome, { recursive: true });
  const emptyEnv = path.join(base, 'empty.env');
  fs.writeFileSync(emptyEnv, '', 'utf8');
  const spec = path.join(base, 'probe.json');
  fs.writeFileSync(spec, JSON.stringify({ steps }), 'utf8');
  const sink = captureSink();
  const env = {
    ...process.env,
    RS_AGENT_WORKSPACE_ROOT: workspaceRoot,
    XDG_CONFIG_HOME: configHome,
    RS_AGENT_MODEL_CONFIG_PATH: path.join(configHome, 'model.env'),
    RS_AGENT_PROJECT_ENV_PATH: emptyEnv,
    ...(options.env || {}),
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
  return {
    code,
    output: sink.text(),
    base,
    workspaceRoot,
    payload: parseWorkspaceResult(sink.text()),
  };
}

function createWorkspaceTask(workspaceRoot, taskId, name) {
  fs.mkdirSync(workspaceRoot, { recursive: true });
  const script = [
    'from rs_agent.desktop.tasks import create_task',
    `create_task(${JSON.stringify(workspaceRoot)}, ${JSON.stringify(name)}, task_id=${JSON.stringify(taskId)})`,
  ].join('\n');
  const result = spawnSync(pythonPath(), ['-c', script], {
    cwd: path.resolve(ROOT, '..'),
    encoding: 'utf8',
  });
  assert.equal(result.status, 0, `创建测试任务失败：${result.stderr || result.stdout}`);
  return path.join(workspaceRoot, taskId);
}

test('隐藏窗：切任务后 @ 候选跟着当前任务走，不残留上一任务文件', {
  timeout: 240000,
}, async (t) => {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-at-switch-'));
  t.after(() => fs.rmSync(base, { recursive: true, force: true }));
  const workspaceRoot = path.join(base, 'workspace');
  const taskA = createWorkspaceTask(workspaceRoot, 'task-at-a', '任务甲');
  const taskB = createWorkspaceTask(workspaceRoot, 'task-at-b', '任务乙');
  const sceneA = createReflectanceFixture(path.join(taskA, 'input', 'scene-a1.tif'));
  const sceneB = createReflectanceFixture(path.join(taskB, 'input', 'scene-b1.tif'));

  const run = await runWorkspace([
    { type: 'taskOpen', taskRoot: taskA },
    { type: 'listMentions', query: 'scene-' },
    { type: 'taskOpen', taskRoot: taskB },
    { type: 'listMentions', query: 'scene-' },
    { type: 'taskOpen', taskRoot: taskA },
    { type: 'listMentions', query: 'scene-' },
  ], { workspaceRoot });
  t.after(() => fs.rmSync(run.base, { recursive: true, force: true }));
  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);

  const steps = run.payload.steps;
  assert.equal(steps.length, 6, `步骤数量不符：\n${run.output}`);

  const inA = steps[1].snapshot;
  assert.equal(inA.currentTaskId, 'task-at-a');
  assert.ok(inA.mentionCandidates.includes(sceneA), '任务甲 @ 应看到甲自己的影像');
  assert.equal(inA.mentionCandidates.includes(sceneB), false, '任务甲 @ 不能看到任务乙影像');

  const inB = steps[3].snapshot;
  assert.equal(inB.currentTaskId, 'task-at-b');
  assert.ok(inB.mentionCandidates.includes(sceneB), '切到任务乙后 @ 必须看到乙的影像');
  assert.equal(inB.mentionCandidates.includes(sceneA), false, '切到任务乙后 @ 不能残留甲影像');

  const backA = steps[5].snapshot;
  assert.equal(backA.currentTaskId, 'task-at-a');
  assert.ok(backA.mentionCandidates.includes(sceneA), '切回任务甲后 @ 应重新看到甲的影像');
  assert.equal(backA.mentionCandidates.includes(sceneB), false, '切回任务甲后 @ 不能残留乙影像');
});

test('隐藏窗：旧任务的 @ 候选响应晚返回时不覆盖当前任务列表', {
  timeout: 240000,
}, async (t) => {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-at-stale-'));
  t.after(() => fs.rmSync(base, { recursive: true, force: true }));
  const workspaceRoot = path.join(base, 'workspace');
  const taskA = createWorkspaceTask(workspaceRoot, 'task-race-a', '竞态甲');
  const taskB = createWorkspaceTask(workspaceRoot, 'task-race-b', '竞态乙');
  const sceneA = createReflectanceFixture(path.join(taskA, 'input', 'scene-a1.tif'));
  const sceneB = createReflectanceFixture(path.join(taskB, 'input', 'scene-b1.tif'));

  const run = await runWorkspace([
    { type: 'taskOpen', taskRoot: taskA },
    // 打开影像会让 @ 缓存失效，确保下一步 command mention 真的发起一次 IPC。
    { type: 'open', path: sceneA },
    // 拖慢任务甲的 layer:list，让响应落在切到任务乙之后。
    { type: 'setDelay', layers: 600 },
    { type: 'command', command: 'mention' },
    // 任务乙的图层读取恢复即时，先刷出乙自己的候选。
    { type: 'setDelay', layers: 0 },
    { type: 'taskOpen', taskRoot: taskB },
    { type: 'listMentions', query: 'scene-' },
    // 等任务甲那条过期响应返回；它不能再写当前（任务乙）的候选。
    { type: 'wait', ms: 900 },
    { type: 'listMentions', query: 'scene-' },
  ], { workspaceRoot });
  t.after(() => fs.rmSync(run.base, { recursive: true, force: true }));
  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);

  const steps = run.payload.steps;
  assert.equal(steps.length, 9, `步骤数量不符：\n${run.output}`);

  const inB = steps[6].snapshot;
  assert.equal(inB.currentTaskId, 'task-race-b');
  assert.ok(inB.mentionCandidates.includes(sceneB), '任务乙 @ 应看到乙的影像');
  assert.equal(inB.mentionCandidates.includes(sceneA), false, '任务乙 @ 不能出现甲影像');

  const afterStale = steps[8].snapshot;
  assert.equal(afterStale.currentTaskId, 'task-race-b');
  assert.ok(afterStale.mentionCandidates.length > 0, '过期响应回来后任务乙候选不能被清空');
  assert.ok(afterStale.mentionCandidates.includes(sceneB), '过期响应不能覆盖乙刚刷好的列表');
  assert.equal(
    afterStale.mentionCandidates.includes(sceneA),
    false,
    '任务甲迟到的图层列表不得挂到任务乙的 @ 候选上',
  );
});

test('隐藏窗：加载中再次打开 @ 共用飞行中请求，不返回过期空列表', {
  timeout: 240000,
}, async (t) => {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-at-inflight-'));
  t.after(() => fs.rmSync(base, { recursive: true, force: true }));
  const workspaceRoot = path.join(base, 'workspace');
  const taskA = createWorkspaceTask(workspaceRoot, 'task-inflight-a', '并发甲');
  const sceneA = createReflectanceFixture(path.join(taskA, 'input', 'scene-a1.tif'));

  const run = await runWorkspace([
    { type: 'taskOpen', taskRoot: taskA },
    // 打开影像失效缓存，再用延迟让第一次 @ 加载停在飞行中。
    { type: 'open', path: sceneA },
    { type: 'setDelay', layers: 500 },
    { type: 'command', command: 'mention' },
    { type: 'listMentions', query: 'scene-' },
    { type: 'setDelay', layers: 0 },
  ], { workspaceRoot });
  t.after(() => fs.rmSync(run.base, { recursive: true, force: true }));
  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);

  const steps = run.payload.steps;
  assert.equal(steps.length, 6, `步骤数量不符：\n${run.output}`);

  const concurrent = steps[4].snapshot;
  assert.equal(concurrent.currentTaskId, 'task-inflight-a');
  assert.equal(concurrent.mentionMenuVisible, true, '并发打开 @ 时菜单应可见');
  assert.ok(
    concurrent.mentionCandidates.includes(sceneA),
    '已有请求飞行中时第二次打开 @ 应等它完成并返回真实候选，而不是空列表',
  );
});

test('隐藏窗：@ 加载中切任务，旧任务过期返回不得把已关菜单重新打开为空列表', {
  timeout: 240000,
}, async (t) => {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-at-switch-race-'));
  t.after(() => fs.rmSync(base, { recursive: true, force: true }));
  const workspaceRoot = path.join(base, 'workspace');
  const taskA = createWorkspaceTask(workspaceRoot, 'task-switch-race-a', '切任务甲');
  const taskB = createWorkspaceTask(workspaceRoot, 'task-switch-race-b', '切任务乙');
  const sceneA = createReflectanceFixture(path.join(taskA, 'input', 'scene-a1.tif'));
  const sceneB = createReflectanceFixture(path.join(taskB, 'input', 'scene-b1.tif'));

  const run = await runWorkspace([
    { type: 'taskOpen', taskRoot: taskA },
    // 打开影像失效任务甲的 @ 缓存，确保 command mention 真的发起一次延迟 IPC。
    { type: 'open', path: sceneA },
    { type: 'setDelay', layers: 600 },
    { type: 'command', command: 'mention' },
    { type: 'setDelay', layers: 0 },
    // 任务甲的 layer:list 仍在飞行中时切到任务乙；resetMentions 会关掉菜单。
    { type: 'taskOpen', taskRoot: taskB },
    // 等任务甲的过期响应返回；wait 带回快照，不能再用 listMentions（会重新打开菜单）。
    { type: 'wait', ms: 900 },
    { type: 'listMentions', query: 'scene-' },
  ], { workspaceRoot });
  t.after(() => fs.rmSync(run.base, { recursive: true, force: true }));
  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);

  const steps = run.payload.steps;
  assert.equal(steps.length, 8, `步骤数量不符：\n${run.output}`);

  const afterStale = steps[6].snapshot;
  assert.equal(afterStale.currentTaskId, 'task-switch-race-b');
  assert.equal(
    afterStale.mentionMenuVisible,
    false,
    '旧任务的过期加载返回后不得把已被 resetMentions 关掉的菜单重新打开',
  );
  assert.equal(
    afterStale.mentionCandidates.includes(sceneA),
    false,
    '旧任务候选不得写成任务甲的列表',
  );
  assert.equal(
    afterStale.mentionMenuVisible && afterStale.mentionCandidates.length === 0,
    false,
    '不能出现空菜单可见而任务乙实际有文件的状态',
  );

  const inB = steps[7].snapshot;
  assert.equal(inB.currentTaskId, 'task-switch-race-b');
  assert.equal(inB.mentionMenuVisible, true, '切到任务乙后再开 @ 应正常打开');
  assert.ok(inB.mentionCandidates.includes(sceneB), '切到任务乙后 @ 必须看到乙的影像');
  assert.equal(inB.mentionCandidates.includes(sceneA), false, '切到任务乙后 @ 不能看到甲影像');
});

test('隐藏窗：@ 加载中打开任务外影像，菜单不得变空且须含新登记影像', {
  timeout: 240000,
}, async (t) => {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-at-open-race-'));
  t.after(() => fs.rmSync(base, { recursive: true, force: true }));
  const workspaceRoot = path.join(base, 'workspace');
  const taskRoot = createWorkspaceTask(workspaceRoot, 'task-open-race', '加载中开影像');
  const inside = createReflectanceFixture(path.join(taskRoot, 'input', 'scene-inside.tif'));
  // 外部影像放在任务目录与工作区之外；打开时只登记绝对路径，不复制。
  const outside = createReflectanceFixture(path.join(base, 'external', 'scene-outside.tif'));

  const run = await runWorkspace([
    { type: 'taskOpen', taskRoot },
    // 拖慢任务内 layer:list，让打开外部影像的登记/失效落在本次 @ 加载完成之前。
    { type: 'setDelay', layers: 3000 },
    { type: 'command', command: 'mention' },
    { type: 'open', path: outside },
    { type: 'setDelay', layers: 0 },
    // 等首次加载的过期响应返回并按当前任务重拉。
    { type: 'wait', ms: 3800 },
  ], { workspaceRoot });
  t.after(() => fs.rmSync(run.base, { recursive: true, force: true }));
  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);

  const steps = run.payload.steps;
  assert.equal(steps.length, 6, `步骤数量不符：\n${run.output}`);

  const afterLoad = steps[5].snapshot;
  assert.equal(afterLoad.currentTaskId, 'task-open-race');
  assert.equal(afterLoad.mentionMenuVisible, true, '@ 加载中打开外部影像后菜单仍应保持打开');
  assert.ok(
    afterLoad.mentionCandidates.length > 0,
    '打开外部影像使缓存失效后必须重拉，不能留下空菜单',
  );
  assert.ok(afterLoad.mentionCandidates.includes(inside), '重拉后的候选必须包含任务内影像');
  assert.ok(
    afterLoad.mentionCandidates.includes(outside),
    '重拉后的候选必须包含刚登记的任务外影像',
  );
});

