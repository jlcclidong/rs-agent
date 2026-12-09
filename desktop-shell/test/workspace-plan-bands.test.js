'use strict';

/**
 * 方案卡按角色选图选波段：
 *
 * - 一张多波段：两个角色同 path、不同 band；
 * - 两张单波段：角色 path 不同；
 * - 混用：多波段影像的某一波段 + 另一张单波段影像；
 * - 空卡、机器猜测「待确认」、NDVI/NDWI 歧义与 SAVI L。
 *
 * 全部走真实隐藏 Electron 窗口（--workspace-probe），只读临时目录夹具。
 */

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { spawnSync } = require('node:child_process');
const { launch } = require('../src/launch');
const {
  createFixtureGeoTiff,
  createIntegerDnFixture,
  createReflectanceFixture,
  pythonPath,
} = require('./fixture-raster');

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
  const base = options.base || fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-plan-bands-'));
  const workspaceRoot = options.workspaceRoot || path.join(base, 'workspace');
  const spec = path.join(base, 'probe.json');
  fs.writeFileSync(spec, JSON.stringify({ steps }), 'utf8');
  const sink = captureSink();
  const code = await launch({
    appPath: ROOT,
    userArgs: [`--workspace-probe=${spec}`],
    env: {
      ...process.env,
      RS_AGENT_WORKSPACE_ROOT: workspaceRoot,
    },
    stdout: sink,
    stderr: sink,
    forwardSignals: false,
    logger: { info() {}, warn() {}, error() {} },
  });
  return { code, output: sink.text(), base, payload: parseWorkspaceResult(sink.text()) };
}

function createWorkspaceTask(workspaceRoot, taskId, name) {
  fs.mkdirSync(workspaceRoot, { recursive: true });
  const script = [
    'from rs_agent.desktop.tasks import create_task',
    `create_task(${JSON.stringify(workspaceRoot)}, ${JSON.stringify(name)}, task_id=${JSON.stringify(taskId)})`,
  ].join('\n');
  const result = spawnSync(pythonPath(), ['-c', script], {
    cwd: path.resolve(ROOT, '..'),
    encoding: 'utf8',
  });
  assert.equal(result.status, 0, `创建测试任务失败：${result.stderr || result.stdout}`);
  return path.join(workspaceRoot, taskId);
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

test('意图歧义：同时命中植被与水体时返回 NDVI/NDWI 待选，不按关键词顺序偷定', () => {
  const intent = require('../renderer/intent');
  const parsed = intent.parseIntent('看看植被和水体');
  assert.ok(parsed, '同时像植被和水体仍应识别出意图');
  assert.equal(parsed.index, null);
  assert.deepEqual(parsed.ambiguous, ['ndvi', 'ndwi']);

  const plan = intent.planForIndex('看看植被和水体', null);
  assert.equal(plan.indexChosen, false);
  assert.deepEqual(plan.ambiguous, ['ndvi', 'ndwi']);
  assert.deepEqual(plan.bands, {}, '歧义草案也要保留空角色');
  assert.deepEqual(plan.missing, ['red', 'nir']);

  const explicit = intent.parseIntent('看看植被和水体，用 EVI');
  assert.equal(explicit.index, 'evi', '显式 EVI 时仍以显式指数为准');
  assert.deepEqual(explicit.ambiguous, []);
});

test('隐藏窗：一张多波段里为两个角色改不同波段，请求里的波段号跟着角色走', {
  timeout: 180000,
}, async (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-plan-multiband-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const fixture = createReflectanceFixture(path.join(dir, 'reflectance-4band.tif'));

  const run = await runWorkspace([
    { type: 'open', path: fixture },
    { type: 'submitComposer', text: '看看植被情况' },
    { type: 'planRole', options: { role: 'red', path: fixture, band: 2 } },
    { type: 'planRole', options: { role: 'nir', path: fixture, band: 3 } },
    { type: 'planCalibrationConfirm', options: { confirmed: true } },
    { type: 'confirmStart' },
    { type: 'actionFinish' },
  ]);
  t.after(() => fs.rmSync(run.base, { recursive: true, force: true }));
  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);

  const plan = run.payload.steps[3].snapshot;
  assert.equal(plan.planVisible, true);
  assert.equal(plan.planConfirmDisabled, true, '浮点缺 scale/offset 时确认前不能开算');
  assert.equal(plan.planCalibrationNeeded, true);
  const red = plan.planRoles.find((item) => item.role === 'red');
  const nir = plan.planRoles.find((item) => item.role === 'nir');
  assert.equal(red.path, fixture, '两个角色可以共用同一张影像');
  assert.equal(nir.path, fixture);
  assert.equal(red.band, '2');
  assert.equal(nir.band, '3');
  assert.equal(red.inferred, false);
  assert.equal(nir.inferred, false);

  const clarified = run.payload.steps[4].snapshot;
  assert.equal(clarified.planCalibrationConfirmed, true);
  assert.equal(clarified.planConfirmDisabled, false, '确认按当前数值直接算后可开算');

  const result = run.payload.steps[6].snapshot;
  assert.equal(result.resultVisible, true);
  assert.ok(fs.existsSync(result.resultOutputPath));

  const request = run.payload.computeRequests[0];
  assert.equal(request.bands.red.path, fixture);
  assert.equal(request.bands.nir.path, fixture);
  assert.equal(request.bands.red.band, 2, '改过的红光波段必须原样进入请求');
  assert.equal(request.bands.nir.band, 3, '改过的近红外波段必须原样进入请求');
});

