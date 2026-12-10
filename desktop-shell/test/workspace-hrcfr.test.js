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

/**
 * 现场生成高分耕地文件：一张带样例计数的分类 GeoTIFF、同名三色 JPG，
 * 以及一张没有 JPG 配套的小分类图（波段描述写 cropland_class）。
 */
function createCroplandFixtures(directory) {
  fs.mkdirSync(directory, { recursive: true });
  const script = `
import json
import os
import sys
import numpy as np
import rasterio
import cv2
from rasterio.transform import from_origin

base = sys.argv[1]
profile = {
    "driver": "GTiff",
    "height": 1024,
    "width": 1024,
    "count": 1,
    "dtype": "uint8",
    "crs": "EPSG:32651",
    "transform": from_origin(500000, 5000000, 10, 10),
}
# 样例计数：背景色 93053，水稻 0，玉米 955523，总像元 1048576。
values = np.zeros((1024, 1024), dtype=np.uint8)
values.reshape(-1)[93053:] = 2
sample = os.path.join(base, "tile_K51E001020_150_cropland.tif")
with rasterio.open(sample, "w", **profile) as dataset:
    dataset.write(values, 1)
    dataset.set_band_description(1, "cropland_class")

small_profile = dict(profile)
small_profile.update({"height": 3, "width": 4})
small = np.array([[0, 1, 2, 0], [2, 1, 0, 2], [0, 2, 1, 0]], dtype=np.uint8)
fallback = os.path.join(base, "fallback_class.tif")
with rasterio.open(fallback, "w", **small_profile) as dataset:
    dataset.write(small, 1)
    dataset.set_band_description(1, "cropland_class")

rgb = np.zeros((3, 4, 3), dtype=np.uint8)
rgb[0, 0] = [143, 209, 50]
rgb[0, 1] = [182, 140, 16]
rgb[1, 2] = [143, 209, 50]
rgb[2, 3] = [182, 140, 16]
preview = os.path.join(base, "tile_K51E001020_150_result.jpg")
if not cv2.imwrite(preview, cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)):
    raise SystemExit("cannot write jpeg")
print(json.dumps({"sample": sample, "fallback": fallback, "preview": preview}, ensure_ascii=False))
`;
  const result = spawnSync(pythonPath(), ['-c', script, directory], { encoding: 'utf8' });
  assert.equal(result.status, 0, `生成高分耕地夹具失败：${result.stderr || result.stdout}`);
  return JSON.parse(result.stdout.trim());
}

/** 读取文件夹预览返回的 PNG dataURL，核对固定三色像素。 */
function inspectPreviewPngDataUrl(dataUrl) {
  const match = /^data:image\/png;base64,(.+)$/.exec(String(dataUrl || ''));
  assert.ok(match, '文件夹预览应返回 PNG dataURL');
  const script = `
import base64
import json
import sys
import numpy as np
import cv2

data = base64.b64decode(sys.stdin.read())
image = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
unique = np.unique(rgb.reshape(-1, 3), axis=0)
print(json.dumps([[int(value) for value in color] for color in unique], ensure_ascii=False))
`;
  const result = spawnSync(pythonPath(), ['-c', script], {
    input: match[1],
    encoding: 'utf8',
  });
  assert.equal(result.status, 0, `检查预览 PNG 失败：${result.stderr || result.stdout}`);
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
    ['背景色', '水稻', '玉米'],
    '图例按固定颜色写背景色、水稻、玉米名称',
  );
  assert.ok(formatted.resultOutputPath, '真实结果卡必须带分类 GeoTIFF 路径');
  assert.match(formatted.resultPreviewPath, /_result\.jpg$/, '应写原脚本风格的三色预览图');
  assert.equal(formatted.resultPreviewMode, 'classification');
  assert.ok(!formatted.resultStatsLabels.includes('像元值'), '结果卡不再单列「像元值」');
  assert.match(formatted.resultStatsText, /像元统计/);
  assert.match(
    formatted.resultStatsText,
    /背景色 \d+\.\d%；水稻 \d+\.\d%；玉米 \d+\.\d%/,
    '像元统计必须固定三类顺序并显示一位小数百分比',
  );
  assert.equal(formatted.hrcfrCompareVisible, true, '高分耕地结果卡应有「与来源对比」');
  assert.equal(formatted.hrcfrCompareText, '与来源对比');
  assert.match(formatted.hrcfrCompareClass, /btn-primary/);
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
  assert.ok(!switchedBack.resultStatsLabels.includes('像元值'));
  assert.match(switchedBack.resultStatsText, /背景色 \d+\.\d%；水稻 \d+\.\d%；玉米 \d+\.\d%/);
  assert.equal(switchedBack.hrcfrCompareVisible, true, '切回后「与来源对比」仍在');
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
  assert.ok(!restored.resultStatsLabels.includes('像元值'));
  assert.match(restored.resultStatsText, /背景色 \d+\.\d%；水稻 \d+\.\d%；玉米 \d+\.\d%/);
  assert.equal(restored.hrcfrCompareVisible, true, '重启恢复后「与来源对比」必须仍由结果卡生成');
  assert.equal(restored.hrcfrCompareText, '与来源对比');
  assert.equal(restored.sourceSnapshotAvailable, true, '恢复后的 liveResult 仍带来源快照');
  assert.equal(restored.resultSrcKind, 'data-url', '恢复后的 liveResult 仍带三色分类预览');
  const listing = second.payload.steps[2].listing;
  assert.ok(
    (listing.files_by_kind?.results || []).some((file) => file.path === resultTifs[0]),
    '右侧「结果」分组应列出分类 GeoTIFF',
  );
  assert.equal(second.payload.computeRequests.length, 0, '重启后不能重复触发指数计算');
  assert.equal(second.payload.hrcfrRequests.length, 0, '重启后不能重复触发高分耕地推理');
});

