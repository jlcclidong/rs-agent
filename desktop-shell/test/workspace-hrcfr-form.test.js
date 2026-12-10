'use strict';

/**
 * 高分耕地提取（HRCFR）界面形式验收。
 *
 * 这一版不接入推理：用户说出「提取耕地 / 高分耕地提取 / HRCFR」时只出专用
 * 方案卡，点按钮后追加形式结果卡，不调用模型、不请求 /index/compute、不写
 * results/，也不把右侧画布改成假结果。方案卡与结果卡都要能随对话落盘，
 * 切走再切回、整窗重启后仍在。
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

async function runWorkspace(steps, { base, workspaceRoot, configHome }) {
  const work = base || fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-hrcfr-'));
  fs.mkdirSync(configHome, { recursive: true });
  const emptyEnv = path.join(work, 'empty.env');
  fs.writeFileSync(emptyEnv, '', 'utf8');
  const spec = path.join(work, `probe-${Date.now()}-${Math.random()}.json`);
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
  fs.rmSync(spec, { force: true });
  return { code, output: sink.text(), payload: parseWorkspaceResult(sink.text()) };
}

function listTifs(directory) {
  if (!directory || !fs.existsSync(directory)) {
    return [];
  }
  const found = [];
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

test('隐藏窗：高分耕地提取只出形式方案卡与形式结果卡，落盘后切回和重启仍在', {
  timeout: 240000,
}, async (t) => {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-hrcfr-case-'));
  t.after(() => fs.rmSync(base, { recursive: true, force: true }));
  const workspaceRoot = path.join(base, 'workspace');
  const configHome = path.join(base, 'config');
  const fixture = createReflectanceFixture(path.join(base, 'hrcfr-4band.tif'));

  // 进程 A：出方案卡 → 点按钮追加形式结果卡 → 切走再切回。
  const first = await runWorkspace([
    { type: 'taskCreate', name: '高分耕地形式任务' },
    { type: 'conversationCreate', title: '高分耕地对话' },
    { type: 'open', path: fixture },
    // 同一句同时像植被，也必须以 HRCFR 为准，不能弹 NDVI 方案卡。
    { type: 'submitComposer', text: '提取耕地，看看植被情况' },
    { type: 'confirmStart' },
    { type: 'actionFinish' },
    { type: 'computeInfo' },
    { type: 'conversationCreate', title: '另一段' },
    { type: 'conversationOpen', title: '高分耕地对话' },
    { type: 'computeInfo' },
  ], { base, workspaceRoot, configHome });
  assert.equal(first.code, 0, `首次进程失败：\n${first.output}`);

  const task = first.payload.steps[0].response.task;
  const planned = first.payload.steps[3].snapshot;
  assert.equal(planned.planVisible, true, '高分耕地提取应先出专用方案卡');
  assert.equal(planned.planKind, 'hrcfr');
  assert.equal(planned.planIndex, '', 'HRCFR 不是指数，不能带指数键');
  assert.match(planned.planText, /高分耕地提取/);
  assert.match(planned.planText, /前 4 个波段/);
  assert.match(planned.planButton, /按高分耕地提取开算/);
  assert.equal(planned.planConfirmDisabled, false, '影像已打开时按钮可点');
  assert.equal(planned.planLocked, false, '点按钮前不能锁方案卡');
  assert.equal(planned.resultVisible, false, '不能自动生成结果');
  assert.equal(planned.hrcfrImageVisible, true, '只需要一幅输入影像选择');
  assert.equal(planned.hrcfrImageValue, fixture, '默认带入当前打开影像');
  assert.equal(planned.hrcfrImageDisabled, false);
  assert.equal(planned.hrcfrRoleRowCount, 0, '不能出现指数波段角色行');
  assert.equal(planned.hrcfrIndexSelectVisible, false, '不能出现指数下拉');
  assert.equal(planned.hrcfrCalibrationInputVisible, false, '不能出现 scale/offset');
  assert.equal(first.payload.computeRequests.length, 0, '方案卡阶段不能自动开算');
  assert.equal(first.payload.chatRequests.length, 0, '高分耕地提取不应调用模型');

  const plannedConversationId = planned.currentConversationId;
  assert.ok(plannedConversationId && !plannedConversationId.startsWith('draft-'),
    '方案卡出现后对话应已落盘');

  const formatted = first.payload.steps[5].snapshot;
  assert.equal(formatted.resultVisible, true, '用户点按钮后应追加形式结果卡');
  assert.equal(formatted.resultKind, 'hrcfr');
  assert.match(formatted.resultText, /高分耕地提取/);
  assert.match(formatted.resultText, /形式展示，尚未真实推理/);
  assert.equal(formatted.planLocked, true, '结果出现后方案卡应锁住');
  assert.equal(formatted.planConfirmDisabled, true, '锁住后计算按钮不可点');
  assert.equal(formatted.hrcfrImageDisabled, true, '锁住后影像选择不可改');
  assert.equal(formatted.planButton, '已按高分耕地提取开算');
  assert.equal(formatted.hrcfrLegendRows.length, 3, '图例必须固定三行');
  assert.deepEqual(
    formatted.hrcfrLegendRows.map((row) => row.classId),
    ['0', '1', '2'],
  );
  assert.deepEqual(
    formatted.hrcfrLegendRows.map((row) => row.color),
    ['#000000', 'rgb(143, 209, 50)', 'rgb(182, 140, 16)'],
  );
  assert.deepEqual(
    formatted.hrcfrLegendRows.map((row) => row.text),
    ['类别 0', '类别 1', '类别 2'],
    '图例只写类别编号，不写耕地等类别名称',
  );
  assert.equal(formatted.resultOutputPath, '', '形式结果卡不能有结果文件路径');
  assert.equal(formatted.resultPreviewPath, '', '形式结果卡不能接管结果预览');
  assert.equal(formatted.hasLiveResult, false, '形式结果卡不能当成真实计算结果');
  assert.equal(formatted.resultPaneVisible, false, '右侧画布不能改成假结果');
  assert.equal(first.payload.computeRequests.length, 0, '点按钮也不能请求真实计算');
  assert.equal(first.payload.chatRequests.length, 0);

  // 不往任务 results/ 写任何文件。
  assert.deepEqual(listTifs(task.results_dir), [], '形式展示不得写 results/ 分类结果');

  // 方案卡与结果卡都应落盘；切走后不能只剩纯文本历史。
  const conversationFile = path.join(
    task.root,
    'conversations',
    `${plannedConversationId}.json`,
  );
  assert.ok(fs.existsSync(conversationFile), '会话 JSON 应已落盘');
  const stored = JSON.parse(fs.readFileSync(conversationFile, 'utf8'));
  const planCard = stored.cards.find((card) => card.type === 'plan');
  const resultCard = stored.cards.find((card) => card.type === 'hrcfr-result');
  assert.ok(planCard, '应落盘高分耕地提取方案卡');
  assert.ok(resultCard, '应落盘高分耕地提取结果卡');
  assert.equal(planCard.kind, 'hrcfr');
  assert.equal(planCard.index, '');
  assert.equal(planCard.sourcePath, fixture);
  assert.equal(planCard.confirmed, true, '点按钮后方案卡应以锁定状态落盘');
  assert.equal(resultCard.kind, 'hrcfr');
  assert.equal(resultCard.title, '高分耕地提取');
  assert.equal(resultCard.state, 'form-only');
  assert.doesNotMatch(JSON.stringify(stored.cards), /data:image/, '卡片 JSON 不得塞入 dataURL');

  const switchedBack = first.payload.steps[8].snapshot;
  assert.equal(switchedBack.currentConversationId, plannedConversationId);
  assert.equal(switchedBack.planVisible, true, '切回后方案卡仍在');
  assert.equal(switchedBack.resultVisible, true, '切回后结果卡仍在');
  assert.equal(switchedBack.planKind, 'hrcfr');
  assert.equal(switchedBack.resultKind, 'hrcfr');
  assert.equal(switchedBack.planLocked, true, '切回后方案卡保持锁定');
  assert.equal(switchedBack.hrcfrImageDisabled, true);
  assert.equal(switchedBack.hrcfrLegendRows.length, 3);
  assert.equal(first.payload.computeRequests.length, 0);

  // 进程 B：同一工作区整窗重启，再从磁盘恢复同一段对话。
  const second = await runWorkspace([
    { type: 'workspace' },
    { type: 'conversationOpen', title: '高分耕地对话' },
    { type: 'computeInfo' },
  ], { base, workspaceRoot, configHome });
  assert.equal(second.code, 0, `重启进程失败：\n${second.output}`);

  const restored = second.payload.steps[1].snapshot;
  assert.equal(restored.currentConversationId, plannedConversationId);
  assert.equal(restored.planVisible, true, '重启后方案卡必须可见');
  assert.equal(restored.resultVisible, true, '重启后形式结果卡必须可见');
  assert.equal(restored.planKind, 'hrcfr');
  assert.equal(restored.resultKind, 'hrcfr');
  assert.equal(restored.planLocked, true, '重启后方案卡保持锁定');
  assert.equal(restored.planConfirmDisabled, true);
  assert.equal(restored.hrcfrImageDisabled, true);
  assert.equal(restored.hrcfrImageValue, fixture);
  assert.match(restored.planText, /高分耕地提取/);
  assert.match(restored.resultText, /形式展示，尚未真实推理/);
  assert.deepEqual(
    restored.hrcfrLegendRows.map((row) => row.color),
    ['#000000', 'rgb(143, 209, 50)', 'rgb(182, 140, 16)'],
  );
  assert.equal(restored.resultOutputPath, '');
  assert.equal(restored.hasLiveResult, false);
  assert.equal(second.payload.computeRequests.length, 0, '重启后不能重复触发计算');
});