test('隐藏窗：两张单波段各自成角色；再混用多波段 A 的某波段与单波段 B', {
  timeout: 180000,
}, async (t) => {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-plan-mixed-'));
  t.after(() => fs.rmSync(base, { recursive: true, force: true }));
  const workspaceRoot = path.join(base, 'workspace');
  const taskRoot = createWorkspaceTask(workspaceRoot, 'task-plan-mixed', '按角色选图任务');
  const redSingle = createReflectanceFixture(path.join(taskRoot, 'input', 'red-single.tif'), {
    roles: ['red'],
  });
  const nirSingle = createReflectanceFixture(path.join(taskRoot, 'input', 'nir-single.tif'), {
    roles: ['nir'],
  });
  const multi = createReflectanceFixture(path.join(taskRoot, 'input', 'multi-4band.tif'));

  const run = await runWorkspace([
    { type: 'taskOpen', taskRoot },
    // 没有打开影像、也没有 @：先出空卡；候选来自任务内 tif。
    { type: 'submitComposer', text: '算 NDVI' },
    { type: 'planRole', options: { role: 'red', path: redSingle, band: 1 } },
    { type: 'planRole', options: { role: 'nir', path: nirSingle, band: 1 } },
    { type: 'planCalibrationConfirm', options: { confirmed: true } },
    { type: 'confirmStart' },
    { type: 'actionFinish' },
    // 第二轮：多波段 A 的第 3 波段 + 单波段 B。
    { type: 'submitComposer', text: '算 NDVI' },
    { type: 'planRole', options: { role: 'red', path: multi, band: 3 } },
    { type: 'planRole', options: { role: 'nir', path: nirSingle, band: 1 } },
    { type: 'planCalibrationConfirm', options: { confirmed: true } },
    { type: 'confirmStart' },
    { type: 'actionFinish' },
  ], { workspaceRoot });
  t.after(() => fs.rmSync(run.base, { recursive: true, force: true }));
  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);

  const steps = run.payload.steps;
  const emptyPlan = steps[1].snapshot;
  assert.equal(emptyPlan.planVisible, true, '没有打开影像、没有 @ 也要出卡');
  assert.equal(emptyPlan.planConfirmDisabled, true, '角色为空时不能开算');
  assert.ok(emptyPlan.planImageCandidates.includes(redSingle), '任务内单波段 tif 应进影像候选');
  assert.ok(emptyPlan.planImageCandidates.includes(multi), '任务内多波段 tif 应进影像候选');

  const twoSingles = steps[4].snapshot;
  const red = twoSingles.planRoles.find((item) => item.role === 'red');
  const nir = twoSingles.planRoles.find((item) => item.role === 'nir');
  assert.equal(red.path, redSingle);
  assert.equal(nir.path, nirSingle);
  assert.notEqual(red.path, nir.path, '两张单波段时角色路径必须不同');
  assert.equal(twoSingles.planConfirmDisabled, false);

  const firstResult = steps[6].snapshot;
  assert.equal(firstResult.resultVisible, true);
  assert.ok(firstResult.resultOutputPath.startsWith(path.join(taskRoot, 'results')));

  const mixed = steps[10].snapshot;
  const mixedRed = mixed.planRoles.find((item) => item.role === 'red');
  const mixedNir = mixed.planRoles.find((item) => item.role === 'nir');
  assert.equal(mixedRed.path, multi);
  assert.equal(mixedNir.path, nirSingle);
  assert.equal(mixedRed.band, '3');
  assert.equal(mixedNir.band, '1');
  assert.equal(mixed.planConfirmDisabled, false);

  const secondResult = steps[12].snapshot;
  assert.equal(secondResult.resultVisible, true);

  const requests = run.payload.computeRequests;
  assert.equal(requests.length, 2);
  assert.notEqual(requests[0].bands.red.path, requests[0].bands.nir.path,
    '第一轮是两个独立文件，不能悄悄绑成同一张');
  assert.equal(requests[0].bands.red.band, 1);
  assert.equal(requests[0].bands.nir.band, 1);

  assert.equal(requests[1].bands.red.path, multi);
  assert.equal(requests[1].bands.red.band, 3);
  assert.equal(requests[1].bands.nir.path, nirSingle);
  assert.equal(requests[1].bands.nir.band, 1);
  assert.deepEqual(listTifs(path.join(taskRoot, 'results')).length, 2, '两轮结果都只写发起任务 results/');
});

