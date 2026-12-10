'use strict';

/**
 * 切片：开算产物写入当前任务 results/，显示预览写入当前任务 previews/。
 *
 * 每个进程都用临时 RS_AGENT_WORKSPACE_ROOT 和临时 XDG_CONFIG_HOME，窗口 show:false。
 * 夹具现场生成；断言实际落盘路径，而不只看响应字段。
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
  const work = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-results-dir-'));
  const workspaceRoot = path.join(work, 'workspace');
  const configHome = path.join(work, 'config');
  const spec = path.join(work, 'probe.json');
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
  return {
    code,
    output: sink.text(),
    work,
    workspaceRoot,
    configHome,
    payload: parseWorkspaceResult(sink.text()),
  };
}

function under(directory, candidate) {
  const relative = path.relative(directory, candidate);
  return Boolean(relative) && !relative.startsWith('..') && !path.isAbsolute(relative);
}

function assertPreviewInTaskPreviews(previewPath, taskRoot, configHome) {
  assert.ok(previewPath, '结果快视图路径应随结果返回');
  assert.ok(fs.existsSync(previewPath), `结果快视图应真实存在：${previewPath}`);
  assert.equal(under(path.join(taskRoot, 'previews'), previewPath), true,
    `显示快视图应写进当前任务 previews/：${previewPath}`);
  assert.equal(under(path.join(taskRoot, 'results'), previewPath), false,
    `快视图不得写进任务 results/：${previewPath}`);
  assert.equal(under(configHome, previewPath), false,
    `显示快视图不应再写回 userData/previews：${previewPath}`);
}

test('开算结果写进当前任务 results/，显示快视图写进任务 previews/ 且不混进文件夹', {
  timeout: 240000,
}, async (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-results-one-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const fixture = createReflectanceFixture(path.join(dir, 'reflectance-4band.tif'));

  const run = await runWorkspace([
    { type: 'open', path: fixture },
    { type: 'intent', text: '看看植被情况' },
    { type: 'planCalibrationConfirm', options: { confirmed: true } },
    { type: 'confirm' },
    { type: 'folderList' },
  ]);
  t.after(() => fs.rmSync(run.work, { recursive: true, force: true }));
  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);

  const opened = run.payload.steps[0].snapshot;
  const taskRoot = opened.currentTaskRoot;
  assert.ok(taskRoot, '打开影像后应有当前任务');
  const resultsDir = path.join(taskRoot, 'results');
  assert.equal(opened.currentTaskResultsDir, resultsDir,
    'Task DTO 的 results_dir 应与 <task_root>/results 一致');

  const computed = run.payload.steps[3].snapshot;
  assert.equal(computed.resultVisible, true, '确认后应有真实结果');
  assert.equal(computed.resultIndex, 'ndvi');
  assert.equal(computed.rightPaneMode, 'canvas', '开算成功后应切到核对画布');

  const outputPath = computed.resultOutputPath;
  assert.ok(outputPath, '结果必须带实际输出路径');
  assert.equal(path.dirname(outputPath), resultsDir,
    `结果 GeoTIFF 必须落在任务 results/：${outputPath}`);
  assert.equal(computed.resultResultsDir, resultsDir,
    '结果响应的 results_dir 应是当前任务 results/');
  assert.equal(under(run.configHome, outputPath), false,
    '真算结果不得写进 userData/previews');
  assert.ok(!outputPath.includes(`${path.sep}previews${path.sep}`));
  assert.ok(fs.existsSync(outputPath), '结果 GeoTIFF 应真实存在');
  assert.notEqual(path.resolve(outputPath), path.resolve(fixture), '不能覆盖源影像');
  assert.deepEqual(fs.readdirSync(resultsDir), [path.basename(outputPath)],
    '任务 results/ 只应包含本次真算产物');

  const request = run.payload.computeRequests[0];
  assert.equal(request.results_dir, resultsDir,
    '传给 /index/compute 的 results_dir 必须是当前任务 results/');

  // 开算后右栏已自动刷新：结果分组立刻列出真实文件。
  assert.ok(computed.folderListing, '开算后应刷新文件夹列表');
  assert.deepEqual(computed.folderListing.results, [outputPath],
    'results 分组应列出刚写出的结果文件');
  assert.equal(computed.folderListing.results.some((item) => item.endsWith('.png')), false,
    '文件夹 results 分组不得列出预览 PNG');
  assert.equal(computed.folderListing.results.every((item) => under(resultsDir, item)), true,
    'results 分组里的文件都必须来自任务 results/');

  const listed = run.payload.steps[3].snapshot;
  assert.deepEqual(listed.folderListing.results, [outputPath],
    '显式刷新文件夹后仍只列出真实结果');

  // 结果预览的 GeoTIFF/PNG 实际存在，但都在当前任务 previews/ 下，不在 results/。
  assertPreviewInTaskPreviews(computed.resultPreviewPath, taskRoot, run.configHome);
  assertPreviewInTaskPreviews(computed.resultPreviewPngPath, taskRoot, run.configHome);
  assert.equal(
    computed.folderListing.results.some((item) => item.includes(`${path.sep}previews${path.sep}`)),
    false,
    'previews/ 不能出现在文件夹结果分组',
  );
  assert.equal(
    computed.folderListing.input.some((item) => item.includes(`${path.sep}previews${path.sep}`)),
    false,
    'previews/ 也不能出现在文件夹输入分组',
  );
  const pngMagic = fs.readFileSync(computed.resultPreviewPngPath).subarray(0, 8);
  assert.deepEqual([...pngMagic], [0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);
  assert.equal(path.extname(computed.resultPreviewPath), '.tif');

  // 只登记路径：源影像仍在原处，结果以 result 角色进入 layers.json。
  assert.ok(fs.existsSync(fixture), '登记结果不得移动或删除源影像');
  const layers = JSON.parse(fs.readFileSync(path.join(taskRoot, 'layers.json'), 'utf8')).layers;
  const resultLayer = layers.find(
    (layer) => path.resolve(layer.path) === path.resolve(outputPath),
  );
  assert.ok(resultLayer, '开算产物应登记进当前任务');
  assert.equal(resultLayer.role, 'result');
  assert.ok(
    layers.some((layer) => path.resolve(layer.path) === path.resolve(fixture)),
    '源影像仍应保留在任务图层里',
  );
});

test('四指数真实开算都写任务 results/，每次结果都刷新进文件夹', {
  timeout: 300000,
}, async (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-results-four-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const fixture = createReflectanceFixture(path.join(dir, 'reflectance-4band.tif'));

  const run = await runWorkspace([
    { type: 'open', path: fixture },
    { type: 'intent', text: '看看植被情况' },
    { type: 'planCalibrationConfirm', options: { confirmed: true } },
    { type: 'confirm' },
    { type: 'intent', text: '看看水体' },
    { type: 'planCalibrationConfirm', options: { confirmed: true } },
    { type: 'confirm' },
    { type: 'intent', text: '看看 EVI' },
    { type: 'planCalibrationConfirm', options: { confirmed: true } },
    { type: 'confirm' },
    { type: 'intent', text: '看看 SAVI' },
    { type: 'planCalibrationConfirm', options: { confirmed: true } },
    { type: 'confirm' },
  ]);
  t.after(() => fs.rmSync(run.work, { recursive: true, force: true }));
  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);

  const steps = run.payload.steps;
  const taskRoot = steps[0].snapshot.currentTaskRoot;
  const resultsDir = path.join(taskRoot, 'results');
  const expected = [
    { step: 3, index: 'ndvi' },
    { step: 6, index: 'ndwi' },
    { step: 9, index: 'evi' },
    { step: 12, index: 'savi' },
  ];
  const outputs = [];
  for (const { step, index } of expected) {
    const snapshot = steps[step].snapshot;
    assert.equal(snapshot.resultVisible, true, `${index} 应写出真实结果`);
    assert.equal(snapshot.resultIndex, index);
    assert.equal(snapshot.rightPaneMode, 'canvas');
    const outputPath = snapshot.resultOutputPath;
    assert.equal(path.dirname(outputPath), resultsDir, `${index} 结果应在任务 results/`);
    assert.ok(fs.existsSync(outputPath), `${index} 结果文件应存在`);
    assert.equal(snapshot.folderListing.results.includes(outputPath), true,
      `${index} 结果应刷新进文件夹 results 分组`);
    assert.equal(
      snapshot.folderListing.results.some((item) => item.endsWith('.png')),
      false,
      `${index} 的预览 PNG 不得进入文件夹 results 分组`,
    );
    outputs.push(outputPath);
  }
  assert.equal(new Set(outputs).size, 4, '四个指数应各自写出新文件，不能互相覆盖');
  assert.deepEqual(
    fs.readdirSync(resultsDir).sort(),
    outputs.map((item) => path.basename(item)).sort(),
    '任务 results/ 里只能有四个真算 GeoTIFF',
  );
  assert.equal(run.payload.computeRequests.length, 4);
  for (const request of run.payload.computeRequests) {
    assert.equal(request.roles_confirmed, true);
    assert.equal(request.results_dir, resultsDir);
  }
});
