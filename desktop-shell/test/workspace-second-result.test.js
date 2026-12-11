'use strict';

/**
 * 隐藏窗：同一段对话里连续开算两景，结果卡必须追加保留。
 *
 * 先在影像 A 上算 NDWI，再打开影像 B 算 NDVI。旧结果卡不能因为
 * 打开第二景、换指数或新方案卡而被清掉/隐藏；画布只切到最新结果。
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

async function runWorkspace(steps, workspaceRoot) {
  const work = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-second-result-'));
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
  fs.rmSync(work, { recursive: true, force: true });
  return { code, output: sink.text(), payload: parseWorkspaceResult(sink.text()) };
}

test('同一对话第二景开算后，旧结果卡仍在对话流，画布只切到最新结果', {
  timeout: 240000,
}, async (t) => {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-second-result-data-'));
  t.after(() => fs.rmSync(base, { recursive: true, force: true }));
  const workspaceRoot = path.join(base, 'workspace');
  const scenes = path.join(base, 'scenes');
  const firstScene = createReflectanceFixture(path.join(scenes, 'scene-a.tif'));
  const secondScene = createReflectanceFixture(path.join(scenes, 'scene-b.tif'));

  const run = await runWorkspace([
    { type: 'taskCreate', name: '第二景结果卡任务' },
    { type: 'conversationCreate', title: '同对话连续开算' },
    { type: 'open', path: firstScene },
    { type: 'submitComposer', text: '看看水体' },
    { type: 'planCalibrationConfirm', options: { confirmed: true } },
    { type: 'confirmStart' },
    { type: 'actionFinish' },
    { type: 'open', path: secondScene },
    { type: 'submitComposer', text: '看看植被情况' },
    { type: 'planCalibrationConfirm', options: { confirmed: true } },
    { type: 'confirmStart' },
    { type: 'actionFinish' },
  ], workspaceRoot);
  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);

  const steps = run.payload.steps;

  const firstResult = steps[6].snapshot;
  // 草稿在第一张方案卡出现时落盘；之后连续开算都留在同一段真实对话。
  const conversationId = firstResult.currentConversationId;
  assert.ok(conversationId && !conversationId.startsWith('draft-'),
    '应已创建一段真实对话');
  assert.equal(firstResult.resultCount, 1, '第一景算完应只有一张结果卡');
  assert.equal(firstResult.resultIndex, 'ndwi');
  assert.equal(firstResult.resultCards.length, 1);
  assert.equal(firstResult.resultCards[0].index, 0);
  assert.equal(firstResult.resultCards[0].indexKey, 'ndwi');
  assert.ok(firstResult.resultOutputPath, '第一景结果卡必须带输出路径');
  assert.ok(fs.existsSync(firstResult.resultOutputPath), '第一景结果 GeoTIFF 应存在');
  const firstOutputPath = firstResult.resultOutputPath;

  // 打开第二景：旧结果卡与对话正文必须保留，不能因为换来源/换指数被隐藏。
  const afterSecondOpen = steps[7].snapshot;
  assert.equal(afterSecondOpen.taskRowCount, 1, '同一任务追加第二景不得新建任务');
  assert.equal(afterSecondOpen.currentConversationId, conversationId, '连续开算仍在同一对话');
  assert.equal(afterSecondOpen.openedRasterPath, secondScene, '第二次打开应成为新的开算来源');
  assert.equal(afterSecondOpen.hasLiveResult, true, '追加第二景不得清掉已有结果');
  assert.equal(afterSecondOpen.resultCount, 1, '追加第二景不得隐藏或删除旧结果卡');
  assert.equal(afterSecondOpen.resultIndex, 'ndwi');
  assert.equal(afterSecondOpen.resultOutputPath, firstOutputPath);
  assert.match(afterSecondOpen.liveText, /已按确认的方案算完 NDWI/);
  assert.match(afterSecondOpen.resultCards[0].text, /NDWI/);

  // 第二景的新方案卡只追加，不能借新方案卡清掉旧结果卡。
  const secondPlan = steps[8].snapshot;
  assert.equal(secondPlan.planVisible, true);
  assert.equal(secondPlan.planIndex, 'ndvi');
  assert.equal(secondPlan.resultCount, 1, '新方案卡不得清掉旧结果卡');
  assert.equal(secondPlan.resultOutputPath, firstOutputPath);

  const secondResult = steps[11].snapshot;
  assert.equal(secondResult.resultCount, 2, '第二景算完应追加第二张结果卡');
  assert.equal(secondResult.resultCards.length, 2);
  assert.deepEqual(
    secondResult.resultCards.map((card) => card.indexKey),
    ['ndwi', 'ndvi'],
    '结果卡应按对话流顺序保留两景',
  );
  assert.deepEqual(
    secondResult.resultCards.map((card) => card.index),
    [0, 1],
  );
  assert.equal(secondResult.resultCards[0].outputPath, firstOutputPath, '第一景结果卡不能被顶替');
  assert.notEqual(
    secondResult.resultCards[1].outputPath,
    firstOutputPath,
    '第二景结果卡必须是另一次输出',
  );
  for (const card of secondResult.resultCards) {
    assert.ok(card.outputPath, '每张结果卡都应带输出路径');
    assert.ok(fs.existsSync(card.outputPath), '两张结果 GeoTIFF 都应存在');
  }
  assert.match(secondResult.resultCards[0].text, /NDWI/, '第一景结果内容仍可回看');
  assert.match(secondResult.resultCards[1].text, /NDVI/, '第二景结果卡应显示 NDVI');
  assert.match(secondResult.liveText, /已按确认的方案算完 NDWI/);
  assert.match(secondResult.liveText, /已按确认的方案算完 NDVI/);

  // 画布/当前结果切到最新一景，但对话里的旧卡仍保留。
  assert.equal(secondResult.hasLiveResult, true);
  assert.equal(secondResult.resultVisible, true);
  assert.equal(secondResult.resultIndex, 'ndvi', 'resultIndex 表示最新一张');
  assert.equal(secondResult.resultOutputPath, secondResult.resultCards[1].outputPath);
  assert.equal(secondResult.resultSrcKind, 'data-url', '画布应使用第二景结果预览');
  assert.equal(secondResult.resultPaneVisible, true);
  assert.equal(secondResult.rightPaneMode, 'canvas');

  assert.equal(run.payload.computeRequests.length, 2);
  assert.deepEqual(
    run.payload.computeRequests.map((request) => request.index),
    ['ndwi', 'ndvi'],
  );
  for (const request of run.payload.computeRequests) {
    assert.equal(request.confirmed, true);
    assert.equal(request.calibrationConfirmed, false);
  }
});