test('隐藏窗：同 CRS 不同网格先说明并勾选确认，换回同网格则直接开算', {
  timeout: 180000,
}, async (t) => {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-plan-grid-'));
  t.after(() => fs.rmSync(base, { recursive: true, force: true }));
  const workspaceRoot = path.join(base, 'workspace');
  const taskRoot = createWorkspaceTask(workspaceRoot, 'task-plan-grid', '网格确认任务');
  const coarseRed = createReflectanceFixture(path.join(taskRoot, 'input', 'red-20m.tif'), {
    roles: ['red'],
    width: 32,
    height: 24,
    resolution: 20,
  });
  const fineNir = createReflectanceFixture(path.join(taskRoot, 'input', 'nir-10m.tif'), {
    roles: ['nir'],
    width: 64,
    height: 48,
    resolution: 10,
  });
  const sameGridRed = createReflectanceFixture(path.join(taskRoot, 'input', 'red-10m.tif'), {
    roles: ['red'],
  });
  const sameGridNir = createReflectanceFixture(path.join(taskRoot, 'input', 'nir-10m-b.tif'), {
    roles: ['nir'],
  });
  const sourceBytes = new Map([
    [coarseRed, fs.readFileSync(coarseRed)],
    [fineNir, fs.readFileSync(fineNir)],
    [sameGridRed, fs.readFileSync(sameGridRed)],
    [sameGridNir, fs.readFileSync(sameGridNir)],
  ]);

  const run = await runWorkspace([
    { type: 'taskOpen', taskRoot },
    { type: 'submitComposer', text: '算 NDVI' },
    { type: 'planRole', options: { role: 'red', path: coarseRed, band: 1 } },
    { type: 'planRole', options: { role: 'nir', path: fineNir, band: 1 } },
    // 未勾选确认时真实点击「开算」也应被 disabled 拦住。
    { type: 'confirmStart' },
    { type: 'planGridConfirm', options: { confirmed: true } },
    // 网格已确认但浮点仍缺 scale/offset：定标门禁仍要单独确认。
    { type: 'planCalibrationConfirm', options: { confirmed: true } },
    // 换回同网格影像：网格提示消失，但换图会同时清掉旧的定标确认。
    { type: 'planRole', options: { role: 'red', path: sameGridRed, band: 1 } },
    // 再换回不同网格：旧的「已确认重采样」必须失效并重新挡开算。
    { type: 'planRole', options: { role: 'red', path: coarseRed, band: 1 } },
    { type: 'planGridConfirm', options: { confirmed: true } },
    { type: 'planCalibrationConfirm', options: { confirmed: true } },
    { type: 'confirmStart' },
    { type: 'actionFinish' },
    // 对照：同网格两文件不再有网格提示，但浮点定标仍需确认一次。
    { type: 'submitComposer', text: '算 NDVI' },
    { type: 'planRole', options: { role: 'red', path: sameGridRed, band: 1 } },
    { type: 'planRole', options: { role: 'nir', path: sameGridNir, band: 1 } },
    { type: 'planCalibrationConfirm', options: { confirmed: true } },
    { type: 'confirmStart' },
    { type: 'actionFinish' },
  ], { workspaceRoot });
  t.after(() => fs.rmSync(run.base, { recursive: true, force: true }));
  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);

  const steps = run.payload.steps;
  const mismatch = steps[3].snapshot;
  assert.equal(mismatch.planGridState, 'needs_confirm');
  assert.equal(mismatch.planGridMismatch, true);
  assert.equal(mismatch.planGridResampleConfirmed, false);
  assert.equal(mismatch.planGridReferenceRole, 'nir', '参考应选 10 m 的近红外');
  assert.deepEqual(mismatch.planGridMismatchRoles, ['red']);
  assert.equal(mismatch.planGridConfirmVisible, true);
  assert.equal(mismatch.planConfirmDisabled, true, '未确认重采样前不能开算');
  assert.equal(mismatch.planCalibrationNeeded, true, '浮点缺 scale/offset 也要停问');
  assert.match(mismatch.planGridNotice, /bilinear/);
  assert.match(mismatch.planGridNotice, /重采样/);
  assert.match(mismatch.planGridNotice, /近红外/);
  assert.match(mismatch.planGridNotice, /20 × 20/);
  assert.match(mismatch.planText, /bilinear/);

  const blocked = steps[4].snapshot;
  assert.equal(blocked.planConfirmDisabled, true, '点击也应被 disabled 拦住');
  assert.equal(blocked.resultVisible, false);

  const gridConfirmed = steps[5].snapshot;
  assert.equal(gridConfirmed.planGridResampleConfirmed, true);
  assert.equal(gridConfirmed.planCalibrationConfirmed, false);
  assert.equal(gridConfirmed.planConfirmDisabled, true, '网格确认后仍要满足定标确认');

  const confirmed = steps[6].snapshot;
  assert.equal(confirmed.planCalibrationConfirmed, true);
  assert.equal(confirmed.planConfirmDisabled, false, '网格与定标都确认后可以开算');
  assert.match(confirmed.planText, /bilinear/);

  const backToSameGrid = steps[7].snapshot;
  assert.equal(backToSameGrid.planGridState, 'consistent');
  assert.equal(backToSameGrid.planGridMismatch, false);
  assert.equal(backToSameGrid.planGridNotice, '');
  assert.equal(backToSameGrid.planGridConfirmVisible, false);
  assert.equal(backToSameGrid.planCalibrationConfirmed, false, '换影像后必须清除旧定标确认');
  assert.equal(backToSameGrid.planConfirmDisabled, true, '定标未重新确认前仍不能开算');

  const changedBack = steps[8].snapshot;
  assert.equal(changedBack.planGridState, 'needs_confirm');
  assert.equal(changedBack.planGridResampleConfirmed, false, '换影像后必须清除旧确认');
  assert.equal(changedBack.planCalibrationConfirmed, false);
  assert.equal(changedBack.planConfirmDisabled, true);

  const firstResult = steps[12].snapshot;
  assert.equal(firstResult.resultVisible, true);
  assert.ok(firstResult.resultOutputPath.startsWith(path.join(taskRoot, 'results')));

  const sameGridPlan = steps[15].snapshot;
  assert.equal(sameGridPlan.planGridState, 'consistent');
  assert.equal(sameGridPlan.planGridMismatch, false);
  assert.equal(sameGridPlan.planGridNotice, '');
  assert.equal(sameGridPlan.planCalibrationNeeded, true);

  const sameGridReady = steps[16].snapshot;
  assert.equal(sameGridReady.planConfirmDisabled, false, '同网格两文件确认定标后可直接开算');

  const secondResult = steps[18].snapshot;
  assert.equal(secondResult.resultVisible, true);

  const requests = run.payload.computeRequests;
  assert.equal(requests.length, 2, '未确认的点击不应产生计算请求');
  assert.equal(requests[0].bands.red.path, coarseRed);
  assert.equal(requests[0].bands.nir.path, fineNir);
  assert.equal(requests[1].bands.red.path, sameGridRed);
  assert.equal(requests[1].bands.nir.path, sameGridNir);

  const resultTifs = listTifs(path.join(taskRoot, 'results'));
  assert.equal(resultTifs.length, 2, '两轮结果都写入任务 results/');
  for (const file of resultTifs) {
    assert.ok(!sourceBytes.has(file), '结果不能写成源影像');
  }
  for (const [file, bytes] of sourceBytes) {
    assert.ok(fs.readFileSync(file).equals(bytes), `源影像不应被覆盖：${file}`);
  }
});

