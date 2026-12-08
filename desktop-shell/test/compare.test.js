'use strict';

/**
 * 核对画布 B5：分屏 / 滑动对比验收。
 *
 * 通过 --workspace-probe 在 show:false 窗口里派发合成分割线拖动与画布手势；
 * 不向真实 DISPLAY 注入键鼠。重点验证来源侧只读开算时的 sourceLayerId 快照，
 * 以及两张图共用 canvas-view 的缩放平移变换。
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
  const work = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-compare-'));
  const spec = path.join(work, 'probe.json');
  fs.writeFileSync(spec, JSON.stringify({ steps }), 'utf8');
  const sink = captureSink();
  const code = await launch({
    appPath: ROOT,
    userArgs: [`--workspace-probe=${spec}`],
    env: {
      ...process.env,
      RS_AGENT_WORKSPACE_ROOT: path.join(work, 'workspace'),
      XDG_CONFIG_HOME: path.join(work, 'config'),
    },
    stdout: sink,
    stderr: sink,
    forwardSignals: false,
    logger: { info() {}, warn() {}, error() {} },
  });
  return { code, output: sink.text(), work, payload: parseWorkspaceResult(sink.text()) };
}

function near(actual, expected, tolerance, message) {
  assert.ok(
    Math.abs(actual - expected) <= tolerance,
    `${message}：期望 ${expected} ± ${tolerance}，实际 ${actual}`,
  );
}

test('隐藏窗：分屏与滑动都显示结果/来源快照，滑动夹在 5%–95% 且共用画布手势', {
  timeout: 240000,
}, async (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-compare-live-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const fixtureA = createReflectanceFixture(path.join(dir, 'reflectance-4band.tif'));
  const fixtureB = createFixtureGeoTiff(path.join(dir, 'other-scene.tif'));

  const run = await runWorkspace([
    { type: 'open', path: fixtureA },
    { type: 'intent', text: '看看植被情况' },
    { type: 'planCalibrationConfirm', options: { confirmed: true } },
    { type: 'confirm' },
    { type: 'canvasClick', button: 'compareBtn' },
    { type: 'canvasClick', button: 'splitBtn' },
    { type: 'swipeDrag', options: { ratio: 1 } },
    { type: 'swipeDrag', options: { ratio: 0 } },
    { type: 'swipeDrag', options: { ratio: 0.5 } },
    { type: 'canvasWheel', options: { deltaY: -100 } },
    { type: 'canvasDrag', options: { dx: 30, dy: 12 } },
    { type: 'canvasClick', button: 'fitBtn' },
    { type: 'canvasClick', button: 'compareBtn' },
    { type: 'open', path: fixtureB },
    { type: 'canvasClick', button: 'compareBtn' },
    { type: 'canvasClick', button: 'splitBtn' },
    { type: 'swipeDrag', options: { ratio: 0.8 } },
  ]);
  t.after(() => fs.rmSync(run.work, { recursive: true, force: true }));
  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);
  const steps = run.payload.steps;
  assert.equal(steps.length, 17);
  for (const step of steps) {
    assert.equal(step.error, undefined, `步骤 ${step.step.type} 失败：${step.error}`);
    assert.ok(step.snapshot, `步骤 ${step.step.type} 缺少 snapshot`);
  }

  const opened = steps[0].snapshot;
  assert.equal(opened.compareActive, false);
  assert.equal(opened.compareBtnDisabled, true, '刚打开、还没结果时对比入口应禁用');
  assert.equal(opened.splitBtnDisabled, true);

  const computed = steps[3].snapshot;
  assert.equal(computed.resultVisible, true);
  assert.equal(computed.compareBtnDisabled, false, '有真实结果后对比入口应启用');
  assert.equal(computed.splitBtnDisabled, false);
  assert.equal(computed.sourceSnapshotAvailable, true, '结果写入时应冻结来源快视图');
  assert.match(computed.sourceSnapshotName, /reflectance-4band\.tif$/);
  assert.match(computed.sourceSnapshotPath, /reflectance-4band\.tif$/);
  assert.match(computed.sourceSnapshotPreviewPath, /\.png$/);

  const split = steps[4].snapshot;
  assert.equal(split.compareActive, true);
  assert.equal(split.compareMode, 'split');
  assert.equal(split.split, true, '分屏应对应 is-split');
  assert.equal(split.swipe, false);
  assert.equal(split.sourcePaneVisible, true);
  assert.equal(split.resultPaneVisible, true);
  assert.equal(split.sourcePaneUsesSnapshot, true, '分屏来源侧必须使用结果写入时的快照');
  assert.equal(split.sourcePaneSrcKind, 'data-url');
  assert.equal(split.sourcePaneMatchesResult, false, '来源与结果不能是同一张预览');
  assert.ok(split.comparePaneRects?.source && split.comparePaneRects?.result);
  assert.ok(split.comparePaneRects.source.left < split.comparePaneRects.result.left,
    '分屏应左右并排，来源在左、结果在右');
  assert.equal(split.compareBtnText, '退出对比');
  assert.equal(split.canvas.activeImageCount, 2, '分屏时两张图都参与画布变换');

  const swipe = steps[5].snapshot;
  assert.equal(swipe.compareMode, 'swipe');
  assert.equal(swipe.swipe, true, '切换后应为 is-swipe');
  assert.equal(swipe.split, false);
  assert.equal(swipe.swipeDividerVisible, true);
  assert.equal(swipe.swipeHandleVisible, true);
  assert.equal(swipe.swipeDividerCursor, 'ew-resize', '分割线应使用水平拖动光标');
  assert.match(swipe.sourcePaneClip, /inset\(/, '来源快照应从分割线右侧裁出');
  assert.equal(swipe.sourcePaneVisible, true);
  assert.equal(swipe.resultPaneVisible, true);

  const maxed = steps[6].snapshot;
  assert.equal(maxed.swipeRatio, 0.95, '滑动比例上限应夹在 95%');
  assert.equal(maxed.swipeDividerNow, '95');
  const minned = steps[7].snapshot;
  assert.equal(minned.swipeRatio, 0.05, '滑动比例下限应夹在 5%');
  assert.equal(minned.swipeDividerNow, '5');
  const centered = steps[8].snapshot;
  near(centered.swipeRatio, 0.5, 0.001, '分割线可拖回中间');

  const zoomed = steps[9].snapshot;
  assert.ok(zoomed.canvas.zoomPercent > centered.canvas.zoomPercent, '滑动对比下滚轮仍应缩放');
  assert.equal(zoomed.canvas.activeImageCount, 2);
  const zoomTransforms = zoomed.canvas.imageTransforms;
  assert.equal(zoomTransforms.length, 2);
  assert.equal(zoomTransforms[0].transform, zoomTransforms[1].transform,
    '两张图必须共用同一 canvas-view transform');

  const panned = steps[10].snapshot;
  near(panned.canvas.panX, zoomed.canvas.panX + 30, 0.5, '滑动对比下按住拖应平移');
  near(panned.canvas.panY, zoomed.canvas.panY + 12, 0.5);
  const panTransforms = panned.canvas.imageTransforms;
  assert.equal(panTransforms[0].transform, panTransforms[1].transform);

  const fitted = steps[11].snapshot;
  assert.equal(fitted.canvas.zoomPercent, 100, '适应应把当前画面重新框回 100%');
  assert.equal(fitted.canvas.panX, 0);
  assert.equal(fitted.canvas.panY, 0);

  const exited = steps[12].snapshot;
  assert.equal(exited.compareActive, false, '退出对比后不应继续显示分屏');
  assert.equal(exited.compareBtnText, '对比');

  // 开算后再打开另一景：对比来源仍必须是原结果的 sourceLayerId 快照。
  const other = steps[13];
  assert.equal(other.openResult.ok, true);
  assert.equal(other.openResult.fileName, 'other-scene.tif');
  assert.equal(other.snapshot.compareBtnDisabled, false, '同任务保留结果时仍可对比');
  assert.notEqual(other.snapshot.sourceSnapshotPath, fixtureB,
    '来源快照路径不能被后打开的影像改写');

  const snapshotAgain = steps[14].snapshot;
  assert.equal(snapshotAgain.compareActive, true);
  assert.equal(snapshotAgain.sourcePaneUsesSnapshot, true);
  assert.equal(snapshotAgain.sourcePaneMatchesOpened, false,
    '对比来源不能跟随当前打开的 other-scene.tif');
  assert.equal(snapshotAgain.sourcePaneMatchesResult, false);
  assert.match(snapshotAgain.sourceSnapshotName, /reflectance-4band\.tif$/);
  assert.match(snapshotAgain.sourceSnapshotPath, /reflectance-4band\.tif$/);
  assert.equal(snapshotAgain.sceneSrcKind, 'data-url');

  const otherSwipe = steps[15].snapshot;
  assert.equal(otherSwipe.swipe, true);
  assert.equal(otherSwipe.sourcePaneUsesSnapshot, true);
  const dragged = steps[16].snapshot;
  near(dragged.swipeRatio, 0.8, 0.001, '滑动分割线应跟随拖动位置');
  assert.equal(dragged.canvas.zoomPercent, 100);
});

test('隐藏窗：开算主来源是角色选图 B、当前 openedRaster 是 A 时，来源快照仍绑定 B', {
  timeout: 240000,
}, async (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-compare-primary-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  // 先打开 B 登记图层，再打开 A：openedRaster 变成 A，B 仍留在任务图层里。
  const sourceB = createReflectanceFixture(path.join(dir, 'source-b.tif'));
  const openedA = createFixtureGeoTiff(path.join(dir, 'opened-a.tif'));

  const run = await runWorkspace([
    { type: 'open', path: sourceB },
    { type: 'open', path: openedA },
    { type: 'intent', text: '看看植被情况' },
    // 方案卡默认指向 openedRaster（A）；这里把两个角色都改成实际开算的 B。
    { type: 'planRole', options: { role: 'red', path: sourceB, band: 3 } },
    { type: 'planRole', options: { role: 'nir', path: sourceB, band: 4 } },
    { type: 'planCalibrationConfirm', options: { confirmed: true } },
    { type: 'confirmStart' },
    { type: 'actionFinish' },
    { type: 'canvasClick', button: 'compareBtn' },
  ]);
  t.after(() => fs.rmSync(run.work, { recursive: true, force: true }));
  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);
  const steps = run.payload.steps;
  for (const step of steps) {
    assert.equal(step.error, undefined, `步骤 ${step.step.type} 失败：${step.error}`);
  }

  const computed = steps[7].snapshot;
  assert.equal(computed.resultVisible, true);
  assert.equal(computed.sourceSnapshotAvailable, true, '应为实际主来源生成来源快照');
  assert.equal(path.resolve(computed.sourceSnapshotPath), path.resolve(sourceB),
    '来源快照必须绑定本次角色实际使用的 B');
  assert.equal(computed.sourceSnapshotName, path.basename(sourceB));
  assert.notEqual(path.resolve(computed.sourceSnapshotPath), path.resolve(openedA),
    '来源快照不能被当前 openedRaster A 顶替');
  assert.notEqual(path.resolve(computed.sourceSnapshotPath), path.resolve(computed.resultOutputPath),
    '来源快照不能是本次结果输出路径');
  assert.match(computed.sourceSnapshotPreviewPath, /\.png$/);
  assert.equal(run.payload.computeRequests[0].sourcePath, sourceB,
    '开算请求的主来源也应是实际参与计算的 B');

  const compared = steps[8].snapshot;
  assert.equal(compared.compareActive, true);
  assert.equal(compared.sourcePaneUsesSnapshot, true, '对比来源侧只读结果写入时冻结的快照');
  assert.equal(compared.sourcePaneMatchesResult, false, '来源侧和结果侧不能是同一张图');
  assert.equal(compared.sourcePaneMatchesOpened, false, '来源侧不能跟随后来打开的 A');
  assert.equal(compared.sourcePaneSrcKind, 'data-url');
  assert.equal(compared.resultSrcKind, 'data-url', '结果侧仍应显示结果预览');
  assert.equal(compared.resultPaneVisible, true);
  assert.match(compared.sourcePaneName, /source-b\.tif/);
});

test('隐藏窗：无结果时对比入口禁用，命令入口给出诚实中文提示', {
  timeout: 180000,
}, async (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-compare-empty-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const fixture = createFixtureGeoTiff(path.join(dir, 'plain-scene.tif'));

  const run = await runWorkspace([
    { type: 'open', path: fixture },
    { type: 'canvasClick', button: 'compareBtn' },
    { type: 'command', command: 'compare-source' },
  ]);
  t.after(() => fs.rmSync(run.work, { recursive: true, force: true }));
  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);
  const steps = run.payload.steps;

  const clicked = steps[1].snapshot;
  assert.equal(clicked.compareActive, false, '无结果时点对比不能假装已进入对比');
  assert.equal(clicked.compareBtnDisabled, true);
  assert.equal(clicked.splitBtnDisabled, true);
  assert.equal(clicked.split, false);
  assert.equal(clicked.swipe, false);

  const commanded = steps[2].snapshot;
  assert.equal(commanded.compareActive, false);
  assert.match(commanded.toastText, /还没有计算结果/, '命令入口应给出诚实提示');
  assert.match(commanded.toastText, /开算/);
});
