'use strict';

/**
 * 高分耕地提取（HRCFR）真实推理验收。
 *
 * 用户说出「提取耕地 / 高分耕地提取 / HRCFR」时先出专用方案卡；点按钮后
 * 通过仓库内 HRCFR 算法包真正跑一次 CPU 推理，把单波段分类 GeoTIFF 和三色
 * 预览图写入任务 results/，并在对话里保留方案卡、结果卡与固定三类图例。
 * 切走再切回、整窗重启后卡片和画布仍在。
 */

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { launch } = require('../src/launch');
const { createReflectanceFixture, pythonPath } = require('./fixture-raster');
const { spawnSync } = require('node:child_process');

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

function inspectClassification(tifPath, previewPath) {
  const script = `
import json
import sys
import numpy as np
import rasterio
import cv2

with rasterio.open(sys.argv[1]) as dataset:
    values = dataset.read(1)
    info = {
        "count": int(dataset.count),
        "dtype": str(dataset.dtypes[0]),
        "crs": None if dataset.crs is None else dataset.crs.to_string(),
        "width": int(dataset.width),
        "height": int(dataset.height),
        "unique": [int(item) for item in np.unique(values)],
    }
image = cv2.imread(sys.argv[2])
if image is None:
    raise SystemExit("preview not readable")
rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
unique, counts = np.unique(rgb.reshape(-1, 3), axis=0, return_counts=True)
order = np.argsort(counts)[::-1]
info["preview_top_colors"] = [
    [int(value) for value in unique[index]] for index in order[:5]
]
print(json.dumps(info, ensure_ascii=False))
`;
  const result = spawnSync(pythonPath(), ['-c', script, tifPath, previewPath], {
    encoding: 'utf8',
  });
  assert.equal(result.status, 0, `检查分类结果失败：${result.stderr || result.stdout}`);
  return JSON.parse(result.stdout.trim());
}

test('隐藏窗：高分耕地提取真实推理、落盘后切回和重启仍在', {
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
  assert.equal(formatted.resultVisible, true, '用户点按钮后应追加真实结果卡');
  assert.equal(formatted.resultKind, 'hrcfr');
  assert.match(formatted.resultText, /高分耕地提取/);
  assert.match(formatted.resultText, /分类结果/);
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
  assert.ok(formatted.resultOutputPath, '真实结果卡必须带分类 GeoTIFF 路径');
  assert.match(formatted.resultPreviewPath, /_result\.jpg$/, '应写原脚本风格的三色预览图');
  assert.equal(formatted.resultPreviewMode, 'classification');
  assert.equal(formatted.hasLiveResult, true, '真实结果应接管画布');
  assert.equal(formatted.resultPaneVisible, true, '右侧画布应显示分类结果');
  assert.equal(first.payload.computeRequests.length, 0, '高分耕地提取不能走指数计算');
  assert.equal(first.payload.hrcfrRequests.length, 1, '点按钮后应真正请求 HRCFR 推理');
  assert.equal(first.payload.hrcfrRequests[0].source_path, fixture);
  assert.equal(first.payload.hrcfrRequests[0].confirmed, true);
  assert.equal(first.payload.chatRequests.length, 0);

  // 真推理应写出一份单波段分类 GeoTIFF，三色预览图颜色保持黑/绿/棕。
  const resultTifs = listTifs(task.results_dir);
  assert.equal(resultTifs.length, 1, '应写出且只写出一份分类结果');
  const classification = inspectClassification(resultTifs[0], formatted.resultPreviewPath);
  assert.equal(classification.count, 1, '分类结果必须是单波段');
  assert.equal(classification.dtype, 'uint8');
  assert.ok(classification.unique.every((value) => [0, 1, 2].includes(value)),
    `像元值只能为 0/1/2，实际 ${classification.unique}`);
  assert.equal(classification.crs, 'EPSG:32651', '有地理参考的输入应复制 CRS');
  assert.ok(
    classification.preview_top_colors.length > 0,
    '三色预览图必须可读',
  );
  const palette = [[0, 0, 0], [143, 209, 50], [182, 140, 16]];
  assert.ok(
    classification.preview_top_colors.every((color) => palette.some((expected) => (
      Math.abs(color[0] - expected[0]) <= 3
      && Math.abs(color[1] - expected[1]) <= 3
      && Math.abs(color[2] - expected[2]) <= 3
    ))),
    `预览图颜色只能来自黑/绿/棕调色板，实际 ${JSON.stringify(classification.preview_top_colors)}`,
  );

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
  assert.equal(resultCard.state, 'complete');
  assert.equal(resultCard.outputPath, resultTifs[0]);
  assert.equal(resultCard.previewMode, 'classification');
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
  assert.equal(switchedBack.resultOutputPath, resultTifs[0], '切回后结果卡仍指向分类 GeoTIFF');
  assert.equal(switchedBack.hasLiveResult, true, '切回后画布仍显示分类结果');
  assert.equal(first.payload.computeRequests.length, 0);
  assert.equal(first.payload.hrcfrRequests.length, 1, '切回不能重复触发推理');

  // 进程 B：同一工作区整窗重启，再从磁盘恢复同一段对话。
  const second = await runWorkspace([
    { type: 'workspace' },
    { type: 'conversationOpen', title: '高分耕地对话' },
    { type: 'folderList' },
    { type: 'computeInfo' },
  ], { base, workspaceRoot, configHome });
  assert.equal(second.code, 0, `重启进程失败：\n${second.output}`);

  const restored = second.payload.steps[1].snapshot;
  assert.equal(restored.currentConversationId, plannedConversationId);
  assert.equal(restored.planVisible, true, '重启后方案卡必须可见');
  assert.equal(restored.resultVisible, true, '重启后结果卡必须可见');
  assert.equal(restored.planKind, 'hrcfr');
  assert.equal(restored.resultKind, 'hrcfr');
  assert.equal(restored.planLocked, true, '重启后方案卡保持锁定');
  assert.equal(restored.planConfirmDisabled, true);
  assert.equal(restored.hrcfrImageDisabled, true);
  assert.equal(restored.hrcfrImageValue, fixture);
  assert.match(restored.planText, /高分耕地提取/);
  assert.match(restored.resultText, /高分耕地提取/);
  assert.match(restored.resultText, /分类结果/);
  assert.deepEqual(
    restored.hrcfrLegendRows.map((row) => row.color),
    ['#000000', 'rgb(143, 209, 50)', 'rgb(182, 140, 16)'],
  );
  assert.equal(restored.resultOutputPath, resultTifs[0]);
  assert.equal(restored.resultPreviewMode, 'classification');
  assert.equal(restored.hasLiveResult, true, '重启后画布应恢复分类结果');
  assert.equal(restored.resultPaneVisible, true);
  const listing = second.payload.steps[2].listing;
  assert.ok(
    (listing.files_by_kind?.results || []).some((file) => file.path === resultTifs[0]),
    '右侧「结果」分组应列出分类 GeoTIFF',
  );
  assert.equal(second.payload.computeRequests.length, 0, '重启后不能重复触发指数计算');
  assert.equal(second.payload.hrcfrRequests.length, 0, '重启后不能重复触发高分耕地推理');
});