test('隐藏窗：空卡、机器猜测待确认、NDVI/NDWI 歧义、SAVI L 都按人确认后才开算', {
  timeout: 180000,
}, async (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-plan-confirm-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  // 没有任何波段描述/标签：只能按堆叠顺序猜，必须标「待确认」。
  const guessed = createFixtureGeoTiff(path.join(dir, 'no-metadata-3band.tif'));
  const reflectance = createReflectanceFixture(path.join(dir, 'reflectance-4band.tif'));

  const run = await runWorkspace([
    // 还没有任务、没有影像、没有 @：空卡。
    { type: 'submitComposer', text: '算 NDVI' },
    { type: 'open', path: guessed },
    // 无描述三波段会按顺序猜绿/红/近红外，两个角色都待确认。
    { type: 'submitComposer', text: '看看植被情况' },
    { type: 'planRole', options: { role: 'red', band: 2 } },
    { type: 'planRole', options: { role: 'nir', band: 3 } },
    // 同时像植被和水体：先让人选指数。
    { type: 'submitComposer', text: '看看植被和水体' },
    { type: 'planIndex', options: { index: 'ndwi' } },
    // SAVI：L 默认 0.5 可见，可改。
    { type: 'submitComposer', text: '看看 SAVI' },
    { type: 'planSoilL', options: { value: 0.3 } },
    // 换成有角色描述的浮点影像，确认 SAVI 开算时把 L 一起发出去。
    { type: 'open', path: reflectance },
    { type: 'submitComposer', text: '看看 SAVI' },
    { type: 'planSoilL', options: { value: 0.3 } },
    { type: 'planCalibrationConfirm', options: { confirmed: true } },
    { type: 'confirmStart' },
    { type: 'actionFinish' },
  ]);
  t.after(() => fs.rmSync(run.base, { recursive: true, force: true }));
  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);

  const steps = run.payload.steps;
  const emptyPlan = steps[0].snapshot;
  assert.equal(emptyPlan.planVisible, true);
  assert.equal(emptyPlan.planConfirmDisabled, true);
  assert.equal(emptyPlan.planRoles.length, 2);
  for (const role of emptyPlan.planRoles) {
    assert.equal(role.path, '', '空卡角色路径留空');
    assert.equal(role.band, '', '空卡角色波段留空');
  }

  const guessedPlan = steps[2].snapshot;
  assert.equal(guessedPlan.planConfirmDisabled, true, '机器猜的波段未确认时不能开算');
  assert.ok(
    guessedPlan.planRoles.every((role) => role.inferred === true),
    '无描述三波段应把红/近红外都标待确认',
  );
  assert.match(guessedPlan.planText, /待确认/);

  const halfConfirmed = steps[3].snapshot;
  assert.equal(halfConfirmed.planConfirmDisabled, true, '只确认一个角色仍不能开算');
  const confirmed = steps[4].snapshot;
  assert.equal(confirmed.planConfirmDisabled, true, '整数 DN 还要在卡上确认定标系数');
  assert.equal(confirmed.planCalibrationNeeded, true);
  assert.equal(confirmed.planCalibrationInputVisible, true);

  const ambiguousPlan = steps[5].snapshot;
  assert.equal(ambiguousPlan.planIndexChosen, false);
  assert.deepEqual(ambiguousPlan.planAmbiguous, ['ndvi', 'ndwi']);
  assert.equal(ambiguousPlan.planConfirmDisabled, true, '指数未选定不能开算');
  assert.match(ambiguousPlan.planButton, /请先选择指数/);

  const picked = steps[6].snapshot;
  assert.equal(picked.planIndex, 'ndwi');
  assert.equal(picked.planIndexChosen, true);
  assert.deepEqual(picked.planAmbiguous, []);
  assert.match(picked.planFormula, /Green − NIR|Green - NIR/);
  assert.match(picked.planButton, /按 NDWI 开算/);

  const saviPlan = steps[7].snapshot;
  assert.equal(saviPlan.planIndex, 'savi');
  assert.equal(saviPlan.planSoilL, 0.5, 'SAVI L 默认 0.5');
  assert.match(saviPlan.planText, /土壤调节 L/);
  assert.match(saviPlan.planFormula, /L = 0\.5/);
  const changedL = steps[8].snapshot;
  assert.equal(changedL.planSoilL, 0.3);
  assert.match(changedL.planFormula, /L = 0\.3/);

  const saviNeedsCalibration = steps[11].snapshot;
  assert.equal(saviNeedsCalibration.planIndex, 'savi');
  assert.equal(saviNeedsCalibration.planConfirmDisabled, true, '浮点缺 scale/offset 时确认前不能开算');
  assert.equal(saviNeedsCalibration.planCalibrationNeeded, true);

  const readySavi = steps[12].snapshot;
  assert.equal(readySavi.planIndex, 'savi');
  assert.equal(readySavi.planCalibrationConfirmed, true);
  assert.equal(readySavi.planConfirmDisabled, false, '确认按当前数值直接算后可开算');

  const result = steps[14].snapshot;
  assert.equal(result.resultVisible, true);
  assert.equal(result.resultIndex, 'savi');
  const request = run.payload.computeRequests[0];
  assert.equal(request.index, 'savi');
  assert.deepEqual(request.params, { soil_l: 0.3 }, 'SAVI 的 L 必须随确认一起发给计算服务');
  assert.equal(request.bands.red.path, reflectance);
  assert.equal(request.bands.nir.path, reflectance);
});

