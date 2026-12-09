'use strict';

/**
 * 隐藏窗验收：角色和来源确定后说出指数直接开算，不再停在「可以开始吗」；
 * 只有角色确实定不下来时才停在本卡补选。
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
  const spec = path.join(work, 'probe.json');
  fs.writeFileSync(spec, JSON.stringify({ steps }), 'utf8');
  const sink = captureSink();
  const code = await launch({
    appPath: ROOT,
    userArgs: [`--workspace-probe=${spec}`],
    env: {
      ...process.env,
      RS_AGENT_WORKSPACE_ROOT: path.join(work, 'workspace'),
    },
    stdout: sink,
    stderr: sink,
    forwardSignals: false,
    logger: { info() {}, warn() {}, error() {} },
  });
  return { code, output: sink.text(), work, payload: parseWorkspaceResult(sink.text()) };
}

test('隐藏窗：角色和来源确定后说出指数直接开算，不再停问「可以先开始吗」', {
  timeout: 180000,
}, async (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-direct-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  // 文件已写可靠 scale/offset，定标门禁直接通过；角色由波段描述确定。
  const fixture = createReflectanceFixture(path.join(dir, 'direct-4band.tif'), {
    scale: 0.0001,
    offset: 0,
  });

  const run = await runWorkspace([
    { type: 'open', path: fixture },
    { type: 'setDelay', compute: 250 },
    { type: 'composerStart', text: '看看植被情况', options: { settleMs: 60 } },
    { type: 'actionFinish' },
  ]);
  t.after(() => fs.rmSync(run.work, { recursive: true, force: true }));
  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);

  const plan = run.payload.steps[2].snapshot;
  assert.equal(plan.planVisible, true, '方案卡仍保留公式和波段记录');
  assert.equal(plan.workingVisible, true, '确定后应立即进入计算，而不是等二次确认');
  assert.match(plan.planText, /将直接按 NDVI 开算/);
  assert.doesNotMatch(plan.planText, /可以先按|可以开始吗/);

  const result = run.payload.steps[3].snapshot;
  assert.equal(result.resultVisible, true);
  assert.equal(result.resultIndex, 'ndvi');
  assert.equal(result.planButton, '已按 NDVI 开算');
  assert.equal(run.payload.computeRequests.length, 1, '未点击确认按钮也应发起一次真实计算');
  assert.equal(run.payload.computeRequests[0].confirmed, true);
  assert.equal(run.payload.computeRequests[0].roles_confirmed, true);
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
