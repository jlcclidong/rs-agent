'use strict';

/**
 * 文件夹里点开已算 NDVI 结果：必须和刚算完时一样用 RdYlGn 固定值域，
 * 并显示结果是怎么算的（指数、公式、角色文件/波段、定标、云掩膜、统计、输出）。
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
  const base = options.base || fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-result-preview-'));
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
    payload: parseWorkspaceResult(sink.text()),
  };
}

test('隐藏窗：文件夹点开结果 tif 返回 RdYlGn 固定值域并显示计算说明', {
  timeout: 240000,
}, async (t) => {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-result-preview-case-'));
  t.after(() => fs.rmSync(base, { recursive: true, force: true }));
  const fixture = createReflectanceFixture(path.join(base, 'result-preview.tif'));

  const run = await runWorkspace([
    { type: 'taskCreate', name: '结果预览任务' },
    { type: 'open', path: fixture },
    { type: 'submitComposer', text: '算 NDVI' },
    { type: 'planCalibrationConfirm', options: { confirmed: true } },
    { type: 'confirm' },
    { type: 'actionFinish' },
  ], { base });

  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);
  const steps = run.payload.steps;
  const computed = steps[5].snapshot;
  const outputPath = computed.resultOutputPath;
  assert.ok(outputPath, '开算后应有结果文件路径');
  const taskRoot = steps[0].response.task.root;
  // 第二次启动先打开同一任务，再走真实的文件夹点选路径。
  const selected = await runWorkspace([
    { type: 'taskOpen', path: taskRoot },
    { type: 'folderSelect', path: outputPath },
    { type: 'actionFinish' },
  ], {
    base,
    workspaceRoot: path.join(base, 'workspace'),
    configHome: path.join(base, 'config'),
  });
  assert.equal(selected.code, 0, `结果预览失败：\n${selected.output}`);
  const preview = selected.payload.steps[1].response;
  const snapshot = selected.payload.steps[2].snapshot;

  assert.equal(preview.ok, true);
  assert.equal(preview.preview.ramp, 'rdylgn', '结果 tif 应使用 RdYlGn 色带');
  assert.equal(preview.preview.mode, 'pseudocolor');
  assert.equal(preview.preview.vmin, -0.2, 'NDVI 固定值域下端');
  assert.equal(preview.preview.vmax, 0.8, 'NDVI 固定值域上端');
  assert.equal(preview.preview.fixedRange, true);

  const info = preview.resultInfo;
  assert.equal(info.isResult, true);
  assert.equal(info.indexKey, 'ndvi');
  assert.equal(info.indexName, 'NDVI');
  assert.match(info.formula, /NDVI = \(NIR/);
  assert.equal(info.cloudMask, '未做云掩膜');
  assert.ok(info.roles.length >= 2, '应列出每个角色的文件和波段');
  assert.ok(info.roles.every((item) => item.file && item.band >= 1));
  assert.match(info.reflectanceText, /scale=/);
  assert.ok(info.statistics && info.statistics.valid_pixels > 0);
  assert.equal(info.outputPath, outputPath);

  assert.equal(snapshot.previewOnly, true, '文件夹点选仍是预览态');
  assert.match(snapshot.liveDisplayChip, /RdYlGn/);
  assert.match(snapshot.liveDisplayChip, /\[-0\.2,0\.8\]/);
  assert.equal(snapshot.canvasResultInfoVisible, true, '结果说明应可见');
  assert.match(snapshot.canvasResultInfoText, /NDVI/);
  assert.match(snapshot.canvasResultInfoText, /未做云掩膜/);
  assert.match(snapshot.canvasResultInfoText, new RegExp(
    outputPath.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'),
  ));
});