test('隐藏窗：整型 DN 方案卡先说明缺失系数，identity 不能蒙混，确认后才开算且源文件不变', {
  timeout: 180000,
}, async (t) => {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-plan-integer-'));
  t.after(() => fs.rmSync(base, { recursive: true, force: true }));
  const workspaceRoot = path.join(base, 'workspace');
  const taskRoot = createWorkspaceTask(workspaceRoot, 'task-plan-integer', '整型 DN 任务');
  const fixture = createIntegerDnFixture(path.join(taskRoot, 'input', 'uint16-ndvi.tif'), {
    roles: ['red', 'nir'],
  });
  const sourceBytes = fs.readFileSync(fixture);

  const run = await runWorkspace([
    { type: 'taskOpen', taskRoot },
    { type: 'submitComposer', text: '算 NDVI' },
    { type: 'planRole', options: { role: 'red', path: fixture, band: 1 } },
    { type: 'planRole', options: { role: 'nir', path: fixture, band: 2 } },
    // 未确认时点按钮也必须被 disabled 拦住。
    { type: 'confirmStart' },
    // 整型不能用 identity 1/0 蒙混。
    {
      type: 'planCalibrationConfirm',
      options: { confirmed: true, bands: { red: { scale: 1, offset: 0 }, nir: { scale: 1, offset: 0 } } },
    },
    // 使用提示值/确认系数后才可开算。
    {
      type: 'planCalibrationConfirm',
      options: { confirmed: true, bands: { red: { scale: 0.0001, offset: 0 }, nir: { scale: 0.0001, offset: 0 } } },
    },
    { type: 'confirmStart' },
    { type: 'actionFinish' },
  ], { workspaceRoot });
  t.after(() => fs.rmSync(run.base, { recursive: true, force: true }));
  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);

  const steps = run.payload.steps;
  const planned = steps[3].snapshot;
  assert.equal(planned.planVisible, true);
  assert.equal(planned.planConfirmDisabled, true, '整型 DN 未确认前不能开算');
  assert.equal(planned.planCalibrationState, 'needs_confirm');
  assert.equal(planned.planCalibrationNeeded, true);
  assert.equal(planned.planCalibrationConfirmed, false);
  assert.match(planned.planCalibrationNotice, /整数/);
  assert.match(planned.planCalibrationNotice, /uint16/);
  assert.match(planned.planCalibrationNotice, /scale\/offset/);
  assert.equal(planned.planCalibrationInputVisible, true, '整型要能在卡上编辑 scale/offset');
  assert.equal(planned.planCalibrationConfirmVisible, true);
  const red = planned.planCalibrationRoles.find((item) => item.role === 'red');
  assert.equal(red.integer, true);
  assert.equal(red.dtype, 'uint16');
  assert.equal(red.scaleOffsetPresent, false, '无标签的整数 DN 没有可靠系数');

  const blocked = steps[4].snapshot;
  assert.equal(blocked.planConfirmDisabled, true, '点击也应被 disabled 拦住');
  assert.equal(blocked.resultVisible, false);

  const identity = steps[5].snapshot;
  assert.equal(identity.planCalibrationConfirmed, false, '整型不能用 identity 1/0 蒙混');
  assert.equal(identity.planConfirmDisabled, true);

  const confirmed = steps[6].snapshot;
  assert.equal(confirmed.planCalibrationConfirmed, true);
  assert.equal(confirmed.planConfirmDisabled, false, '确认非 identity 系数后可开算');

  const result = steps[8].snapshot;
  assert.equal(result.resultVisible, true);
  assert.ok(result.resultOutputPath.startsWith(path.join(taskRoot, 'results')));
  assert.equal(fs.readFileSync(fixture).equals(sourceBytes), true, '源文件字节不能变');
  assert.ok(!fs.readFileSync(result.resultOutputPath).equals(sourceBytes));

  const request = run.payload.computeRequests[0];
  assert.equal(request.calibrationConfirmed, true, '需要时请求必须带 calibrationConfirmed');
  assert.equal(request.bands.red.scale, 0.0001);
  assert.equal(request.bands.red.offset, 0);
  assert.equal(request.bands.nir.scale, 0.0001);
  assert.equal(request.bands.nir.offset, 0);
  assert.equal(request.bands.red.path, fixture);
});

