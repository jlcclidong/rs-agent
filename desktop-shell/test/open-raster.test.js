'use strict';

/**
 * 隐藏 Electron 窗口里的真实打开/预览接线测试。
 *
 * 通过 src/launch.js 拉起主进程的 --open-probe 钩子，窗口 show:false，
 * 不向 DISPLAY 发送键鼠；钩子内部调用 preload 暴露的 rsAgent.openRaster()，
 * 走与菜单相同的 IPC → /scene/open → /preview 路径。
 */

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { launch } = require('../src/launch');
const { createFixtureGeoTiff } = require('./fixture-raster');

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

function parseOpenResult(output) {
  const line = output
    .split(/\r?\n/)
    .find((item) => item.startsWith('OPEN_RESULT '));
  assert.ok(line, `隐藏窗钩子未输出 OPEN_RESULT：\n${output}`);
  return JSON.parse(line.slice('OPEN_RESULT '.length));
}

async function runProbe(target) {
  const workspace = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-open-workspace-'));
  const configHome = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-open-config-'));
  const sink = captureSink();
  const code = await launch({
    appPath: ROOT,
    userArgs: [`--open-probe=${target}`],
    env: {
      ...process.env,
      RS_AGENT_WORKSPACE_ROOT: workspace,
      XDG_CONFIG_HOME: configHome,
    },
    stdout: sink,
    stderr: sink,
    forwardSignals: false,
    logger: { info() {}, warn() {}, error() {} },
  });
  return { code, output: sink.text(), workspace, configHome };
}

function cleanupProbe(t, run) {
  t.after(() => {
    fs.rmSync(run.workspace, { recursive: true, force: true });
    fs.rmSync(run.configHome, { recursive: true, force: true });
  });
}

test('隐藏窗钩子：打开真实 GeoTIFF 后画布显示 sidecar PNG，而非长春示意静帧', { timeout: 120000 }, async (t) => {
  const work = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-open-probe-'));
  t.after(() => fs.rmSync(work, { recursive: true, force: true }));
  const fixture = createFixtureGeoTiff(path.join(work, 'fixture-real-scene.tif'));

  const run = await runProbe(fixture);
  cleanupProbe(t, run);
  const { code, output } = run;
  assert.equal(code, 0, `隐藏窗打开成功场景失败：\n${output}`);
  const payload = parseOpenResult(output);
  const { result, dom } = payload;

  assert.equal(result.ok, true, `打开应成功：${JSON.stringify(result)}`);
  assert.equal(result.sourcePath, fixture);
  assert.equal(result.fileName, path.basename(fixture));
  assert.ok(result.resultsDir && path.isAbsolute(result.resultsDir), '必须显式返回预览目录');
  assert.ok(result.task?.root, '打开影像后应有当前任务');
  assert.equal(
    path.relative(path.join(result.task.root, 'previews'), result.resultsDir).startsWith('..'),
    false,
    '显示预览必须写进当前任务 previews/',
  );
  assert.notEqual(path.resolve(result.previewPath), path.resolve(fixture), '预览必须是新文件');
  assert.notEqual(path.resolve(result.previewPngPath), path.resolve(fixture), 'PNG 必须是新文件');
  assert.ok(fs.existsSync(result.previewPath));
  const png = fs.readFileSync(result.previewPngPath);
  assert.deepEqual([...png.subarray(0, 8)], [0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);
  assert.ok(result.previewDataUrlPrefix.startsWith('data:image/png;base64,'));

  assert.equal(dom.bodyOpenState, 'opened');
  assert.equal(dom.sceneSrcKind, 'data-url', '画布必须使用这次 sidecar 返回的 PNG');
  assert.equal(dom.sourcePaneVisible, true);
  assert.equal(dom.layerName, path.basename(fixture));
  assert.equal(dom.layerThumbKind, 'data-url');
  assert.equal(dom.resultPaneVisible, false, '本片不伪造 NDVI 结果图层');
  assert.equal(dom.planCardVisible, false, '刚打开文件不应自动伪造方案卡');
  assert.equal(dom.failureVisible, false);
});

test('隐藏窗钩子：打开失败有明确失败态，不用示意静帧冒充已打开文件', { timeout: 120000 }, async (t) => {
  const work = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-open-fail-'));
  t.after(() => fs.rmSync(work, { recursive: true, force: true }));
  const missing = path.join(work, '不存在-用户影像.tif');

  const run = await runProbe(missing);
  cleanupProbe(t, run);
  const { code, output } = run;
  assert.equal(code, 0, `隐藏窗打开失败场景异常退出：\n${output}`);
  const payload = parseOpenResult(output);
  const { result, dom } = payload;

  assert.equal(result.ok, false);
  assert.match(result.message, /不存在|不可访问|无法读取/);
  assert.equal(dom.bodyOpenState, 'failed');
  assert.equal(dom.failureVisible, true, '失败态必须明确可见');
  assert.match(dom.failureText, /不存在|不可访问|无法读取/);
  assert.equal(dom.sourcePaneVisible, false, '失败时不得把示意静帧当作已打开文件');
  assert.equal(dom.layerName, '未打开影像');
  assert.equal(dom.sceneSrcKind, 'other');
});
