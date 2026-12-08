'use strict';

/**
 * 切片：选取任意文件夹导入为任务。
 *
 * 每个进程都用临时 RS_AGENT_WORKSPACE_ROOT 与隔离的 XDG_CONFIG_HOME，窗口
 * show:false，不发键鼠。夹具全部现场生成，不读取或改写用户真实任务目录。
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
  const work = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-import-folder-'));
  const spec = path.join(work, 'probe.json');
  fs.writeFileSync(spec, JSON.stringify({ steps }), 'utf8');
  const sink = captureSink();
  const env = {
    ...process.env,
    RS_AGENT_WORKSPACE_ROOT: workspaceRoot,
    XDG_CONFIG_HOME: configHome,
  };
  const code = await launch({
    appPath: ROOT,
    userArgs: [`--workspace-probe=${spec}`],
    env,
    stdout: sink,
    stderr: sink,
    forwardSignals: false,
    logger: { info() {}, warn() {}, error() {} },
  });
  const output = sink.text();
  fs.rmSync(work, { recursive: true, force: true });
  return { code, output, payload: parseWorkspaceResult(output) };
}

/**
 * 记录源文件夹的完整树与文件哈希，用来断言导入过程没有写入或改写源目录。
 */
function snapshotTree(root) {
  const entries = [];
  const walk = (directory, relative) => {
    for (const entry of fs.readdirSync(directory, { withFileTypes: true })
      .sort((left, right) => left.name.localeCompare(right.name))) {
      const absolute = path.join(directory, entry.name);
      const rel = relative ? path.join(relative, entry.name) : entry.name;
      if (entry.isDirectory()) {
        entries.push({ path: rel, type: 'dir' });
        walk(absolute, rel);
      } else if (entry.isFile()) {
        entries.push({
          path: rel,
          type: 'file',
          hash: crypto.createHash('sha256').update(fs.readFileSync(absolute)).digest('hex'),
        });
      } else {
        entries.push({ path: rel, type: 'other' });
      }
    }
  };
  walk(root, '');
  return entries;
}

function seedTaskJsonOnly(taskRoot, name, taskId) {
  fs.mkdirSync(taskRoot, { recursive: true });
  const metadata = {
    task_id: taskId,
    name,
    root: taskRoot,
    created_at: new Date().toISOString(),
  };
  fs.writeFileSync(path.join(taskRoot, 'task.json'), `${JSON.stringify(metadata, null, 2)}\n`, 'utf8');
  return metadata;
}

function seedExistingTask(taskRoot, name, taskId) {
  for (const directory of ['input', 'results', 'reports', 'conversations']) {
    fs.mkdirSync(path.join(taskRoot, directory), { recursive: true });
  }
  const metadata = {
    task_id: taskId,
    name,
    root: taskRoot,
    created_at: new Date().toISOString(),
  };
  fs.writeFileSync(path.join(taskRoot, 'task.json'), `${JSON.stringify(metadata, null, 2)}\n`, 'utf8');
  fs.writeFileSync(path.join(taskRoot, 'layers.json'), '{"layers":[]}\n', 'utf8');
  return metadata;
}

