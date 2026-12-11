'use strict';

/**
 * 隐藏窗验收：说出指数只出方案卡，用户点「按 … 开算」后才真正计算；
 * 角色确实定不下来时停在方案卡补选。
 */

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { launch } = require('../src/launch');
const { createFixtureGeoTiff, createReflectanceFixture } = require('./fixture-raster');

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
  const work = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-direct-probe-'));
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
      RS_AGENT_WORKSPACE_ROOT: path.join(work, 'workspace'),
      // userData（recent-tasks.json、模型配置）必须指向临时目录，避免旧任务污染断言。
      XDG_CONFIG_HOME: configHome,
    },
    stdout: sink,
    stderr: sink,
    forwardSignals: false,
    logger: { info() {}, warn() {}, error() {} },
  });
  return { code, output: sink.text(), work, payload: parseWorkspaceResult(sink.text()) };
}

test('隐藏窗：说出指数只出方案卡，必须由用户点开算按钮才计算', {
  timeout: 180000,
}, async (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-direct-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  // 文件已写可靠 scale/offset；角色由波段描述确定，按钮应可点但绝不自动算。
  const fixture = createReflectanceFixture(path.join(dir, 'direct-4band.tif'), {
    scale: 0.0001,
    offset: 0,
  });

  const run = await runWorkspace([
    { type: 'open', path: fixture },
    { type: 'setDelay', compute: 250 },
    { type: 'composerStart', text: '看看植被情况', options: { settleMs: 240 } },
    { type: 'actionFinish' },
    { type: 'confirmStart' },
    { type: 'actionFinish' },
    // 切走再切回：从磁盘恢复的已算完方案卡也必须锁住。
    { type: 'conversationCreate', title: '另一段' },
    { type: 'conversationOpen' },
  ]);
  t.after(() => fs.rmSync(run.work, { recursive: true, force: true }));
  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);

  const plan = run.payload.steps[2].snapshot;
  assert.equal(plan.planVisible, true, '方案卡仍保留公式和波段记录');
  assert.equal(plan.planConfirmDisabled, false, '角色和来源确定后按钮可点');
  assert.equal(plan.resultVisible, false, '不能自动开算');
  assert.equal(plan.workingVisible, false, '不能自动进入计算');
  assert.match(plan.planText, /点「按 NDVI 开算」才会开始计算/);
  assert.equal(plan.planLocked, false);

  const result = run.payload.steps[5].snapshot;
  assert.equal(result.resultVisible, true);
  assert.equal(result.resultIndex, 'ndvi');
  assert.equal(result.planButton, '已按 NDVI 开算');
  assert.equal(result.planConfirmDisabled, true, '算完后计算按钮不可点');
  assert.equal(result.planLocked, true, '算完后方案卡应锁定');
  assert.equal(result.planIndexDisabled, true, '指数下拉锁住');
  assert.ok(result.planRoleSelectsDisabled.length >= 2);
  assert.ok(result.planRoleSelectsDisabled.every(Boolean), '各角色影像/波段下拉锁住');
  assert.equal(run.payload.computeRequests.length, 1, '用户点击后只发起一次真实计算');
  assert.equal(run.payload.computeRequests[0].confirmed, true);
  assert.equal(run.payload.computeRequests[0].roles_confirmed, true);

  const restored = run.payload.steps[7].snapshot;
  assert.equal(restored.planVisible, true, '切回对话后方案卡仍保留');
  assert.equal(restored.planLocked, true, '切回对话后方案卡保持锁定');
  assert.equal(restored.planConfirmDisabled, true);
  assert.equal(restored.planIndexDisabled, true);
  assert.ok(restored.planRoleSelectsDisabled.every(Boolean), '恢复后各角色下拉仍锁住');
  assert.equal(restored.resultVisible, true, '结果卡也应恢复');
});

test('隐藏窗：「帮我计算指数」直接出方案卡，不预选指数也不自动开算', {
  timeout: 180000,
}, async (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-generic-index-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const fixture = createReflectanceFixture(path.join(dir, 'generic-4band.tif'));

  const run = await runWorkspace([
    { type: 'open', path: fixture },
    { type: 'submitComposer', text: '帮我计算指数' },
    { type: 'actionFinish' },
  ]);
  t.after(() => fs.rmSync(run.work, { recursive: true, force: true }));
  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);

  const plan = run.payload.steps[1].snapshot;
  assert.equal(plan.planVisible, true, '泛指数意图应直接弹出方案卡');
  assert.equal(plan.planIndex, '', '指数下拉不能替用户预选');
  assert.equal(plan.planIndexChosen, false);
  assert.deepEqual(plan.planIndexOptions, ['ndvi', 'ndwi', 'evi', 'savi']);
  assert.match(plan.planText, /请选择指数/);
  assert.match(plan.planText, /NDVI、NDWI、EVI、SAVI/);
  assert.equal(plan.planConfirmDisabled, true, '未选指数前不能开算');
  assert.equal(run.payload.computeRequests.length, 0, '不能自动开算');
});

test('隐藏窗：波段角色确实定不下来时仍停在方案卡补选，不偷偷开算', {
  timeout: 180000,
}, async (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-direct-stop-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  // 三波段没有波段描述，只能按顺序猜红/近红外，必须由人确认角色。
  const fixture = createFixtureGeoTiff(path.join(dir, 'unknown-3band.tif'));

  const run = await runWorkspace([
    { type: 'open', path: fixture },
    { type: 'submitComposer', text: '看看植被情况' },
    { type: 'actionFinish' },
  ]);
  t.after(() => fs.rmSync(run.work, { recursive: true, force: true }));
  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);

  const plan = run.payload.steps[1].snapshot;
  assert.equal(plan.planVisible, true);
  assert.equal(plan.planConfirmDisabled, true, '角色定不下来时按钮应保持 disabled');
  assert.match(plan.planText, /无法确认|补选/);
  assert.doesNotMatch(plan.planText, /可以开始吗/);
  assert.equal(run.payload.computeRequests.length, 0, '角色不清时不得调用计算');
  assert.equal(run.payload.steps[2].snapshot.resultVisible, false);
});
