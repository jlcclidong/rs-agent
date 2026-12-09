'use strict';

/**
 * P0-3：外部已登记图层在 @、聊天、开算三处一致放行。
 *
 * 菜单打开任务目录外的 GeoTIFF 时只把绝对路径登记进当前任务 layers.json，
 * 不复制进 input/。本文件用真实隐藏 Electron 窗口验证：
 *   - 打开后 @ 候选能刷新看到这景已登记外部影像；
 *   - @ 选中后能出方案卡并确认开算；
 *   - 结果只落在发起任务 results/，源影像哈希不变。
 *
 * 窗口始终 show:false，不向 DISPLAY 发送键鼠；夹具全部在临时目录生成，
 * 绝不写入任务目录外的用户数据或 /home/li/test_cc。
 */

const test = require('node:test');
const assert = require('node:assert/strict');
const crypto = require('node:crypto');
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

function hashFile(filePath) {
  return crypto.createHash('sha256').update(fs.readFileSync(filePath)).digest('hex');
}

function listTifs(directory) {
  const found = [];
  if (!directory || !fs.existsSync(directory)) {
    return found;
  }
  for (const entry of fs.readdirSync(directory, { withFileTypes: true })) {
    const full = path.join(directory, entry.name);
    if (entry.isDirectory()) {
      found.push(...listTifs(full));
    } else if (/\.tiff?$/i.test(entry.name)) {
      found.push(full);
    }
  }
  return found;
}

async function runWorkspace(steps, options = {}) {
  const base = options.base || fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-external-'));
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

test('隐藏窗：打开任务外影像后 @ 刷新可见，@ 选中确认开算，结果落任务 results 且源文件不变', {
  timeout: 240000,
}, async (t) => {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-external-layer-'));
  t.after(() => fs.rmSync(base, { recursive: true, force: true }));
  const workspaceRoot = path.join(base, 'workspace');
  const taskRoot = createWorkspaceTask(workspaceRoot, 'task-external', '外部图层任务');
  // 任务内先放一景，确保打开外部影像前 @ 候选非空、缓存真的会被建立。
  const inside = createReflectanceFixture(path.join(taskRoot, 'input', 'scene-inside.tif'));
  // 外部影像在任务目录与工作区之外；打开菜单只登记绝对路径，不复制。
  const outsideDir = path.join(base, 'external');
  const outside = createReflectanceFixture(path.join(outsideDir, 'scene-outside.tif'));
  const outsideHash = hashFile(outside);

  const run = await runWorkspace([
    { type: 'taskOpen', taskRoot },
    // 打开前先读一次 @：缓存里只有任务内影像。
    { type: 'listMentions', query: 'scene-' },
    { type: 'open', path: outside },
    // 打开成功即登记外部路径并失效 @ 缓存；这里不能再返回打开前的旧列表。
    { type: 'listMentions', query: 'scene-outside' },
    { type: 'listMentions', query: 'scene-inside' },
    { type: 'addMention', path: outside },
    { type: 'submitComposer', text: '看看植被情况' },
    { type: 'planCalibrationConfirm', options: { confirmed: true } },
    { type: 'confirmStart' },
    { type: 'actionFinish' },
  ], { workspaceRoot });
  t.after(() => fs.rmSync(run.base, { recursive: true, force: true }));
  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);

  const steps = run.payload.steps;
  assert.equal(steps.length, 10, `步骤数量不符：\n${run.output}`);

  const beforeOpen = steps[1].snapshot;
  assert.ok(beforeOpen.mentionCandidates.includes(inside), '打开前 @ 应能看到任务内影像');
  assert.equal(beforeOpen.mentionCandidates.includes(outside), false, '打开前 @ 不应看到任务外影像');

  const afterOpen = steps[3].snapshot;
  assert.equal(afterOpen.openState, 'opened');
  assert.equal(afterOpen.mentionMenuVisible, true);
  assert.ok(afterOpen.mentionCandidates.includes(outside), '打开后 @ 必须刷新看到已登记外部影像');
  const stillInside = steps[4].snapshot;
  assert.ok(stillInside.mentionCandidates.includes(inside), '原有任务内分组不能丢');

  const added = steps[5].snapshot;
  assert.deepEqual(added.mentionChips, [outside], '@ 应能选中已登记外部路径');

  const plan = steps[6].snapshot;
  assert.equal(plan.planVisible, true, '@ 外部影像应能出方案卡');
  assert.equal(plan.planIndex, 'ndvi');
  assert.equal(plan.planConfirmDisabled, true, '浮点缺 scale/offset 时确认前不能开算');
  assert.equal(plan.planCalibrationNeeded, true);
  assert.match(plan.planText, /scene-outside\.tif/, '方案卡来源应是外部影像');
  const planSource = steps[6].snapshot.planRoles?.[0]?.path || '';
  assert.equal(planSource, outside, '角色行应指向已登记外部影像');

  const clarified = steps[7].snapshot;
  assert.equal(clarified.planCalibrationConfirmed, true);
  assert.equal(clarified.planConfirmDisabled, false, '已登记外部影像确认定标方式后应可开算');

  const result = steps[7].snapshot;
  assert.equal(result.resultVisible, true, '确认门禁后应直接开算并出现真实结果卡');
  assert.equal(steps[8].snapshot.resultVisible, true, '重复点确认按钮不应再写第二份结果');
  assert.equal(steps[9].snapshot.resultVisible, true);
  assert.equal(result.resultIndex, 'ndvi');
  assert.ok(result.resultOutputPath, '结果卡必须带本次输出路径');
  assert.equal(
    path.dirname(result.resultOutputPath),
    path.join(taskRoot, 'results'),
    '结果只能落在发起任务 results/',
  );
  assert.notEqual(path.resolve(result.resultOutputPath), path.resolve(outside));
  assert.deepEqual(listTifs(path.join(taskRoot, 'results')), [result.resultOutputPath]);
  assert.equal(hashFile(outside), outsideHash, '源影像哈希必须保持不变');

  const compute = run.payload.computeRequests;
  assert.equal(compute.length, 1);
  assert.equal(compute[0].sourcePath, outside);
  assert.equal(compute[0].task_root, taskRoot);
  assert.equal(compute[0].results_dir, path.dirname(result.resultOutputPath));
  for (const item of Object.values(compute[0].bands)) {
    assert.equal(item.path, outside, '逐角色路径也应放行已登记外部影像');
  }
});

