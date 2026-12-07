'use strict';

/**
 * 隐藏 Electron 窗口里的「对话确认 → sidecar 真算」验收。
 *
 * 通过 src/launch.js 拉起 `--workspace-probe=<json>`：窗口 show:false，
 * 不向 DISPLAY 发送键鼠；探测脚本调用 renderer 的 rsAgentProbe 钩子，
 * 打开临时浮点反射率夹具、提交意图、确认方案并读取方案卡/结果卡/画布状态。
 */

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { launch } = require('../src/launch');
const { createReflectanceFixture } = require('./fixture-raster');

const ROOT = path.resolve(__dirname, '..');
const SAMPLE_NAMES = /assets\/(scene-ndvi|overview-ndvi|scene-truecolor|overview-truecolor)\.png/;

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
  const work = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-workspace-probe-'));
  const spec = path.join(work, 'probe.json');
  fs.writeFileSync(spec, JSON.stringify({ steps }), 'utf8');
  const sink = captureSink();
  const code = await launch({
    appPath: ROOT,
    userArgs: [`--workspace-probe=${spec}`],
    env: {
      ...process.env,
      RS_AGENT_WORKSPACE_ROOT: path.join(work, 'workspace'),
    },
    stdout: sink,
    stderr: sink,
    forwardSignals: false,
    logger: { info() {}, warn() {}, error() {} },
  });
  return { code, output: sink.text(), work, payload: parseWorkspaceResult(sink.text()) };
}

test('隐藏窗：真实多波段夹具先出方案卡，确认后才真算 NDVI / NDWI，EVI / SAVI 也走同一规则', {
  timeout: 180000,
}, async (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-live-index-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const fixture = createReflectanceFixture(path.join(dir, 'reflectance-4band.tif'));

  const run = await runWorkspace([
    { type: 'open', path: fixture },
    { type: 'intent', text: '看看植被情况' },
    { type: 'confirm' },
    { type: 'intent', text: '看看水体' },
    { type: 'confirm' },
    { type: 'command', command: 'compare-source' },
    { type: 'intent', text: '看看 EVI' },
    { type: 'intent', text: '看看 SAVI' },
  ]);
  t.after(() => fs.rmSync(run.work, { recursive: true, force: true }));
  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);

  const steps = run.payload.steps;
  assert.equal(steps.length, 8);
  const open = steps[0].snapshot;
  assert.equal(open.openState, 'opened');
  assert.equal(open.resultPaneVisible, false, '刚打开时不应伪造结果图层');
  assert.equal(open.emptyVisible, false, '打开成功后空态提示必须隐藏');
  assert.equal(open.planVisible, false, '打开文件后不应自动出方案卡');
  assert.doesNotMatch(open.statusText, /模型已就绪/);
  assert.match(open.statusText, /已打开影像/, '打开真实影像后状态栏应如实说明');

  const ndviPlan = steps[1].snapshot;
  assert.equal(ndviPlan.planVisible, true);
  assert.equal(ndviPlan.planIndex, 'ndvi');
  assert.match(ndviPlan.planButton, /按 NDVI 开算/);
  assert.match(ndviPlan.planText, /本次不做云掩膜/);
  assert.match(ndviPlan.planText, /计算细节/);
  assert.equal(ndviPlan.resultVisible, false, '方案卡阶段不得有结果');
  assert.equal(ndviPlan.resultSrcKind, 'other');

  const ndviResult = steps[2].snapshot;
  assert.equal(ndviResult.resultVisible, true, '确认后应有真实结果卡');
  assert.equal(ndviResult.resultIndex, 'ndvi');
  assert.match(ndviResult.resultText, /已按确认的方案算完 NDVI/);
  assert.doesNotMatch(ndviResult.resultText, /评审示意/);
  assert.doesNotMatch(ndviResult.resultStatsText, /13,247,891/);
  assert.match(ndviResult.resultStatsText, /有效像元/);
  assert.equal(ndviResult.resultSrcKind, 'data-url', '画布必须使用本次结果预览');
  assert.equal(ndviResult.resultSrcIsSample, false, '不得使用 assets/scene-ndvi.png');
  assert.equal(ndviResult.resultPaneVisible, true);
  assert.equal(ndviResult.emptyVisible, false, '计算结果后空态提示必须隐藏');
  assert.equal(ndviResult.reviewFlagVisible, false, '真实结果不能被标成评审示意');
  assert.match(ndviResult.statusText, /已完成本地 NDVI 计算/, '真算完成后状态栏才写已完成计算');
  assert.doesNotMatch(ndviResult.statusText, /评审示意/, '真实结果不能写成评审示意');
  assert.equal(ndviResult.rightPaneMode, 'canvas', '真实结果写出后右栏应自动切到核对画布');
  assert.ok(ndviResult.resultOutputPath, '结果卡必须带本次输出路径');
  assert.ok(fs.existsSync(ndviResult.resultOutputPath), '本次结果 GeoTIFF 应存在');
  assert.notEqual(path.resolve(ndviResult.resultOutputPath), path.resolve(fixture), '不能覆盖源影像');
  assert.equal(
    path.dirname(ndviResult.resultOutputPath),
    run.payload.computeRequests[0].results_dir,
    '计算输出必须在显式 results_dir 下',
  );

  const ndwiPlan = steps[3].snapshot;
  assert.equal(ndwiPlan.planIndex, 'ndwi');
  assert.match(ndwiPlan.planButton, /按 NDWI 开算/);

  const ndwiResult = steps[4].snapshot;
  assert.equal(ndwiResult.resultVisible, true);
  assert.equal(ndwiResult.resultIndex, 'ndwi');
  assert.match(ndwiResult.resultText, /NDWI/);
  assert.equal(ndwiResult.resultSrcIsSample, false);
  assert.ok(fs.existsSync(ndwiResult.resultOutputPath));
  assert.equal(
    path.dirname(ndwiResult.resultOutputPath),
    run.payload.computeRequests[1].results_dir,
  );

  const compare = steps[5].snapshot;
  assert.equal(compare.split, true, '与来源对比应进入真实分屏');
  assert.equal(compare.sourcePaneVisible, true);
  assert.equal(compare.resultPaneVisible, true);
  assert.equal(compare.sceneSrcKind, 'data-url', '对比来源必须是本次真实源预览');
  assert.equal(compare.sceneSrcIsSample, false);
  assert.equal(compare.resultSrcKind, 'data-url', '对比结果必须是本次真实结果');
  assert.equal(compare.resultSrcIsSample, false);

  assert.equal(steps[6].snapshot.planIndex, 'evi');
  assert.match(steps[6].snapshot.planButton, /按 EVI 开算/);
  assert.equal(steps[7].snapshot.planIndex, 'savi');
  assert.match(steps[7].snapshot.planButton, /按 SAVI 开算/);

  assert.equal(run.payload.computeRequests.length, 2);
  for (const request of run.payload.computeRequests) {
    assert.equal(request.confirmed, true);
    assert.equal(request.roles_confirmed, true, '只有确认后的请求才把 roles_confirmed 设为 true');
    assert.ok(request.results_dir, '计算必须显式传 results_dir');
  }
});

