'use strict';

/**
 * 隐藏 Electron 窗口里的「对话确认 → sidecar 真算」验收。
 *
 * 通过 src/launch.js 拉起 `--workspace-probe=<json>`：窗口 show:false，
 * 不向 DISPLAY 发送键鼠；探测脚本走真实输入框与回车/方案卡按钮，
 * 打开临时浮点反射率夹具、确认方案并读取方案卡/结果卡/画布状态。
 */

const test = require('node:test');
const assert = require('node:assert/strict');
const crypto = require('node:crypto');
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
    },
    stdout: sink,
    stderr: sink,
    forwardSignals: false,
    logger: { info() {}, warn() {}, error() {} },
  });
  return { code, output: sink.text(), work, payload: parseWorkspaceResult(sink.text()) };
}

function hashFile(filePath) {
  return crypto.createHash('sha256').update(fs.readFileSync(filePath)).digest('hex');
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

test('隐藏窗：真实多波段夹具先出方案卡，确认后才真算 NDVI / NDWI，EVI / SAVI 也走同一规则', {
  timeout: 180000,
}, async (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-live-index-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const fixture = createReflectanceFixture(path.join(dir, 'reflectance-4band.tif'));

  const run = await runWorkspace([
    { type: 'open', path: fixture },
    // 拉长计算 IPC，稳定观察对话里的「工作中 · 计算中」。
    { type: 'setDelay', compute: 250 },
    { type: 'submitComposer', text: '看看植被情况' },
    { type: 'planCalibrationConfirm', options: { confirmed: true } },
    { type: 'confirmStart' },
    { type: 'actionFinish' },
    { type: 'submitComposer', text: '看看水体' },
    { type: 'planCalibrationConfirm', options: { confirmed: true } },
    { type: 'confirmStart' },
    { type: 'actionFinish' },
    { type: 'command', command: 'compare-source' },
    { type: 'submitComposer', text: '看看 EVI' },
    { type: 'submitComposer', text: '看看 SAVI' },
  ]);
  t.after(() => fs.rmSync(run.work, { recursive: true, force: true }));
  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);

  const steps = run.payload.steps;
  assert.equal(steps.length, 13);
  const open = steps[0].snapshot;
  assert.equal(open.openState, 'opened');
  assert.equal(open.resultPaneVisible, false, '刚打开时不应伪造结果图层');
  assert.equal(open.emptyVisible, false, '打开成功后空态提示必须隐藏');
  assert.equal(open.planVisible, false, '打开文件后不应自动出方案卡');
  assert.doesNotMatch(open.statusText, /模型已就绪/);
  assert.match(open.statusText, /已打开影像/, '打开真实影像后状态栏应如实说明');

  // 真实输入框 + 回车：指数意图先出卡，不等待模型。
  const ndviPlan = steps[2].snapshot;
  assert.equal(ndviPlan.planVisible, true);
  assert.equal(ndviPlan.planIndex, 'ndvi');
  assert.match(ndviPlan.planButton, /按 NDVI 开算/);
  assert.equal(ndviPlan.planConfirmDisabled, false, '浮点按当前数值可直接点开算');
  assert.equal(ndviPlan.planLocked, false, '点按钮前方案卡不锁');
  assert.match(ndviPlan.planText, /本次不做云掩膜/);
  assert.match(ndviPlan.planText, /计算细节/);
  assert.match(ndviPlan.planText, /NDVI = \(NIR/);
  assert.deepEqual(ndviPlan.planRoles.map((item) => item.role), ['red', 'nir']);
  for (const role of ndviPlan.planRoles) {
    assert.equal(role.path, fixture, '角色行应带本次打开影像的路径');
    assert.match(role.band, /^[1-9]\d*$/, '角色行应带从 1 起的波段号');
  }
  assert.equal(ndviPlan.workingCount, 0, '方案卡出现后「工作中」不能残留');
  assert.equal(ndviPlan.resultVisible, false, '方案卡阶段不得有结果');

  // 点方案卡上的按钮后，对话里先出现「工作中 · 计算中」，再被结果卡替换。
  const ndviComputing = steps[4].snapshot;
  assert.equal(ndviComputing.workingVisible, true, '计算期间对话里应有「工作中」');
  assert.equal(ndviComputing.workingStage, 'compute');
  assert.match(ndviComputing.workingText, /^工作中 · 计算中$/);
  assert.equal(ndviComputing.resultVisible, false);

  const ndviResult = steps[5].snapshot;
  assert.equal(ndviResult.resultVisible, true, '确认后应有真实结果卡');
  assert.equal(ndviResult.resultIndex, 'ndvi');
  assert.equal(ndviResult.resultCount, 1, '第一景算完应只有一张结果卡');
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
  assert.equal(
    ndviResult.resultPreviewMode,
    'pseudocolor',
    'NDVI 结果快视图必须是伪彩色像素，不是灰度图',
  );
  assert.equal(ndviResult.resultPreviewRamp, 'vegetation', 'NDVI 应使用 Vegetation 色带');
  assert.equal(ndviResult.resultPreviewVmin, null, '植被结果不再写死物理值域下限');
  assert.equal(ndviResult.resultPreviewVmax, null, '植被结果不再写死物理值域上限');
  const ndviLimits = ndviResult.resultPreviewStretchLimits;
  assert.ok(Array.isArray(ndviLimits) && ndviLimits.length === 1);
  assert.ok(ndviLimits[0][0] < ndviLimits[0][1], '快视图必须带回 2%–98% 实际拉伸区间');
  assert.ok(!('liveDisplayChip' in ndviResult), '工具栏不再放伪彩色说明芯片');
  assert.equal(ndviResult.compareBtnVisible, true, '去掉芯片后「对比」按钮仍需可见');
  assert.ok(ndviResult.resultStatsLabels.includes('尺寸'), '结果卡卡面应显示尺寸');
  assert.equal(ndviResult.rightPaneMode, 'canvas', '真实结果写出后右栏应自动切到核对画布');
  assert.equal(ndviResult.workingCount, 0, '计算结束后「工作中」必须被结果卡替换');
  assert.doesNotMatch(ndviResult.liveText, /工作中 · 计算中/, '不能残留永久「正在计算」');
  assert.ok(ndviResult.resultOutputPath, '结果卡必须带本次输出路径');
  assert.ok(fs.existsSync(ndviResult.resultOutputPath), '本次结果 GeoTIFF 应存在');
  assert.notEqual(path.resolve(ndviResult.resultOutputPath), path.resolve(fixture), '不能覆盖源影像');
  assert.equal(
    path.dirname(ndviResult.resultOutputPath),
    run.payload.computeRequests[0].results_dir,
    '计算输出必须在显式 results_dir 下',
  );

  const ndwiPlan = steps[6].snapshot;
  assert.equal(ndwiPlan.planIndex, 'ndwi');
  assert.match(ndwiPlan.planButton, /按 NDWI 开算/);
  assert.equal(steps[8].snapshot.workingStage, 'compute');
  assert.equal(steps[8].snapshot.workingVisible, true);

  const ndwiResult = steps[9].snapshot;
  assert.equal(ndwiResult.resultVisible, true);
  assert.equal(ndwiResult.resultIndex, 'ndwi');
  assert.match(ndwiResult.resultText, /NDWI/);
  assert.equal(ndwiResult.resultSrcIsSample, false);
  assert.equal(ndwiResult.resultPreviewMode, 'pseudocolor');
  assert.equal(ndwiResult.resultPreviewRamp, 'water', 'NDWI 应使用水体色带');
  assert.equal(ndwiResult.resultPreviewVmin, null, 'NDWI 拉伸也对齐菜单默认，不写死值域');
  assert.equal(ndwiResult.resultPreviewVmax, null);
  assert.ok(Array.isArray(ndwiResult.resultPreviewStretchLimits));
  assert.equal(ndwiResult.workingCount, 0);
  assert.equal(ndwiResult.resultCount, 2, '第二次开算应追加结果卡，不能顶替第一张');
  assert.deepEqual(
    ndwiResult.resultCards.map((card) => card.indexKey),
    ['ndvi', 'ndwi'],
  );
  assert.equal(
    ndwiResult.resultCards[0].outputPath,
    ndviResult.resultOutputPath,
    '第一张结果卡的输出路径应保留',
  );
  assert.match(ndwiResult.liveText, /已按确认的方案算完 NDVI/);
  assert.match(ndwiResult.liveText, /已按确认的方案算完 NDWI/);
  assert.ok(fs.existsSync(ndwiResult.resultOutputPath));
  assert.equal(
    path.dirname(ndwiResult.resultOutputPath),
    run.payload.computeRequests[1].results_dir,
  );

  const compare = steps[10].snapshot;
  assert.equal(compare.split, true, '与来源对比应进入真实分屏');
  assert.equal(compare.sourcePaneVisible, true);
  assert.equal(compare.resultPaneVisible, true);
  assert.equal(compare.sceneSrcKind, 'data-url', '对比来源必须是本次真实源预览');
  assert.equal(compare.sceneSrcIsSample, false);
  assert.equal(compare.resultSrcKind, 'data-url', '对比结果必须是本次真实结果');
  assert.equal(compare.resultSrcIsSample, false);

  assert.equal(steps[11].snapshot.planIndex, 'evi');
  assert.match(steps[11].snapshot.planButton, /按 EVI 开算/);
  assert.equal(steps[12].snapshot.planIndex, 'savi');
  assert.match(steps[12].snapshot.planButton, /按 SAVI 开算/);

  assert.equal(run.payload.computeRequests.length, 2);
  for (const request of run.payload.computeRequests) {
    assert.equal(request.confirmed, true);
    assert.equal(request.roles_confirmed, true, '只有确认后的请求才把 roles_confirmed 设为 true');
    assert.equal(request.calibrationConfirmed, false, '方案卡不再确认 scale/offset');
    assert.ok(request.results_dir, '计算必须显式传 results_dir');
  }
});

test('隐藏窗：EVI 缺蓝光时角色行不完整，开算按钮不可点，不暗降 NDVI，也不写出假结果', {
  timeout: 180000,
}, async (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-live-needs-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const fixture = createReflectanceFixture(path.join(dir, 'no-blue-3band.tif'), {
    roles: ['green', 'red', 'nir'],
  });

  const run = await runWorkspace([
    { type: 'open', path: fixture },
    { type: 'submitComposer', text: '看看 EVI' },
    // 真实点击被 disabled 的按钮：不应发起计算。
    { type: 'confirmStart' },
    { type: 'actionFinish' },
  ]);
  t.after(() => fs.rmSync(run.work, { recursive: true, force: true }));
  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);

  const plan = run.payload.steps[1].snapshot;
  assert.equal(plan.planVisible, true);
  assert.equal(plan.planIndex, 'evi');
  assert.match(plan.planBands, /缺少角色：蓝光/);
  assert.equal(plan.planConfirmDisabled, true, '缺蓝光时开算按钮必须 disabled');
  const blue = plan.planRoles.find((item) => item.role === 'blue');
  assert.ok(blue, '缺蓝光也要保留蓝光角色行');
  assert.equal(blue.band, '', '缺角色时该行波段应留空');
  assert.equal(plan.resultVisible, false);

  const attempted = run.payload.steps[2].snapshot;
  assert.equal(attempted.planVisible, true, '点击 disabled 按钮后仍停在方案卡');
  assert.equal(attempted.workingCount, 0, '没有真正开算就不该出现「工作中 · 计算中」');
  assert.equal(attempted.resultVisible, false);
  assert.equal(run.payload.computeRequests.length, 0, '角色未选全时不得调用 /index/compute');

  const after = run.payload.steps[3].snapshot;
  assert.equal(after.needsVisible, false, '按钮不可点时不会靠点击后停问兜底');
  assert.equal(after.resultVisible, false, '停问时不得写出假结果卡');
  assert.equal(after.hasLiveResult, false);
  assert.equal(after.liveResultRetained, false);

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
  const taskRoot = unconfirmed.payload.steps[0].snapshot.currentTaskRoot;
  assert.deepEqual(listTifs(path.join(taskRoot, 'results')), [], '未确认时 results/ 不得有新 tif');
});