test('隐藏窗：未登记外部影像不能成为 @ 候选，也不能直接作为开算来源', {
  timeout: 240000,
}, async (t) => {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-external-unreg-'));
  t.after(() => fs.rmSync(base, { recursive: true, force: true }));
  const workspaceRoot = path.join(base, 'workspace');
  const taskRoot = createWorkspaceTask(workspaceRoot, 'task-unregistered', '未登记任务');
  const outside = createReflectanceFixture(path.join(base, 'outside', 'unregistered.tif'));

  const run = await runWorkspace([
    { type: 'taskOpen', taskRoot },
    { type: 'listMentions', query: 'unregistered' },
    {
      type: 'computeDirect',
      request: {
        index: 'ndvi',
        sourcePath: outside,
        confirmed: true,
        taskRoot,
        taskId: 'task-unregistered',
        bands: {
          red: { path: outside, band: 3 },
          nir: { path: outside, band: 4 },
        },
      },
    },
  ], { workspaceRoot });
  t.after(() => fs.rmSync(run.base, { recursive: true, force: true }));
  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);

  const steps = run.payload.steps;
  assert.equal(steps[1].snapshot.mentionCandidates.includes(outside), false, '未登记外部影像不应进 @ 候选');

  const response = steps[2].response;
  assert.equal(response.ok, false);
  assert.equal(response.needs_input, true);
  assert.equal(response.reason, 'raster_not_opened', '未登记外部影像不能绕过开算来源校验');
  assert.deepEqual(listTifs(path.join(taskRoot, 'results')), [], '未登记时不得写出结果');
});