test('隐藏窗：浮点缺 scale/offset 先停问，勾选按当前数值直接算后可开算且不传显式系数', {
  timeout: 180000,
}, async (t) => {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-plan-float-'));
  t.after(() => fs.rmSync(base, { recursive: true, force: true }));
  const workspaceRoot = path.join(base, 'workspace');
  const taskRoot = createWorkspaceTask(workspaceRoot, 'task-plan-float', '未缩放浮点任务');
  const fixture = createReflectanceFixture(path.join(taskRoot, 'input', 'float-unscaled.tif'));

  const run = await runWorkspace([
    { type: 'taskOpen', taskRoot },
    { type: 'submitComposer', text: '算 NDVI' },
    { type: 'planRole', options: { role: 'red', path: fixture, band: 3 } },
    { type: 'planRole', options: { role: 'nir', path: fixture, band: 4 } },
    // 程序化 confirm 也不能绕过定标门禁。
    { type: 'confirm' },
    { type: 'confirmStart' },
    { type: 'planCalibrationConfirm', options: { confirmed: true } },
    { type: 'confirmStart' },
    { type: 'actionFinish' },
  ], { workspaceRoot });
  t.after(() => fs.rmSync(run.base, { recursive: true, force: true }));
  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);

  const steps = run.payload.steps;
  const planned = steps[3].snapshot;
  assert.equal(planned.planConfirmDisabled, true, '浮点缺 scale/offset 未确认前不能开算');
  assert.equal(planned.planCalibrationNeeded, true);
  assert.match(planned.planCalibrationNotice, /浮点/);
  assert.match(planned.planCalibrationNotice, /float32/);
  assert.match(planned.planCalibrationNotice, /缺少可靠 scale\/offset/);
  assert.equal(planned.planCalibrationConfirmVisible, true);
  assert.equal(planned.planCalibrationInputVisible, false, '浮点直接算不需要填系数');

  const bypassed = steps[4].snapshot;
  assert.equal(bypassed.resultVisible, false, '程序化 confirm 不能绕过定标门禁');
  assert.equal(bypassed.needsVisible, true);
  assert.equal(bypassed.needsReason, 'plan_calibration_unconfirmed');

  const blocked = steps[5].snapshot;
  assert.equal(blocked.planConfirmDisabled, true);

  const confirmed = steps[6].snapshot;
  assert.equal(confirmed.planCalibrationConfirmed, true);
  assert.equal(confirmed.planConfirmDisabled, false);

  const result = steps[8].snapshot;
  assert.equal(result.resultVisible, true);
  assert.ok(result.resultOutputPath.startsWith(path.join(taskRoot, 'results')));

  const request = run.payload.computeRequests[0];
  assert.equal(request.calibrationConfirmed, true);
  assert.equal(request.bands.red.scale, undefined, '按当前数值直接算不传显式 scale');
  assert.equal(request.bands.red.offset, undefined, '按当前数值直接算不传显式 offset');
});