test('选取没有 task.json 的普通文件夹导入为任务：只登记源路径，不写源目录也不复制原件', {
  timeout: 240000,
}, async (t) => {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-import-new-'));
  t.after(() => fs.rmSync(base, { recursive: true, force: true }));
  const workspaceRoot = path.join(base, 'workspace');
  const configHome = path.join(base, 'config');
  const sourceDir = path.join(base, '普通影像文件夹');

  const rootScene = createReflectanceFixture(path.join(sourceDir, 'root-scene.tif'));
  const inputScene = createReflectanceFixture(path.join(sourceDir, 'input', 'input-scene.tif'));
  const resultScene = createReflectanceFixture(path.join(sourceDir, 'results', 'result-scene.tif'));
  fs.mkdirSync(path.join(sourceDir, 'reports'), { recursive: true });
  fs.writeFileSync(path.join(sourceDir, 'reports', '说明.txt'), '源文件夹里的真实说明，导入不应改写。\n', 'utf8');
  fs.mkdirSync(path.join(sourceDir, 'docs'), { recursive: true });
  fs.writeFileSync(path.join(sourceDir, 'docs', 'notes.md'), '普通文件保持不动。\n', 'utf8');
  const beforeSource = snapshotTree(sourceDir);

  const run = await runWorkspace([
    { type: 'workspace' },
    { type: 'taskImportFolder', path: sourceDir },
    { type: 'folderList' },
    { type: 'taskList' },
  ], { workspaceRoot, configHome });
  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);

  const initial = run.payload.steps[0].snapshot;
  assert.equal(initial.currentTaskId, '');

  const imported = run.payload.steps[1];
  assert.equal(imported.response.ok, true, `缺少 task.json 不应判失败：${JSON.stringify(imported.response)}`);
  assert.equal(imported.response.imported, true, '普通文件夹应走导入，而不是失败或复用旧任务');
  assert.equal(imported.response.opened, false);
  const task = imported.response.task;
  assert.equal(task.name, '普通影像文件夹', '新任务名应来自所选文件夹');
  assert.equal(path.dirname(task.root), workspaceRoot, '新任务必须建在应用工作区');
  assert.equal(path.relative(sourceDir, task.root).startsWith('..'), true, '任务目录不能放进源文件夹');

  const afterImport = imported.snapshot;
  assert.equal(afterImport.currentTaskId, task.task_id, '导入后应设为当前任务');
  assert.equal(afterImport.currentTaskName, '普通影像文件夹');
  assert.equal(afterImport.rightPaneMode, 'folder', '导入后应停在文件夹页');

  const listed = run.payload.steps[2].snapshot;
  assert.equal(listed.folderEmptyVisible, false, '导入后文件夹页应能看到已登记影像');
  assert.equal(listed.folderItemCount, 3);
  assert.deepEqual(
    listed.folderListing.input.sort(),
    [rootScene, inputScene].sort(),
    '根一层与 input/ 的栅格都应出现在输入组',
  );
  assert.deepEqual(listed.folderListing.results, [resultScene]);
  assert.deepEqual(listed.folderListing.reports, []);

  const workspaceListing = run.payload.steps[3].listing;
  assert.equal(workspaceListing.ok, true);
  assert.deepEqual(workspaceListing.tasks.map((item) => item.name), ['普通影像文件夹']);

  // 4. 原件没有被复制进任务 input；layers.json 只保存源绝对路径。
  assert.deepEqual(fs.readdirSync(path.join(task.root, 'input')), [], '任务 input/ 不应复制任何原件');
  const layerPaths = JSON.parse(fs.readFileSync(path.join(task.root, 'layers.json'), 'utf8'))
    .layers.map((layer) => layer.path);
  assert.deepEqual(new Set(layerPaths), new Set([rootScene, inputScene, resultScene]));
  for (const layerPath of layerPaths) {
    assert.equal(layerPath.startsWith(sourceDir), true, '登记的必须是源文件夹里的绝对路径');
    assert.equal(fs.existsSync(layerPath), true);
  }

  // 3. 源文件夹完整树与文件内容都没有变化，也没有多出 task.json 或新子目录。
  const afterSource = snapshotTree(sourceDir);
  assert.deepEqual(afterSource, beforeSource, '导入不得写入或改写源文件夹');
  assert.equal(fs.existsSync(path.join(sourceDir, 'task.json')), false, '不能往源文件夹写 task.json');
});

test('选取已有 task.json 的文件夹按打开处理：不重复导入、不改写元数据', {
  timeout: 240000,
}, async (t) => {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-import-existing-'));
  t.after(() => fs.rmSync(base, { recursive: true, force: true }));
  const workspaceRoot = path.join(base, 'workspace');
  const configHome = path.join(base, 'config');
  const existingRoot = path.join(base, '已有任务');
  const taskId = 'task-existing-import';
  const metadata = seedExistingTask(existingRoot, '已有任务', taskId);
  const metadataPath = path.join(existingRoot, 'task.json');
  const beforeMetadata = fs.readFileSync(metadataPath, 'utf8');
  const scene = createReflectanceFixture(path.join(existingRoot, 'input', '已有影像.tif'));
  const beforeSource = snapshotTree(existingRoot);

  const run = await runWorkspace([
    { type: 'taskImportFolder', path: existingRoot },
    { type: 'folderList' },
  ], { workspaceRoot, configHome });
  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);

  const opened = run.payload.steps[0];
  assert.equal(opened.response.ok, true, JSON.stringify(opened.response));
  assert.equal(opened.response.imported, false, '已有 task.json 不应重复导入');
  assert.equal(opened.response.opened, true);
  assert.equal(opened.response.task.task_id, taskId);
  assert.equal(opened.response.task.root, existingRoot);
  assert.equal(opened.snapshot.currentTaskId, taskId);

  const listed = run.payload.steps[1].snapshot;
  assert.deepEqual(listed.folderListing.input, [scene], '打开已有任务后仍应列出任务内影像');

  // 工作区外任务只读：task.json 与 layers.json 内容都必须原样保持不变。
  assert.equal(fs.readFileSync(metadataPath, 'utf8'), beforeMetadata, '不得改写已有 task.json');
  const afterMetadata = JSON.parse(beforeMetadata);
  assert.deepEqual(afterMetadata, metadata);

  // 工作区不能多出一个重复任务。
  const workspaceEntries = fs.existsSync(workspaceRoot)
    ? fs.readdirSync(workspaceRoot, { withFileTypes: true })
      .filter((entry) => entry.isDirectory())
      .map((entry) => entry.name)
    : [];
  assert.deepEqual(workspaceEntries, [], '已有任务应直接打开，不能在工作区重复建任务');
  assert.deepEqual(snapshotTree(existingRoot), beforeSource, '打开外部已有任务不得改写源目录');
});