test('隐藏窗：EVI 缺蓝光时确认后停问，不暗降 NDVI，也不写出假结果', {
  timeout: 180000,
}, async (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-live-needs-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const fixture = createReflectanceFixture(path.join(dir, 'no-blue-3band.tif'), {
    roles: ['green', 'red', 'nir'],
  });

  const run = await runWorkspace([
    { type: 'open', path: fixture },
    { type: 'intent', text: '看看 EVI' },
    { type: 'confirm' },
  ]);
  t.after(() => fs.rmSync(run.work, { recursive: true, force: true }));
  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);

  const plan = run.payload.steps[1].snapshot;
  assert.equal(plan.planIndex, 'evi');
  assert.match(plan.planBands, /缺少角色：蓝光/);
  assert.equal(plan.resultVisible, false);

  const stopped = run.payload.steps[2].snapshot;
  assert.equal(stopped.needsVisible, true, 'NeedsInput 必须出现在对话里');
  assert.equal(stopped.needsReason, 'evi_missing_blue');
  assert.match(stopped.needsText, /蓝光/);
  assert.match(stopped.needsText, /EVI/);
  assert.doesNotMatch(stopped.needsText, /按 NDVI 算完|暗降为 NDVI 后/);
  assert.equal(stopped.resultVisible, false, '停问时不得写出假结果卡');
  assert.equal(stopped.hasLiveResult, false);
  assert.equal(stopped.liveResultRetained, false);
  assert.equal(run.payload.computeRequests.length, 1);
  assert.equal(run.payload.computeRequests[0].index, 'evi');
  // 结果目录可能已建，但结果卡与画布不得显示任何 EVI/NDVI 结果。

  // 直接带 confirmed:false 请求计算，等价于“未点开算就请求”，主进程必须停问。
  const unconfirmed = await runWorkspace([
    { type: 'open', path: fixture },
    {
      type: 'computeDirect',
      request: {
        index: 'ndvi',
        sourcePath: fixture,
        bands: { red: { band: 2 }, nir: { band: 3 } },
      },
    },
  ]);
  t.after(() => fs.rmSync(unconfirmed.work, { recursive: true, force: true }));
  assert.equal(unconfirmed.code, 0, `隐藏窗未确认请求失败：\n${unconfirmed.output}`);
  const response = unconfirmed.payload.steps[1].response;
  assert.equal(response.ok, false);
  assert.equal(response.needs_input, true);
  assert.equal(response.reason, 'band_roles_unconfirmed');
  const request = unconfirmed.payload.computeRequests[0];
  assert.equal(request.confirmed, false);
  assert.equal(request.roles_confirmed, false, '未确认时绝不能把 roles_confirmed 设为 true');
  assert.equal(unconfirmed.payload.steps[1].snapshot.resultVisible, false);
});

