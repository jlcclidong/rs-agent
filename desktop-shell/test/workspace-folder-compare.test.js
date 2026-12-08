'use strict';

/**
 * 刀③：右栏文件夹两景多选对比的隐藏窗验收。
 *
 * 覆盖：
 * - 勾选两幅（最多两幅）→ 独立进入分屏 → 切换滑动 → 退出后勾选保留；
 * - 画布当前一景 + 文件夹再勾一景，也能组成两景对比；
 * - 同 CRS 不同网格先说明再确认；CRS 不同明确拒绝，不偷偷重投影。
 *
 * 所有夹具在临时任务目录里现场生成，窗口 show:false，不向 DISPLAY 发键鼠。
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

async function runWorkspace(steps, { workspaceRoot, configHome } = {}) {
  const work = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-folder-compare-'));
  const root = workspaceRoot || path.join(work, 'workspace');
  const spec = path.join(work, 'probe.json');
  fs.writeFileSync(spec, JSON.stringify({ steps }), 'utf8');
  const sink = captureSink();
  const env = {
    ...process.env,
    RS_AGENT_WORKSPACE_ROOT: root,
  };
  if (configHome) {
    env.XDG_CONFIG_HOME = configHome;
  }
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

/** 直接按 tasks.py 的磁盘约定造任务，避免为了夹具再拉一次 Electron。 */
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

function assertNoStepError(steps) {
  for (const step of steps) {
    assert.equal(step.error, undefined, `步骤 ${step.step.type} 失败：${step.error}`);
  }
}

