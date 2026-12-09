'use strict';

/**
 * 整窗重启后的活卡恢复：
 *
 * 进程 A 里出方案卡并开算出结果卡，结束进程；进程 B 用同一个工作区启动，
 * 打开同一段对话，必须从 conversations/*.json 的 cards 重建方案卡 / 结果卡，
 * 并且结果卡仍能「与来源对比」，退出后还能再进。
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

async function runWorkspace(steps, { base, workspaceRoot, configHome }) {
  const work = base || fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-persist-cards-'));
  const spec = path.join(work, `probe-${Date.now()}-${Math.random()}.json`);
  fs.writeFileSync(spec, JSON.stringify({ steps }), 'utf8');
  const sink = captureSink();
  const code = await launch({
    appPath: ROOT,
    userArgs: [`--workspace-probe=${spec}`],
    env: {
      ...process.env,
      RS_AGENT_WORKSPACE_ROOT: workspaceRoot,
      XDG_CONFIG_HOME: configHome,
    },
    stdout: sink,
    stderr: sink,
    forwardSignals: false,
    logger: { info() {}, warn() {}, error() {} },
  });
  fs.rmSync(spec, { force: true });
  return { code, output: sink.text(), payload: parseWorkspaceResult(sink.text()) };
}

test('隐藏窗：整窗重启后从会话 JSON 恢复方案卡 / 结果卡，并可再次进入来源对比', {
  timeout: 240000,
}, async (t) => {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-persist-cards-case-'));
  t.after(() => fs.rmSync(base, { recursive: true, force: true }));
  const workspaceRoot = path.join(base, 'workspace');
  const configHome = path.join(base, 'config');
  const fixture = createReflectanceFixture(path.join(base, 'persist-scene.tif'));

  // 进程 A：出方案卡 → 确认开算 → 落盘结果卡，然后正常结束进程。
  const first = await runWorkspace([
    { type: 'taskCreate', name: '持久化任务' },
    { type: 'conversationCreate', title: '持久化对话' },
    { type: 'open', path: fixture },
    { type: 'submitComposer', text: '算 NDVI' },
    { type: 'planCalibrationConfirm', options: { confirmed: true } },
    { type: 'confirm' },
    { type: 'computeInfo' },
  ], { base, workspaceRoot, configHome });
  assert.equal(first.code, 0, `首次进程失败：\n${first.output}`);

  const planned = first.payload.steps[3].snapshot;
  assert.equal(planned.planVisible, true, '首次进程应已出方案卡');
  assert.equal(planned.planIndex, 'ndvi');
  const computed = first.payload.steps[5].snapshot;
  assert.equal(computed.resultVisible, true, '首次进程应已出结果卡');
  assert.equal(computed.hasLiveResult, true);
  assert.equal(first.payload.computeRequests.length, 1);

  const task = first.payload.steps[0].response.task;
  // 新建对话先是草稿；方案卡落盘后才拿到真实 id。
  const conversationId = planned.currentConversationId;
  assert.ok(conversationId && !conversationId.startsWith('draft-'),
    '应能拿到任务根与真实对话 id');
  const conversationFile = path.join(task.root, 'conversations', `${conversationId}.json`);
  assert.ok(fs.existsSync(conversationFile), '会话 JSON 应已落盘');
  const payload = JSON.parse(fs.readFileSync(conversationFile, 'utf8'));
  assert.ok(Array.isArray(payload.cards), '会话 JSON 应包含 cards 数组');
  const planCard = payload.cards.find((card) => card.type === 'plan');
  const resultCard = payload.cards.find((card) => card.type === 'result');
  assert.ok(planCard, '应落盘方案卡');
  assert.ok(resultCard, '应落盘结果卡');
  assert.equal(planCard.index, 'ndvi');
  assert.equal(resultCard.outputPath, computed.resultOutputPath);
  assert.match(resultCard.previewPngPath || '', /\.png$/);
  assert.match(resultCard.sourcePreviewPath || '', /\.png$/);
  assert.ok(resultCard.sourceLayerId, '结果卡应保存来源路径');
  assert.doesNotMatch(JSON.stringify(payload.cards), /data:image/, '卡片 JSON 不得塞入 dataURL');

  // 进程 B：同一工作区重新启动；启动后自动恢复当前任务与首段对话。
  const second = await runWorkspace([
    { type: 'workspace' },
    { type: 'conversationOpen', title: '持久化对话' },
    { type: 'canvasClick', button: 'compareBtn' },
    { type: 'canvasClick', button: 'compareBtn' },
    { type: 'canvasClick', button: 'compareBtn' },
    { type: 'computeInfo' },
  ], { base, workspaceRoot, configHome });
  assert.equal(second.code, 0, `重启进程失败：\n${second.output}`);

  const restored = second.payload.steps[0].snapshot;
  assert.equal(restored.currentTaskName, '持久化任务', '应恢复同一任务');
  assert.equal(restored.currentConversationId, conversationId, '应恢复同一段对话');
  assert.equal(restored.planVisible, true, '重启后方案卡必须可见');
  assert.equal(restored.planIndex, 'ndvi');
  assert.match(restored.planText, /NDVI = \(NIR/, '方案卡公式应随路径恢复');
  assert.equal(restored.resultVisible, true, '重启后结果卡必须可见');
  assert.equal(restored.hasLiveResult, true);
  assert.match(restored.resultStatsText, /有效像元/);
  assert.equal(restored.sourceSnapshotAvailable, true, '结果卡应恢复来源快照');
  assert.equal(restored.compareBtnDisabled, false, '重启后仍可点与来源对比');
  assert.equal(restored.openState, 'opened', '恢复结果时应回到已打开影像的核对画布');

  const reopened = second.payload.steps[1].snapshot;
  assert.equal(reopened.currentConversationId, conversationId);
  assert.equal(reopened.planVisible, true);
  assert.equal(reopened.resultVisible, true);

  const compared = second.payload.steps[2].snapshot;
  assert.equal(compared.compareActive, true, '重启后结果卡应能再进对比');
  assert.equal(compared.sourcePaneUsesSnapshot, true, '来源侧必须是结果写入时的快照');
  assert.equal(compared.sourcePaneSrcKind, 'data-url');

  const exited = second.payload.steps[3].snapshot;
  assert.equal(exited.compareActive, false, '应能退出对比');

  const again = second.payload.steps[4].snapshot;
  assert.equal(again.compareActive, true, '退出后再次点击仍应有效');

  assert.equal(second.payload.computeRequests.length, 0, '重启后不得重复计算');
});