test('隐藏窗：未打开影像时不拿示意数据开算；评审示意态仍明确标注不是真结果', {
  timeout: 180000,
}, async (t) => {
  const run = await runWorkspace([
    { type: 'intent', text: '看看植被情况' },
    {
      type: 'computeDirect',
      request: {
        index: 'ndvi',
        sourcePath: '/tmp/not-opened-changchun.tif',
        bands: { red: { band: 3 }, nir: { band: 4 } },
      },
    },
    { type: 'review', state: 'result', index: 'ndvi' },
    { type: 'review', state: 'compare', index: 'ndvi' },
  ]);
  t.after(() => fs.rmSync(run.work, { recursive: true, force: true }));
  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);

  const guidance = run.payload.steps[0].snapshot;
  assert.equal(guidance.planVisible, false, '未打开影像时不应出可确认的计算方案');
  assert.equal(guidance.resultVisible, false);
  assert.match(guidance.liveText, /还没有打开真实影像/);
  assert.match(guidance.liveText, /打开/);

  const refused = run.payload.steps[1].response;
  assert.equal(refused.ok, false);
  assert.equal(refused.needs_input, true);
  assert.equal(refused.reason, 'raster_not_opened');
  assert.equal(run.payload.steps[1].snapshot.resultVisible, false);
  assert.equal(run.payload.steps[1].snapshot.resultSrcKind, 'other');
  assert.equal(run.payload.computeRequests[0].roles_confirmed, false);
  assert.equal(run.payload.computeRequests[0].results_dir, null);

  const resultDemo = run.payload.steps[2].snapshot;
  assert.equal(resultDemo.reviewFlagVisible, true);
  assert.match(resultDemo.reviewFlagText, /评审示意 · 不是真实结果/);
  assert.match(resultDemo.statusText, /评审示意 · 不是真实结果/, '评审状态栏不能假装已真算');
  assert.doesNotMatch(resultDemo.statusText, /已完成本地/, '示意图不应被写成真实计算完成');
  assert.equal(resultDemo.resultSrcIsSample, true, '评审结果仍使用打包示意静帧');
  assert.equal(resultDemo.hasLiveResult, false);
  assert.equal(resultDemo.resultPaneVisible, true, '评审 result 态仍要显示示意结果画布');

  const compareDemo = run.payload.steps[3].snapshot;
  assert.equal(compareDemo.reviewFlagVisible, true);
  assert.equal(compareDemo.resultSrcIsSample, true);
  assert.equal(compareDemo.hasLiveResult, false);
  assert.equal(compareDemo.split, true, '评审分屏仍保留');
  assert.equal(compareDemo.sourcePaneVisible, true);
  assert.equal(compareDemo.resultPaneVisible, true);
});

test('意图规则覆盖植被、水体、EVI 与 SAVI', () => {
  const intent = require('../renderer/intent');
  assert.equal(intent.parseIntent('看看植被情况').index, 'ndvi');
  assert.equal(intent.parseIntent('看看水体').index, 'ndwi');
  assert.equal(intent.parseIntent('算一下 EVI').index, 'evi');
  assert.equal(intent.parseIntent('用 SAVI 看看稀疏植被').index, 'savi');
  assert.equal(intent.parseIntent('生成报告'), null);

  const scene = {
    bands: [
      { band: 1, description: 'blue', tags: { ROLE: 'blue' } },
      { band: 2, description: 'green', tags: { ROLE: 'green' } },
      { band: 3, description: 'red', tags: { ROLE: 'red' } },
      { band: 4, description: 'nir', tags: { ROLE: 'nir' } },
    ],
  };
  const plan = intent.planForIndex('看看 EVI', scene);
  assert.deepEqual(plan.bands, {
    blue: { band: 1, inferred: false },
    red: { band: 3, inferred: false },
    nir: { band: 4, inferred: false },
  });
  assert.deepEqual(plan.missing, []);

  const noBlue = intent.planForIndex('看看 EVI', {
    bands: [
      { band: 1, description: 'green', tags: {} },
      { band: 2, description: 'red', tags: {} },
      { band: 3, description: 'nir', tags: {} },
    ],
  });
  assert.deepEqual(noBlue.missing, ['blue']);
  assert.equal(SAMPLE_NAMES.test('assets/scene-ndvi.png'), true);
});