test('文件夹勾选两幅进入独立分屏/滑动对比；退出后勾选保留；画布一景也能凑两景', {
  timeout: 240000,
}, async (t) => {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-folder-cmp-live-'));
  t.after(() => fs.rmSync(base, { recursive: true, force: true }));
  const workspaceRoot = path.join(base, 'workspace');
  const taskRoot = seedTask(workspaceRoot, '两景对比任务', 'task-folder-compare');

  // 同网格、同 CRS，但像素纹理不同：反射率夹具是平滑梯度，
  // createFixtureGeoTiff 的 R/G/B 分别是行/列/对角梯度，保证两侧快视图不同。
  const left = createReflectanceFixture(
    path.join(taskRoot, 'input', 'left-scene.tif'),
  );
  const right = createFixtureGeoTiff(
    path.join(taskRoot, 'input', 'right-scene.tif'),
  );

  const run = await runWorkspace([
    { type: 'workspace' },
    { type: 'taskSelect', taskId: 'task-folder-compare' },
    { type: 'folderList' },
    { type: 'folderCompareToggle', path: left },
    { type: 'folderCompareToggle', path: right },
    { type: 'folderCompareEnter' },
    { type: 'folderCompareMode' },
    { type: 'folderCompareExit' },
    { type: 'open', path: left },
    { type: 'folderCompareClear' },
    { type: 'folderCompareToggle', path: right },
    { type: 'folderCompareEnter' },
  ], { workspaceRoot });
  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);
  const steps = run.payload.steps;
  assertNoStepError(steps);
  assert.equal(steps.length, 12);

  const listed = steps[2].snapshot;
  assert.equal(listed.folderItemCount, 2);
  assert.equal(listed.folderCheckboxCount, 2, '两幅栅格都应有勾选框');
  assert.equal(listed.folderCompareDockVisible, true);
  assert.equal(listed.folderCompareCanEnter, false);
  assert.equal(listed.folderCompareBtnDisabled, true);

  const one = steps[3].snapshot;
  assert.deepEqual(one.folderCompareSelection, [left]);
  assert.equal(one.folderCompareCanEnter, false, '只勾一幅且画布没有另一景时不能进入');
  assert.equal(one.folderCompareBtnDisabled, true);

  const two = steps[4].snapshot;
  assert.deepEqual(two.folderCompareSelection, [left, right]);
  assert.equal(two.folderCompareCanEnter, true);
  assert.equal(two.folderCompareBtnDisabled, false);
  assert.equal(two.folderCompareBtnText, '对比所选两景');

  const entered = steps[5];
  assert.equal(entered.ok, true, `进入两景对比失败：${JSON.stringify(entered)}`);
  const split = entered.snapshot;
  assert.equal(split.folderCompareActive, true);
  assert.equal(split.compareActive, true, '两景对比也应计入统一的 compareActive');
  assert.equal(split.folderCompareMode, 'split');
  assert.equal(split.split, true);
  assert.equal(split.swipe, false);
  assert.equal(split.rightPaneMode, 'canvas', '进入对比后应切到核对画布');
  assert.equal(split.folderCompareLeftPath, left);
  assert.equal(split.folderCompareRightPath, right);
  assert.equal(split.folderCompareLeftSrcKind, 'data-url');
  assert.equal(split.folderCompareRightSrcKind, 'data-url');
  assert.notEqual(
    split.folderCompareLeftPreview,
    split.folderCompareRightPreview,
    '左右两侧必须是两幅不同预览',
  );
  assert.equal(split.sourcePaneVisible, true);
  assert.equal(split.resultPaneVisible, true);
  assert.equal(split.folderCompareExitVisible, true);
  assert.equal(split.folderCompareModeBtnVisible, true);
  assert.equal(split.compareBtnDisabled, true, '两景对比时不混淆「与来源对比」入口');
  assert.ok(split.comparePaneRects?.source && split.comparePaneRects?.result);
  assert.ok(split.comparePaneRects.source.left < split.comparePaneRects.result.left,
    '分屏应左景在左、右景在右');

  const swiped = steps[6];
  assert.equal(swiped.ok, true);
  const swipe = swiped.snapshot;
  assert.equal(swipe.folderCompareMode, 'swipe');
  assert.equal(swipe.swipe, true);
  assert.equal(swipe.split, false);
  assert.equal(swipe.swipeDividerVisible, true);
  assert.equal(swipe.swipeLabelsVisible, true);
  assert.match(swipe.sourcePaneClip, /inset\(/);
  assert.match(swipe.swipeLabelLeft, /right-scene\.tif$/);
  assert.match(swipe.swipeLabelRight, /left-scene\.tif$/);

  const exited = steps[7];
  assert.equal(exited.ok, true);
  const afterExit = exited.snapshot;
  assert.equal(afterExit.folderCompareActive, false);
  assert.equal(afterExit.swipe, false);
  assert.equal(afterExit.split, false);
  assert.deepEqual(
    afterExit.folderCompareSelection,
    [left, right],
    '退出对比后勾选应保留，方便再次进入',
  );
  assert.equal(afterExit.folderCompareCanEnter, true);

  const opened = steps[8];
  assert.equal(opened.openResult.ok, true);
  assert.equal(opened.snapshot.openedRasterPath, left);

  const cleared = steps[9].snapshot;
  assert.deepEqual(cleared.folderCompareSelection, []);
  assert.equal(cleared.folderCompareCanEnter, false);

  const canvasPlusOne = steps[10].snapshot;
  assert.deepEqual(canvasPlusOne.folderCompareSelection, [right]);
  assert.equal(
    canvasPlusOne.folderCompareCanEnter,
    true,
    '画布当前一景 + 再勾一景应能凑成两景',
  );
  assert.deepEqual(
    [...canvasPlusOne.folderCompareCandidates].sort(),
    [left, right].sort(),
  );

  const canvasEntered = steps[11];
  assert.equal(canvasEntered.ok, true);
  const canvasSplit = canvasEntered.snapshot;
  assert.equal(canvasSplit.folderCompareActive, true);
  assert.equal(canvasSplit.folderCompareLeftPath, left, '画布当前景应作为左侧');
  assert.equal(canvasSplit.folderCompareRightPath, right, '文件夹勾选景应作为右侧');
  assert.equal(canvasSplit.folderCompareLeftUsesCanvas, true);
  assert.equal(canvasSplit.folderCompareRightUsesCanvas, false);
  assert.notEqual(canvasSplit.folderCompareLeftPreview, canvasSplit.folderCompareRightPreview);
});