test('隐藏窗：没打开影像也说算 NDVI 时出角色全空的活卡，但不可开算；评审示意态仍明确标注不是真结果', {
  timeout: 180000,
}, async (t) => {
  const run = await runWorkspace([
    // 空态 + 没有 @：仍要出活方案卡，而不是「还没有打开真实影像」。
    { type: 'submitComposer', text: '算 NDVI' },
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

  const emptyPlan = run.payload.steps[0].snapshot;
  assert.equal(emptyPlan.planVisible, true, '没打开影像也要出方案卡');
  assert.equal(emptyPlan.planIndex, 'ndvi');
  assert.equal(emptyPlan.planConfirmDisabled, true, '角色全空时开算按钮必须 disabled');
  assert.match(emptyPlan.planText, /NDVI = \(NIR/);
  assert.match(emptyPlan.planText, /本次不做云掩膜/);
  assert.deepEqual(emptyPlan.planRoles.map((item) => item.role), ['red', 'nir']);
  for (const role of emptyPlan.planRoles) {
    assert.equal(role.path, '', '没有打开影像、没有 @ 时角色行路径留空');
    assert.equal(role.band, '', '没有打开影像、没有 @ 时角色行波段留空');
  }
  assert.doesNotMatch(emptyPlan.liveText, /还没有打开真实影像/, '不要再用停问文案顶替方案卡');
  assert.equal(emptyPlan.workingCount, 0, '方案卡出现后「工作中」不能残留');
  assert.equal(emptyPlan.resultVisible, false);
  assert.deepEqual(listTifs(run.work), [], '未确认时工作区里不得有输出 tif');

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

test('指数结果快视图 ramp 映射：植被类用 Vegetation + 分位拉伸，NDWI 用水体，未知默认 heat', () => {
  const { resultPreviewRamp, resultPreviewRampRange } = require('../src/result-preview-ramp');
  assert.equal(resultPreviewRamp('ndvi'), 'vegetation');
  assert.equal(resultPreviewRamp('EVI'), 'vegetation');
  assert.equal(resultPreviewRamp('savi'), 'vegetation');
  assert.equal(resultPreviewRamp('ndwi'), 'water');
  // 与 openrs 结果查看器默认一致：2%–98% 分位拉伸，不再按指数写死物理值域。
  assert.equal(resultPreviewRampRange('ndvi'), null);
  assert.equal(resultPreviewRampRange('SAVI'), null);
  assert.equal(resultPreviewRampRange('evi'), null);
  assert.equal(resultPreviewRampRange('ndwi'), null);
  assert.equal(resultPreviewRamp('custom-index'), 'heat', '未知指数不能悄悄退回灰度或伪装成植被');
  assert.equal(resultPreviewRamp(''), 'heat');
  assert.equal(resultPreviewRampRange(''), null);
});

test('意图规则优先识别高分耕地提取，不落入 NDVI / EVI 指数方案', () => {
  const intent = require('../renderer/intent');
  for (const text of ['提取耕地', '高分耕地提取', 'HRCFR', '提取耕地，看看植被情况']) {
    const parsed = intent.parseIntent(text);
    assert.equal(parsed.kind, 'hrcfr', `${text} 应识别为高分耕地提取`);
    assert.equal(parsed.definition.name, '高分耕地提取');

    const plan = intent.planForIndex(text, null);
    assert.equal(plan.kind, 'hrcfr');
    assert.equal(plan.index, '');
    assert.deepEqual(plan.bands, {}, '高分耕地提取没有指数波段角色');
    assert.deepEqual(plan.definition.roles, []);
    assert.equal(plan.definition.requiredBandCount, 4);
  }
  assert.equal(intent.parseIntent('看看植被情况').index, 'ndvi', '普通植被意图仍走 NDVI');
  assert.deepEqual(intent.INDEX_ORDER, ['ndvi', 'ndwi', 'evi', 'savi']);
  assert.equal(intent.INDEXES.hrcfr, undefined, '高分耕地提取不能出现在指数下拉里');
});

test('意图规则覆盖植被、水体、EVI 与 SAVI；没有影像也返回角色全空草案', () => {
  const intent = require('../renderer/intent');
  assert.equal(intent.parseIntent('看看植被情况').index, 'ndvi');
  assert.equal(intent.parseIntent('看看水体').index, 'ndwi');
  assert.equal(intent.parseIntent('算一下 EVI').index, 'evi');
  assert.equal(intent.parseIntent('用 SAVI 看看稀疏植被').index, 'savi');
  assert.equal(intent.parseIntent('生成报告'), null);
  assert.equal(intent.parseIntent('什么是指数'), null, '只问概念不能当计算意图');

  const generic = intent.planForIndex('帮我计算指数', null);
  assert.ok(generic, '「帮我计算指数」应返回方案卡草案');
  assert.equal(generic.indexChosen, false, '不替用户预选指数');
  assert.deepEqual(generic.ambiguous, ['ndvi', 'ndwi', 'evi', 'savi']);
  assert.deepEqual(
    intent.INDEX_ORDER,
    ['ndvi', 'ndwi', 'evi', 'savi'],
    '下拉应列出四种指数',
  );
  assert.equal(intent.parseIntent('算一下指数').index, null);
  assert.equal(intent.parseIntent('计算指数').index, null);

  const empty = intent.planForIndex('算 NDVI', null);
  assert.ok(empty, '解析成功但没有影像时应返回草案，而不是 null');
  assert.deepEqual(empty.bands, {}, '无影像时角色波段全空');
  assert.deepEqual(empty.missing, ['red', 'nir']);
  assert.equal(empty.rolesInferred, false);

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
