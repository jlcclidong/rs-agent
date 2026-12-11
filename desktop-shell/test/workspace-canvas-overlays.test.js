'use strict';

/**
 * 隐藏窗验收：比例尺随缩放、鹰眼框随缩放平移、任务文件夹交给系统打开。
 *
 * 用浮点反射率夹具（EPSG:32651、10 m）打开真实影像；窗口 show:false，
 * 只通过 probe 派发滚轮与拖拽事件，不向 DISPLAY 发送键鼠。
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
  const work = options.work || fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-overlay-probe-'));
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
      RS_AGENT_MOCK_OPEN_PATH: '1',
    },
    stdout: sink,
    stderr: sink,
    forwardSignals: false,
    logger: { info() {}, warn() {}, error() {} },
  });
  return { code, output: sink.text(), work, payload: parseWorkspaceResult(sink.text()) };
}

test('隐藏窗：比例尺和鹰眼框随缩放平移变化，任务文件夹交给系统打开', {
  timeout: 180000,
}, async (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-overlay-case-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const fixture = createReflectanceFixture(path.join(dir, 'overlay.tif'));

  const run = await runWorkspace([
    { type: 'taskCreate', name: '比例尺任务' },
    { type: 'open', path: fixture },
    { type: 'wait', ms: 200 },
    { type: 'canvasFit' },
    { type: 'canvasWheel', options: { deltaY: -900 } },
    { type: 'canvasDrag', options: { dx: -60, dy: -30 } },
    { type: 'viewFolder' },
  ]);
  t.after(() => fs.rmSync(run.work, { recursive: true, force: true }));
  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);

  const steps = run.payload.steps;
  const opened = steps[2].snapshot;
  assert.equal(opened.openState, 'opened');
  assert.notEqual(opened.scaleText, '无地理参考', '10 m EPSG:32651 影像应有真实比例尺');
  assert.match(opened.scaleText, /m|km/);
  assert.ok(opened.scaleBarWidth > 0, '比例尺条应有宽度');
  assert.ok(opened.overviewBox, '鹰眼框应存在');

  const zoomed = steps[4].snapshot;
  assert.ok(zoomed.zoomLabel !== opened.zoomLabel || zoomed.scaleBarWidth !== opened.scaleBarWidth,
    '缩放后比例尺或缩放百分比应变化');
  assert.notEqual(zoomed.overviewBox.width, '100.00%', '放大后鹰眼框应小于整幅图');
  assert.ok(parseFloat(zoomed.overviewBox.width) < 100);

  const dragged = steps[5].snapshot;
  assert.ok(
    dragged.overviewBox.left !== zoomed.overviewBox.left
      || dragged.overviewBox.top !== zoomed.overviewBox.top,
    '平移后鹰眼框位置应变化',
  );

  const folder = steps[6];
  assert.ok(folder.openedFolderPaths.length >= 1, '应调用系统文件管理器打开任务目录');
  assert.equal(folder.openedFolderPaths[0], steps[0].response.task.root);
  assert.match(folder.snapshot.toastText, /系统文件管理器/);
});