test('隐藏窗：文件里已有明确浮点 scale/offset 时不打扰，直接可开算', {
  timeout: 180000,
}, async (t) => {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-plan-calibrated-'));
  t.after(() => fs.rmSync(base, { recursive: true, force: true }));
  const workspaceRoot = path.join(base, 'workspace');
  const taskRoot = createWorkspaceTask(workspaceRoot, 'task-plan-calibrated', '已定标浮点任务');
  const fixture = createReflectanceFixture(path.join(taskRoot, 'input', 'float-calibrated.tif'), {
    scale: 0.0001,
    offset: -0.1,
  });

  const run = await runWorkspace([
    { type: 'taskOpen', taskRoot },
    { type: 'submitComposer', text: '算 NDVI' },
    { type: 'planRole', options: { role: 'red', path: fixture, band: 3 } },
    { type: 'planRole', options: { role: 'nir', path: fixture, band: 4 } },
    { type: 'confirmStart' },
    { type: 'actionFinish' },
  ], { workspaceRoot });
  t.after(() => fs.rmSync(run.base, { recursive: true, force: true }));
  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);

  const steps = run.payload.steps;
  const planned = steps[3].snapshot;
  assert.equal(planned.planCalibrationState, 'consistent');
  assert.equal(planned.planCalibrationNeeded, false);
  assert.equal(planned.planCalibrationConfirmVisible, false, '已明确写 scale/offset 的浮点不应再停问');
  // 已定标浮点会在角色齐备时直接开算；计算中按钮暂时禁用，结果随后出现。
  assert.equal(planned.planConfirmDisabled, true, '已定标浮点会直接开算，计算中按钮暂时禁用');

  const result = steps[5].snapshot;
  assert.equal(result.resultVisible, true);
  assert.ok(result.resultOutputPath.startsWith(path.join(taskRoot, 'results')));
  const request = run.payload.computeRequests[0];
  assert.equal(request.calibrationConfirmed, false, '无需用户额外确认时不谎报已确认');
  assert.equal(request.bands.red.scale, undefined);
});
