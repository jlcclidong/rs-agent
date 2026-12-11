'use strict';

/**
 * 结果已写出、快视图失败时的诚实话术。
 *
 * 用测试钩子 RS_AGENT_FORCE_PREVIEW_FAIL=1 让 sidecar `/preview` 稳定失败，
 * 但保留 `/index/compute` 已写出的 GeoTIFF；隐藏窗应停问 preview_failed，
 * 文案必须说明结果写到哪个路径、失败的是快视图，且不能否认落盘。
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

async function runWorkspace(steps) {
  const work = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-preview-fail-'));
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
      RS_AGENT_FORCE_PREVIEW_FAIL: '1',
    },
    stdout: sink,
    stderr: sink,
    forwardSignals: false,
    logger: { info() {}, warn() {}, error() {} },
  });
  return { code, output: sink.text(), work, payload: parseWorkspaceResult(sink.text()) };
}

function listTifs(directory) {
  const found = [];
  if (!directory || !fs.existsSync(directory)) {
    return found;
  }
  for (const entry of fs.readdirSync(directory, { withFileTypes: true })) {
    const full = path.join(directory, entry.name);
    if (entry.isDirectory()) {
      found.push(...listTifs(full));
    } else if (/\.tiff?$/i.test(entry.name)) {
      found.push(full);
    }
  }
  return found;
}

test('隐藏窗：结果已写出但快视图失败时，停问文案保留结果路径且不否认落盘', {
  timeout: 180000,
}, async (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-preview-fail-fixture-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const fixture = createReflectanceFixture(path.join(dir, 'reflectance-4band.tif'));

  const run = await runWorkspace([
    { type: 'open', path: fixture },
    { type: 'submitComposer', text: '看看植被情况' },
    { type: 'planCalibrationConfirm', options: { confirmed: true } },
    { type: 'confirmStart' },
    { type: 'actionFinish' },
  ]);
  t.after(() => fs.rmSync(run.work, { recursive: true, force: true }));
  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);

  const steps = run.payload.steps;
  const needs = steps[4].snapshot;
  assert.equal(needs.needsVisible, true, '快视图失败后应在对话里停问');
  assert.equal(needs.needsReason, 'preview_failed');
  assert.equal(needs.resultVisible, false, '快视图失败不能伪造结果卡');
  assert.match(needs.needsText, /快视图|预览/, '文案必须说明失败的是快视图/预览');
  assert.match(needs.needsText, /结果.*(?:写到|已保留)/, '文案必须说明结果已写出');

  // 结果仍应真实落在任务 results/，并能在停问文案里看到相对路径。
  const resultsDir = run.payload.computeRequests[0].results_dir;
  const outputs = listTifs(resultsDir);
  assert.equal(outputs.length, 1, '即使快视图失败，结果 GeoTIFF 也必须留在 results/');
  const output = outputs[0];
  const basename = path.basename(output);
  assert.ok(fs.existsSync(output), `已写出的结果文件必须存在：${output}`);
  assert.match(needs.needsText, new RegExp(`results[\\\\/]${basename.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}`),
    `停问文案应带任务内相对路径 results/${basename}`);

  // 只要结果已经写出，就不能出现否定写出的句子。
  assert.doesNotMatch(needs.needsText, /没有写出结果/);
  assert.doesNotMatch(needs.needsText, /已停止，没有写出结果/);
  assert.doesNotMatch(needs.liveText, /没有写出结果/);

  // 事实验证：开算请求只发过一次，且确实带着显式 results_dir。
  assert.equal(run.payload.computeRequests.length, 1);
  assert.ok(resultsDir, '计算必须显式传 results_dir');
});