test('两景对比中点「与来源对比」一次进入来源对比，不在半态停住', {
  timeout: 240000,
}, async (t) => {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-folder-cmp-toggle-'));
  t.after(() => fs.rmSync(base, { recursive: true, force: true }));
  const workspaceRoot = path.join(base, 'workspace');
  const taskRoot = seedTask(workspaceRoot, '两景转来源对比任务', 'task-folder-toggle');

  // 左景先开算得到 liveResult；右景只参与两景对比，保证左右预览不同。
  const left = createReflectanceFixture(path.join(taskRoot, 'input', 'source-scene.tif'));
  const right = createFixtureGeoTiff(path.join(taskRoot, 'input', 'other-scene.tif'));

  const run = await runWorkspace([
    { type: 'workspace' },
    { type: 'taskSelect', taskId: 'task-folder-toggle' },
    { type: 'open', path: left },
    { type: 'intent', text: '看看植被情况' },
    { type: 'planCalibrationConfirm', options: { confirmed: true } },
    { type: 'confirm' },
    { type: 'folderList' },
    { type: 'folderCompareToggle', path: left },
    { type: 'folderCompareToggle', path: right },
    { type: 'folderCompareEnter' },
    // 只触发一次命令入口；命令与结果卡按钮共用 toggleCompare。
    { type: 'command', command: 'compare-source' },
  ], { workspaceRoot });
  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);
  const steps = run.payload.steps;
  assertNoStepError(steps);
  assert.equal(steps.length, 11);

  const computed = steps[5].snapshot;
  assert.equal(computed.resultVisible, true, '确认后应得到真实结果');
  assert.equal(computed.sourceSnapshotAvailable, true, '结果写入时应冻结来源快视图');
  assert.equal(computed.compareActive, false);

  const entered = steps[9];
  assert.equal(entered.ok, true, `进入两景对比失败：${JSON.stringify(entered)}`);
  const folder = entered.snapshot;
  assert.equal(folder.folderCompareActive, true);
  assert.equal(folder.compareActive, true);
  assert.equal(folder.compareMode, 'split');
  assert.equal(folder.liveResultRetained, true, '进入两景对比不应清掉 liveResult');
  assert.deepEqual(folder.folderCompareSelection, [left, right]);

  const switched = steps[10].snapshot;
  // snapshot 没有单独的 liveCompare 字段：来源对比已进 = compareActive 为真、
  // 两景对比已退、且来源侧使用结果写入时冻结的快照。
  assert.equal(switched.folderCompareActive, false, '一次命令就应退出两景对比');
  assert.equal(switched.compareActive, true, '同一次命令应进入来源对比');
  assert.equal(switched.compareMode, 'split');
  assert.equal(switched.split, true);
  assert.equal(switched.swipe, false);
  assert.equal(switched.sourcePaneUsesSnapshot, true, '来源侧应使用结果写入时的快照');
  assert.equal(switched.sourcePaneMatchesResult, false);
  assert.equal(switched.resultPaneVisible, true);
  assert.equal(switched.liveResultRetained, true, '切换对比不应清掉 liveResult');
  assert.deepEqual(switched.folderCompareSelection, [left, right], '退出两景对比后勾选应保留');
  assert.equal(switched.compareBtnDisabled, false, '退出两景对比后「与来源对比」入口恢复可用');
  assert.equal(switched.compareBtnText, '退出对比');
  assert.match(switched.toastText, /已进入分屏核对/);
});