test('隐藏窗：高分耕地结果卡百分比、与来源对比、文件夹彩色预览', {
  timeout: 180000,
}, async (t) => {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-hrcfr-display-'));
  t.after(() => fs.rmSync(base, { recursive: true, force: true }));
  const workspaceRoot = path.join(base, 'workspace');
  const configHome = path.join(base, 'config');
  const fixture = createReflectanceFixture(path.join(base, 'hrcfr-4band.tif'));

  // 进程 A：只建任务并用高分耕地意图生成一段真实对话；随后在任务 results/
  // 里放分类图与三色 JPG，并写入一张带样例计数的 hrcfr-result 卡，
  // 模拟切回/重启后的恢复。
  const first = await runWorkspace([
    { type: 'taskCreate', name: '高分耕地显示任务' },
    { type: 'submitComposer', text: '提取耕地' },
  ], { base, workspaceRoot, configHome });
  assert.equal(first.code, 0, `首次进程失败：\n${first.output}`);
  const task = first.payload.steps[0].response.task;
  const conversationId = first.payload.steps[1].snapshot.currentConversationId;
  assert.ok(conversationId && !conversationId.startsWith('draft-'), '对话应已落盘');

  const files = createCroplandFixtures(task.results_dir);
  const conversationFile = path.join(
    task.root,
    'conversations',
    `${conversationId}.json`,
  );
  const stored = JSON.parse(fs.readFileSync(conversationFile, 'utf8'));
  stored.cards = [{
    type: 'hrcfr-result',
    version: 1,
    kind: 'hrcfr',
    planId: '',
    title: '高分耕地提取',
    sourcePath: fixture,
    sourceName: path.basename(fixture),
    sourceLayerId: fixture,
    sourcePreviewPath: '',
    state: 'complete',
    outputPath: files.sample,
    resultsDir: task.results_dir,
    previewPath: files.preview,
    previewPngPath: files.preview,
    previewMode: 'classification',
    width: 1024,
    height: 1024,
    uniqueClasses: [0, 2],
    classCounts: [
      { value: 0, count: 93053 },
      { value: 2, count: 955523 },
    ],
    totalPixels: 1048576,
    completedAt: '2026-01-01T00:00:00Z',
  }];
  fs.writeFileSync(conversationFile, JSON.stringify(stored, null, 2), 'utf8');

  // 进程 B：恢复结果卡 → 文件夹点选分类图（优先 JPG）→ 无 JPG 时固定三色
  // → 点选三色 JPG 直接预览。
  const second = await runWorkspace([
    { type: 'workspace' },
    { type: 'conversationOpen', conversationId },
    { type: 'folderList' },
    { type: 'folderClick', path: files.sample },
    { type: 'folderSelect', path: files.fallback },
    { type: 'folderClick', path: files.preview },
  ], { base, workspaceRoot, configHome });
  assert.equal(second.code, 0, `恢复进程失败：\n${second.output}`);

  const restored = second.payload.steps[1].snapshot;
  assert.equal(restored.resultVisible, true, '恢复后高分耕地结果卡仍在');
  assert.equal(restored.resultKind, 'hrcfr');
  assert.deepEqual(
    restored.resultStatsLabels,
    ['分类 GeoTIFF', '尺寸', '像元统计'],
    '不再单列「像元值」，只保留分类文件、尺寸和像元统计',
  );
  assert.match(
    restored.resultStatsText,
    /背景色 8\.9%；水稻 0\.0%；玉米 91\.1%/,
    '像元统计应按总像元换算成百分比，缺类补 0.0%',
  );
  assert.match(
    restored.resultText,
    /分类 GeoTIFF 为单波段，像元值 0、1、2，分别对应背景色、水稻、玉米。/,
    '底部说明保留',
  );
  assert.equal(restored.hrcfrCompareVisible, true, '恢复后结果卡仍有「与来源对比」');
  assert.equal(restored.hrcfrCompareText, '与来源对比');
  assert.match(restored.hrcfrCompareClass, /btn-primary/);
  assert.equal(restored.hasLiveResult, true, '恢复后结果仍接管画布');
  assert.equal(restored.resultPreviewMode, 'classification');
  assert.equal(restored.resultSrcKind, 'data-url', '结果侧恢复三色分类预览');
  assert.equal(restored.sourceSnapshotAvailable, true, '来源侧快照仍在，可与结果对比');
  assert.equal(restored.sourcePaneMatchesResult, false, '来源不能用结果图顶替');
  assert.equal(restored.resultPreviewPath, files.preview, '结果预览仍指向三色 JPG');

  const listing = second.payload.steps[2].listing;
  const resultFiles = listing.files_by_kind?.results || [];
  assert.ok(resultFiles.some((file) => file.path === files.preview), '结果分组应列出三色 JPG');
  const jpgEntry = resultFiles.find((file) => file.path === files.preview);
  assert.equal(jpgEntry.is_preview_image, true, '三色 JPG 可点文件名预览');
  assert.equal(jpgEntry.is_raster, false, '三色 JPG 不进入两景对比勾选');

  const fromTif = second.payload.steps[3].snapshot;
  assert.equal(second.payload.steps[3].ok, true);
  assert.equal(fromTif.viewingRasterPath, files.sample);
  assert.equal(fromTif.viewingPreviewMode, 'classification');
  assert.equal(
    fromTif.viewingPreviewPath,
    files.preview,
    '点分类 GeoTIFF 时优先显示同名三色 JPG，而不是黑白单波段',
  );
  assert.doesNotMatch(fromTif.toastText, /报告文件/);

  const fallbackResult = second.payload.steps[4].response;
  assert.equal(fallbackResult.ok, true, '没有 JPG 时仍应生成彩色预览');
  assert.equal(fallbackResult.preview.mode, 'classification');
  assert.match(fallbackResult.preview.previewPath, /\.tif$/i, '固定三色预览走预览缓存 GeoTIFF');
  assert.notEqual(fallbackResult.preview.previewPath, files.preview);
  assert.deepEqual(
    inspectPreviewPngDataUrl(fallbackResult.previewDataUrl),
    [[0, 0, 0], [143, 209, 50], [182, 140, 16]],
    '无 JPG 时必须按固定三色上色，不能做灰度拉伸',
  );
  const fallbackSnapshot = second.payload.steps[4].snapshot;
  assert.equal(fallbackSnapshot.viewingRasterPath, files.fallback);
  assert.equal(fallbackSnapshot.viewingPreviewMode, 'classification');

  const fromJpg = second.payload.steps[5].snapshot;
  assert.equal(second.payload.steps[5].ok, true);
  assert.equal(fromJpg.viewingRasterPath, files.preview);
  assert.equal(fromJpg.viewingRasterName, path.basename(files.preview));
  assert.equal(fromJpg.viewingPreviewMode, 'classification');
  assert.equal(fromJpg.viewingPreviewPath, files.preview);
  assert.match(fromJpg.toastText, /正在预览/);
  assert.doesNotMatch(
    fromJpg.toastText,
    /当前只在画布预览栅格影像/,
    '三色 JPG 不应再被「只能预览栅格」拦下',
  );
  assert.equal(fromJpg.folderCheckboxCount, 2, '两景对比勾选仍只针对两张 GeoTIFF');
  assert.equal(fromJpg.folderItemCount, 3, '结果分组同时列出两张 GeoTIFF 和一张 JPG');
  assert.deepEqual(fromJpg.folderCompareSelection, [], 'JPG 未进入两景对比勾选');
});
