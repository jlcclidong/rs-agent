'use strict';

/**
 * 新建任务直接在用户选中的文件夹落盘。
 *
 * 覆盖：文件夹根就是任务根、已有影像只登记不复制、对话/结果目录就在该
 * 文件夹、文件夹已有 task.json 时直接打开；不往应用工作区另建镜像。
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

async function runWorkspace(steps, { workspaceRoot, configHome }) {
  const work = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-new-task-folder-'));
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
  const output = sink.text();
  fs.rmSync(work, { recursive: true, force: true });
  return { code, output, payload: parseWorkspaceResult(output) };
}

function hashFile(filePath) {
  return crypto.createHash('sha256').update(fs.readFileSync(filePath)).digest('hex');
}

test('新建任务以用户选中文件夹为任务根，登记已有影像且不复制原件', {
  timeout: 240000,
}, async (t) => {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-new-task-case-'));
  t.after(() => fs.rmSync(base, { recursive: true, force: true }));
  const workspaceRoot = path.join(base, 'workspace');
  const configHome = path.join(base, 'config');
  const taskFolder = path.join(base, '我的遥感任务');

  const rootScene = createReflectanceFixture(path.join(taskFolder, 'root-scene.tif'));
  const inputScene = createReflectanceFixture(path.join(taskFolder, 'input', 'input-scene.tif'));
  const resultScene = createReflectanceFixture(path.join(taskFolder, 'results', 'result-scene.tif'));
  const beforeHashes = new Map(
    [rootScene, inputScene, resultScene].map((file) => [file, hashFile(file)]),
  );

  const run = await runWorkspace([
    { type: 'taskCreateInFolder', path: taskFolder },
    { type: 'folderList' },
    { type: 'conversationCreate', title: '任务内对话' },
    { type: 'appendMessage', role: 'assistant', content: '这句话落在自选文件夹。' },
    { type: 'actionFinish' },
    { type: 'taskCreateInFolder', path: taskFolder },
    { type: 'workspace' },
  ], { workspaceRoot, configHome });
  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);

  const created = run.payload.steps[0];
  assert.equal(created.response.ok, true, JSON.stringify(created.response));
  assert.equal(created.response.created, true);
  assert.equal(created.response.opened, false);
  assert.equal(created.response.task.root, taskFolder, '任务根必须是用户选中的文件夹');
  assert.equal(path.dirname(created.response.task.root), base, '不能放回应用工作区');
  assert.equal(created.snapshot.currentTaskRoot, taskFolder);

  for (const directory of ['input', 'results', 'reports', 'conversations']) {
    assert.ok(fs.statSync(path.join(taskFolder, directory)).isDirectory(), `缺少 ${directory}/`);
  }
  assert.ok(fs.existsSync(path.join(taskFolder, 'task.json')));

  const listed = run.payload.steps[1].snapshot;
  assert.deepEqual(
    listed.folderListing.input.sort(),
    [rootScene, inputScene].sort(),
    '文件夹根与 input/ 的已有影像都应登记',
  );
  assert.deepEqual(listed.folderListing.results, [resultScene]);

  const layers = JSON.parse(fs.readFileSync(path.join(taskFolder, 'layers.json'), 'utf8')).layers;
  assert.deepEqual(
    new Set(layers.map((layer) => layer.path)),
    new Set([rootScene, inputScene, resultScene]),
    'layers.json 只登记原文件绝对路径',
  );
  for (const [file, before] of beforeHashes) {
    assert.equal(hashFile(file), before, `原件不得复制或改写：${file}`);
    assert.equal(fs.existsSync(file), true);
  }
  // 根目录的影像没有被搬进 input/；input/ 里只有用户原本就有的那一景。
  assert.deepEqual(fs.readdirSync(path.join(taskFolder, 'input')), ['input-scene.tif']);

  const conversation = run.payload.steps[4].snapshot;
  assert.ok(conversation.currentConversationId);
  const conversationFiles = fs.readdirSync(path.join(taskFolder, 'conversations'));
  assert.ok(
    conversationFiles.some((name) => name.endsWith('.json') && name !== 'index.json'),
    '对话必须写进用户选中文件夹',
  );

  const reopened = run.payload.steps[5];
  assert.equal(reopened.response.ok, true, JSON.stringify(reopened.response));
  assert.equal(reopened.response.opened, true, '已有 task.json 应直接打开');
  assert.equal(reopened.response.created, false, '不能重复初始化');
  assert.equal(reopened.response.task.root, taskFolder);
  assert.equal(reopened.response.task.task_id, created.response.task.task_id);

  // 应用工作区里不应出现这个任务的镜像或副本。
  const workspaceEntries = fs.existsSync(workspaceRoot)
    ? fs.readdirSync(workspaceRoot)
    : [];
  assert.deepEqual(workspaceEntries, [], '不能在工作区另建镜像');
});

test('任务行删除：用户自选文件夹只取消登记，工作区自建任务连目录删除', {
  timeout: 240000,
}, async (t) => {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-task-delete-ui-'));
  t.after(() => fs.rmSync(base, { recursive: true, force: true }));
  const workspaceRoot = path.join(base, 'workspace');
  const configHome = path.join(base, 'config');
  const userFolder = path.join(base, '用户任务');
  const userImage = path.join(userFolder, '原始影像.tif');
  fs.mkdirSync(userFolder, { recursive: true });
  fs.writeFileSync(userImage, 'original\n', 'utf8');

  const run = await runWorkspace([
    { type: 'taskCreate', name: '工作区任务' },
    { type: 'taskDelete', taskId: '', options: { confirm: true } },
  ], { workspaceRoot, configHome });
  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);

  const created = run.payload.steps[0];
  assert.equal(created.response?.ok, true, JSON.stringify(created.response));
  const workspaceTaskRoot = created.response.task.root;
  assert.equal(path.dirname(workspaceTaskRoot), workspaceRoot, '自建任务应在工作区内');
  assert.equal(created.snapshot.taskDeleteIds.includes(created.response.task.task_id), true);

  const deletedWorkspace = run.payload.steps[1];
  assert.equal(deletedWorkspace.response?.ok, true, JSON.stringify(deletedWorkspace.response));
  assert.equal(deletedWorkspace.response.mode, 'delete');
  assert.equal(fs.existsSync(workspaceTaskRoot), false, '工作区任务目录应被删除');
  assert.equal(deletedWorkspace.snapshot.taskRowCount, 0);

  const inPlaceRun = await runWorkspace([
    { type: 'taskCreateInFolder', path: userFolder },
    { type: 'taskDelete', taskId: '', options: { confirm: true } },
  ], { workspaceRoot, configHome });
  assert.equal(inPlaceRun.code, 0, `隐藏窗流程失败：\n${inPlaceRun.output}`);
  const inPlace = inPlaceRun.payload.steps[0];
  assert.equal(inPlace.response?.ok, true, JSON.stringify(inPlace.response));
  const inPlaceDeleted = inPlaceRun.payload.steps[1];
  assert.equal(inPlaceDeleted.response?.ok, true, JSON.stringify(inPlaceDeleted.response));
  assert.equal(inPlaceDeleted.response.mode, 'unregister');
  assert.equal(fs.existsSync(userFolder), true, '用户文件夹不能被删除');
  assert.equal(fs.readFileSync(userImage, 'utf8'), 'original\n', '用户原始影像不能被删除');
  assert.equal(fs.existsSync(path.join(userFolder, 'task.json')), false);
  assert.equal(fs.existsSync(path.join(userFolder, 'layers.json')), false);
  assert.equal(inPlaceDeleted.snapshot.currentTaskRoot, '');
});
