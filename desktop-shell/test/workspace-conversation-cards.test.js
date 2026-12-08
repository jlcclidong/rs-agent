'use strict';

/**
 * 对话切换保卡回归：
 *
 * 方案卡 / 结果卡目前只活在对话流 DOM 与 pendingPlans 里；切到另一段对话再切回，
 * 必须原样恢复卡片，而不是只剩 conversations.py 里「已给出 NDVI 方案卡…」纯文本。
 * 切回后的方案卡也必须仍然绑定原 plan，能继续确认开算。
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

async function runWorkspace(steps, options = {}) {
  const base = options.base || fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-conv-cards-'));
  const workspaceRoot = options.workspaceRoot || path.join(base, 'workspace');
  const configHome = options.configHome || path.join(base, 'config');
  const emptyEnv = path.join(base, 'empty.env');
  fs.mkdirSync(configHome, { recursive: true });
  fs.writeFileSync(emptyEnv, '', 'utf8');
  const spec = path.join(base, 'probe.json');
  fs.writeFileSync(spec, JSON.stringify({ steps }), 'utf8');
  const sink = captureSink();
  const code = await launch({
    appPath: ROOT,
    userArgs: [`--workspace-probe=${spec}`],
    env: {
      ...process.env,
      RS_AGENT_WORKSPACE_ROOT: workspaceRoot,
      XDG_CONFIG_HOME: configHome,
      RS_AGENT_MODEL_CONFIG_PATH: path.join(configHome, 'model.env'),
      RS_AGENT_PROJECT_ENV_PATH: emptyEnv,
    },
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

test('隐藏窗：切到另一对话再切回，方案卡 / 结果卡仍在且可继续确认开算', {
  timeout: 240000,
}, async (t) => {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-conv-cards-case-'));
  t.after(() => fs.rmSync(base, { recursive: true, force: true }));
  const fixture = createReflectanceFixture(path.join(base, 'conversation-cards.tif'));

  const run = await runWorkspace([
    { type: 'taskCreate', name: '对话保卡任务' },
    { type: 'conversationCreate', title: '第一段' },
    { type: 'open', path: fixture },
    { type: 'submitComposer', text: '算 NDVI' },
    { type: 'planCalibrationConfirm', options: { confirmed: true } },
    // 切到新对话：旧对话的 DOM 与 pendingPlans 应被暂存，而不是直接丢弃。
    { type: 'conversationCreate', title: '第二段' },
    // 切回第一段：应恢复方案卡，而不是只重绘纯文本历史。
    { type: 'conversationOpen', conversationId: '' },
    // 用恢复后的方案卡继续开算，验证 pendingPlans 与按钮绑定都回来了。
    { type: 'confirm' },
    { type: 'computeInfo' },
    // 有结果卡后再切走一次，切回应同时恢复方案卡与结果卡。
    { type: 'conversationCreate', title: '第三段' },
    { type: 'conversationOpen', conversationId: '' },
    { type: 'computeInfo' },
  ], { base });

  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);
  const steps = run.payload.steps;

  const firstConversationId = steps[1].snapshot.currentConversationId;
  assert.ok(firstConversationId, '第一段对话应已创建');

  const planned = steps[3].snapshot;
  assert.equal(planned.planVisible, true, '指数意图应先出方案卡');
  assert.equal(planned.planIndex, 'ndvi');
  assert.equal(run.payload.chatRequests.length, 0, '方案卡之前不得调用 /agent/chat');

  const second = steps[5].snapshot;
  assert.notEqual(second.currentConversationId, firstConversationId, '应已切到第二段');
  assert.equal(second.planVisible, false, '新对话里不应残留上一段的方案卡');

  // 关键断言：切回第一段后看到的是活方案卡，而不是「已给出 NDVI 方案卡…」文案。
  const restoredPlan = steps[6].snapshot;
  assert.equal(restoredPlan.currentConversationId, firstConversationId);
  assert.equal(restoredPlan.planVisible, true, '切回原对话后方案卡必须仍可见');
  assert.equal(restoredPlan.planIndex, 'ndvi');
  assert.match(restoredPlan.planText, /NDVI = \(NIR/, '切回后公式应仍在方案卡里');
  assert.equal(restoredPlan.planConfirmDisabled, false, '恢复后确认按钮应可用');
  assert.match(restoredPlan.planButton, /按 NDVI 开算/);

  // 恢复后的 pendingPlans 必须仍指向原 plan，确认能真正开算出结果卡。
  const computed = steps[7].snapshot;
  assert.equal(computed.resultVisible, true, '恢复后的方案卡应能继续开算');
  assert.equal(computed.resultIndex, 'ndvi');
  assert.equal(steps[8].computeRequests.length, 1, '只应计算一次');
  const third = steps[9].snapshot;
  assert.notEqual(third.currentConversationId, firstConversationId, '应已切到第三段');

  // 结果卡与方案卡都要一起恢复；不能只剩纯文本历史。
  const restoredResult = steps[10].snapshot;
  assert.equal(restoredResult.currentConversationId, firstConversationId);
  assert.equal(restoredResult.resultVisible, true, '切回原对话后结果卡必须仍可见');
  assert.equal(restoredResult.hasLiveResult, true);
  assert.equal(restoredResult.resultIndex, 'ndvi');
  assert.equal(restoredResult.planVisible, true, '结果卡所在对话的方案卡也应保留');
  assert.equal(steps[11].computeRequests.length, 1, '切回对话不能重复计算');
});
