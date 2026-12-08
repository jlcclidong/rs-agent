'use strict';

/**
 * 核对画布手势验收：滚轮缩放、按住拖平移、顶栏 − / + / 适应与 8%–4000% 边界。
 *
 * 通过 src/launch.js 的 --workspace-probe 在 show:false 窗口里派发合成
 * WheelEvent / PointerEvent；不向真实 DISPLAY 注入键鼠。扫描测试只检查
 * 顶栏没有把已删除的平移按钮加回来。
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
  const work = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-canvas-gesture-'));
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

test('隐藏窗：有预览影像与真实结果时都能滚轮缩放、按住拖平移，顶栏适应复位', {
  timeout: 240000,
}, async (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-canvas-live-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const fixture = createReflectanceFixture(path.join(dir, 'reflectance-4band.tif'));

  const run = await runWorkspace([
    { type: 'open', path: fixture },
    { type: 'canvasWheel', options: { deltaY: -100 } },
    { type: 'canvasDrag', options: { dx: 48, dy: -32 } },
    { type: 'canvasClick', button: 'zoomIn' },
    { type: 'canvasClick', button: 'zoomOut' },
    { type: 'canvasClick', button: 'fitBtn' },
    { type: 'canvasWheel', options: { deltaY: -1000000 } },
    { type: 'canvasWheel', options: { deltaY: 1000000 } },
    { type: 'canvasClick', button: 'fitBtn' },
    { type: 'intent', text: '看看植被情况' },
    { type: 'planCalibrationConfirm', options: { confirmed: true } },
    { type: 'confirm' },
    { type: 'canvasWheel', options: { deltaY: -100 } },
    { type: 'canvasDrag', options: { dx: -36, dy: 24 } },
    { type: 'canvasClick', button: 'fitBtn' },
  ]);
  t.after(() => fs.rmSync(run.work, { recursive: true, force: true }));
  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);
  assert.equal(run.payload.steps.length, 15);
  for (const step of run.payload.steps) {
    assert.equal(step.error, undefined, `步骤 ${step.step.type} 失败：${step.error}`);
    assert.ok(step.snapshot, `步骤 ${step.step.type} 缺少 snapshot`);
  }

  const opened = run.payload.steps[0].snapshot;
  assert.equal(opened.openState, 'opened');
  assert.equal(opened.sourcePaneVisible, true);
  assert.equal(opened.canvas.enabled, true, '有预览影像时画布手势应可用');
  assert.equal(opened.canvas.activeImageCount, 1);
  assert.equal(opened.canvas.zoomPercent, 100);
  assert.equal(opened.canvas.panX, 0);
  assert.equal(opened.canvas.panY, 0);
  assert.match(opened.canvas.transform, /scale\(1\.0000\)/);

  const wheeled = run.payload.steps[1].snapshot;
  assert.equal(wheeled.canvas.enabled, true);
  assert.ok(wheeled.canvas.zoomPercent > 100, `滚轮应放大：${wheeled.canvas.zoomPercent}`);
  assert.equal(wheeled.zoomLabel, String(wheeled.canvas.zoomPercent));
  assert.notEqual(wheeled.canvas.transform, opened.canvas.transform,
    '滚轮缩放应改变影像 transform');

  const dragged = run.payload.steps[2].snapshot;
  near(dragged.canvas.panX, wheeled.canvas.panX + 48, 0.5, '拖平移应累加水平位移');
  near(dragged.canvas.panY, wheeled.canvas.panY - 32, 0.5, '拖平移应累加垂直位移');
  assert.equal(dragged.canvas.dragging, false, '松开主键后应结束拖动');
  assert.notEqual(dragged.canvas.transform, wheeled.canvas.transform);

  const plus = run.payload.steps[3].snapshot;
  assert.ok(plus.canvas.zoomPercent > dragged.canvas.zoomPercent,
    `顶栏 + 应放大：${plus.canvas.zoomPercent}`);
  const minus = run.payload.steps[4].snapshot;
  assert.ok(minus.canvas.zoomPercent < plus.canvas.zoomPercent,
    `顶栏 − 应缩小：${minus.canvas.zoomPercent}`);

  const fitted = run.payload.steps[5].snapshot;
  assert.equal(fitted.canvas.zoomPercent, 100, '适应后 zoom 应回到 100%');
  assert.equal(fitted.canvas.panX, 0, '适应后水平平移应清零');
  assert.equal(fitted.canvas.panY, 0, '适应后垂直平移应清零');

  const maxed = run.payload.steps[6].snapshot;
  assert.equal(maxed.canvas.zoomPercent, 4000, '缩放上限应为 4000%');
  assert.equal(maxed.zoomLabel, '4000');
  assert.match(maxed.canvas.transform, /scale\(40\.0000\)/);

  const minned = run.payload.steps[7].snapshot;
  assert.equal(minned.canvas.zoomPercent, 8, '缩放下限应为 8%');
  assert.equal(minned.zoomLabel, '8');
  assert.match(minned.canvas.transform, /scale\(0\.0800\)/);

  const refit = run.payload.steps[8].snapshot;
  assert.equal(refit.canvas.zoomPercent, 100);
  assert.equal(refit.canvas.panX, 0);
  assert.equal(refit.canvas.panY, 0);

  // 真实结果出来后，画布仍要可缩放、可平移，且顶栏适应能再次复位。
  const computed = run.payload.steps[11].snapshot;
  assert.equal(computed.resultVisible, true, '确认后应出现真实结果');
  assert.equal(computed.resultPaneVisible, true);
  assert.equal(computed.canvas.enabled, true, '有真实结果时画布手势应可用');
  assert.equal(computed.canvas.activeImageCount, 1);
  assert.equal(computed.canvas.zoomPercent, 100, '新结果出现后应适应画布');
  assert.equal(computed.canvas.panX, 0);
  assert.equal(computed.canvas.panY, 0);

  const resultWheel = run.payload.steps[12].snapshot;
  assert.ok(resultWheel.canvas.zoomPercent > 100, '结果图也应支持滚轮放大');
  const resultDrag = run.payload.steps[13].snapshot;
  near(resultDrag.canvas.panX, resultWheel.canvas.panX - 36, 0.5, '结果图拖平移应生效');
  near(resultDrag.canvas.panY, resultWheel.canvas.panY + 24, 0.5, '结果图拖平移应生效');

  const resultFit = run.payload.steps[14].snapshot;
  assert.equal(resultFit.canvas.zoomPercent, 100, '结果图适应后应回到 100%');
  assert.equal(resultFit.canvas.panX, 0);
  assert.equal(resultFit.canvas.panY, 0);
});

test('大栅格预览诚实标注：快视图降采样时显示「预览 · 非原始分辨率」', {
  timeout: 180000,
}, async (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-canvas-notice-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  // 源影像最长边 2200 > 默认预览上限 2048，必然发生降采样。
  const fixture = createFixtureGeoTiff(path.join(dir, 'wide-scene.tif'), {
    width: 2200,
    height: 800,
  });

  const run = await runWorkspace([{ type: 'open', path: fixture }]);
  t.after(() => fs.rmSync(run.work, { recursive: true, force: true }));
  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);

  const opened = run.payload.steps[0].snapshot;
  assert.equal(opened.openState, 'opened');
  assert.equal(opened.canvas.enabled, true);
  assert.equal(opened.previewNoticeVisible, true, '降采样预览必须明确标注');
  assert.equal(opened.previewNoticeText, '预览 · 非原始分辨率');
  assert.match(opened.previewNoticeTitle, /2048/, '标注应写明实际预览宽度');
  assert.match(opened.previewNoticeTitle, /2200/, '标注应写明源影像宽度');
});

test('画布顶栏保留 − / + / 适应，没有把已删除的平移按钮加回来', () => {
  const html = fs.readFileSync(path.join(ROOT, 'renderer', 'index.html'), 'utf8');
  const start = html.indexOf('<div class="toolbar"');
  const end = html.indexOf('<div class="well"');
  assert.ok(start > 0 && end > start, '应能定位画布工具栏');
  const toolbar = html.slice(start, end);
  for (const id of ['zoomOut', 'zoomIn', 'fitBtn']) {
    assert.ok(toolbar.includes(`id="${id}"`), `顶栏缺少 #${id}`);
  }
  assert.equal(/id="[^"]*pan[^"]*"/i.test(toolbar), false, '不应重新加入平移按钮');
  assert.equal(toolbar.includes('平移'), false, '顶栏不应出现平移按钮文案');
  assert.ok(html.includes('<script src="canvas-view.js"></script>'),
    '画布状态应集中在独立 canvas-view.js');
});