test('两景网格不同先说明再确认；CRS 不同明确拒绝并保留勾选', {
  timeout: 240000,
}, async (t) => {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-folder-cmp-grid-'));
  t.after(() => fs.rmSync(base, { recursive: true, force: true }));
  const workspaceRoot = path.join(base, 'workspace');
  const taskRoot = seedTask(workspaceRoot, '网格门禁任务', 'task-folder-grid');

  const sameA = createReflectanceFixture(path.join(taskRoot, 'input', 'same-a.tif'));
  const sameBDiffGrid = createReflectanceFixture(
    path.join(taskRoot, 'input', 'same-b-diff-grid.tif'),
    { resolution: 20 },
  );
  const crsA = createReflectanceFixture(path.join(taskRoot, 'input', 'crs-a.tif'));
  const crsB = createReflectanceFixture(
    path.join(taskRoot, 'input', 'crs-b.tif'),
    { crs: 'EPSG:4326' },
  );

  const run = await runWorkspace([
    { type: 'workspace' },
    { type: 'taskSelect', taskId: 'task-folder-grid' },
    { type: 'folderList' },
    { type: 'folderCompareToggle', path: sameA },
    { type: 'folderCompareToggle', path: sameBDiffGrid },
    { type: 'folderCompareEnter' },
    { type: 'folderCompareConfirm' },
    { type: 'folderCompareExit' },
    { type: 'folderCompareClear' },
    { type: 'folderCompareToggle', path: crsA },
    { type: 'folderCompareToggle', path: crsB },
    { type: 'folderCompareEnter' },
  ], { workspaceRoot });
  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);
  const steps = run.payload.steps;
  assertNoStepError(steps);
  assert.equal(steps.length, 12);

  const pending = steps[5];
  assert.equal(pending.ok, false, '网格不一致时第一次不能静默进入');
  const pendingSnapshot = pending.snapshot;
  assert.equal(pendingSnapshot.folderCompareActive, false);
  assert.equal(pendingSnapshot.folderCompareGridState, 'needs_confirm');
  assert.equal(pendingSnapshot.folderCompareNeedsConfirm, true);
  assert.equal(pendingSnapshot.folderCompareConfirmVisible, true);
  assert.match(pendingSnapshot.folderCompareGridNotice, /网格不同/);
  assert.match(pendingSnapshot.folderCompareGridNotice, /不做重采样/);
  assert.deepEqual(pendingSnapshot.folderCompareSelection, [sameA, sameBDiffGrid]);

  const confirmed = steps[6];
  assert.equal(confirmed.ok, true, '确认网格说明后应能进入对比');
  const confirmedSnapshot = confirmed.snapshot;
  assert.equal(confirmedSnapshot.folderCompareActive, true);
  assert.equal(confirmedSnapshot.folderCompareGridState, 'needs_confirm');
  assert.equal(confirmedSnapshot.folderCompareLeftPath, sameA);
  assert.equal(confirmedSnapshot.folderCompareRightPath, sameBDiffGrid);
  assert.equal(confirmedSnapshot.folderCompareLeftSrcKind, 'data-url');
  assert.equal(confirmedSnapshot.folderCompareRightSrcKind, 'data-url');

  const afterExit = steps[7].snapshot;
  assert.equal(afterExit.folderCompareActive, false);
  assert.deepEqual(afterExit.folderCompareSelection, [sameA, sameBDiffGrid]);

  const crsPending = steps[11];
  assert.equal(crsPending.ok, false, 'CRS 不同必须拒绝进入对比');
  const crsSnapshot = crsPending.snapshot;
  assert.equal(crsSnapshot.folderCompareActive, false);
  assert.equal(crsSnapshot.folderCompareGridState, 'crs_mismatch');
  assert.equal(crsSnapshot.folderCompareNeedsConfirm, false, 'CRS 不同不提供「硬叠」确认');
  assert.equal(crsSnapshot.folderCompareConfirmVisible, false);
  assert.match(crsSnapshot.folderCompareGridNotice, /CRS 不一致/);
  assert.match(crsSnapshot.folderCompareGridNotice, /重投影/);
  assert.deepEqual(crsSnapshot.folderCompareSelection, [crsA, crsB],
    '被拒绝时勾选仍在，用户可换成一幅再试');
});