test('导入工作区外仅有 task.json 的文件夹：不补建四个子目录，也不新写 layers.json', {
  timeout: 240000,
}, async (t) => {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-import-external-minimal-'));
  t.after(() => fs.rmSync(base, { recursive: true, force: true }));
  const workspaceRoot = path.join(base, 'workspace');
  const configHome = path.join(base, 'config');
  const externalRoot = path.join(base, '外部任务');
  const taskId = 'task-external-minimal';
  seedTaskJsonOnly(externalRoot, '外部任务', taskId);
  const beforeSource = snapshotTree(externalRoot);

  const run = await runWorkspace([
    { type: 'taskImportFolder', path: externalRoot },
    { type: 'folderList' },
  ], { workspaceRoot, configHome });
  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);

  const opened = run.payload.steps[0];
  assert.equal(opened.response.ok, true, JSON.stringify(opened.response));
  assert.equal(opened.response.imported, false);
  assert.equal(opened.response.opened, true);
  assert.equal(opened.response.external, true, '工作区外任务应标记为只读打开');
  assert.equal(opened.response.task.task_id, taskId);
  assert.equal(opened.snapshot.currentTaskId, taskId);

  const listed = run.payload.steps[1].snapshot;
  assert.deepEqual(listed.folderListing.input, []);
  assert.deepEqual(listed.folderListing.results, []);
  assert.deepEqual(listed.folderListing.reports, []);

  assert.deepEqual(snapshotTree(externalRoot), beforeSource, '导入外部任务不得改动源目录');
  for (const directory of ['input', 'results', 'reports', 'conversations']) {
    assert.equal(fs.existsSync(path.join(externalRoot, directory)), false,
      `不得补建 ${directory}/`);
  }
  assert.equal(fs.existsSync(path.join(externalRoot, 'layers.json')), false,
    '原本没有 layers.json，打开后仍不能新建');
  assert.equal(
    fs.existsSync(workspaceRoot) && fs.readdirSync(workspaceRoot).length > 0,
    false,
    '已有 task.json 的外部任务不能在工作区重复建任务',
  );
});

test('打开工作区外已有 layers.json 的任务：不补建子目录，layers.json 内容哈希不变', {
  timeout: 240000,
}, async (t) => {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-open-external-layers-'));
  t.after(() => fs.rmSync(base, { recursive: true, force: true }));
  const workspaceRoot = path.join(base, 'workspace');
  const configHome = path.join(base, 'config');
  const externalRoot = path.join(base, '外部图层任务');
  const taskId = 'task-external-layers';
  seedTaskJsonOnly(externalRoot, '外部图层任务', taskId);
  const layersPath = path.join(externalRoot, 'layers.json');
  fs.writeFileSync(layersPath, '{"layers":[]}\n', 'utf8');
  const beforeLayersHash = crypto.createHash('sha256')
    .update(fs.readFileSync(layersPath))
    .digest('hex');
  const beforeSource = snapshotTree(externalRoot);

  const run = await runWorkspace([
    { type: 'taskOpen', taskRoot: externalRoot },
    { type: 'folderList' },
  ], { workspaceRoot, configHome });
  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);

  const opened = run.payload.steps[0];
  assert.equal(opened.response.ok, true, JSON.stringify(opened.response));
  assert.equal(opened.response.external, true);
  assert.equal(opened.response.task.task_id, taskId);
  assert.equal(opened.snapshot.currentTaskId, taskId);

  const afterLayersHash = crypto.createHash('sha256')
    .update(fs.readFileSync(layersPath))
    .digest('hex');
  assert.equal(afterLayersHash, beforeLayersHash, '已有 layers.json 不得被改写');
  assert.deepEqual(snapshotTree(externalRoot), beforeSource, '打开外部任务不得改动源目录');
  for (const directory of ['input', 'results', 'reports', 'conversations']) {
    assert.equal(fs.existsSync(path.join(externalRoot, directory)), false,
      `不得补建 ${directory}/`);
  }
});
