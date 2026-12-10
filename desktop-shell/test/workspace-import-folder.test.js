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

test('选取没有 task.json 的普通文件夹只提示不是任务：不新建工作区任务、不建镜像', {
  timeout: 240000,
}, async (t) => {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-import-new-'));
  t.after(() => fs.rmSync(base, { recursive: true, force: true }));
  const workspaceRoot = path.join(base, 'workspace');
  const configHome = path.join(base, 'config');
  const sourceDir = path.join(base, '普通影像文件夹');

  createReflectanceFixture(path.join(sourceDir, 'root-scene.tif'));
  createReflectanceFixture(path.join(sourceDir, 'input', 'input-scene.tif'));
  createReflectanceFixture(path.join(sourceDir, 'results', 'result-scene.tif'));
  fs.mkdirSync(path.join(sourceDir, 'reports'), { recursive: true });
  fs.writeFileSync(path.join(sourceDir, 'reports', '说明.txt'), '源文件夹里的真实说明，不应被改写。\n', 'utf8');
  fs.mkdirSync(path.join(sourceDir, 'docs'), { recursive: true });
  fs.writeFileSync(path.join(sourceDir, 'docs', 'notes.md'), '普通文件保持不动。\n', 'utf8');
  const beforeSource = snapshotTree(sourceDir);

  const run = await runWorkspace([
    { type: 'workspace' },
    { type: 'taskImportFolder', path: sourceDir },
    { type: 'taskList' },
  ], { workspaceRoot, configHome });
  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);

  const initial = run.payload.steps[0].snapshot;
  assert.equal(initial.currentTaskId, '');

  const rejected = run.payload.steps[1];
  assert.equal(rejected.response.ok, false, '普通文件夹不应再被导入为任务');
  assert.match(rejected.response.message || '', /不是任务|task\.json/);
  assert.equal(rejected.snapshot.currentTaskId, '', '失败后不应出现新当前任务');
  assert.equal(rejected.snapshot.rightPaneMode, 'folder', '失败后仍停在文件夹页');

  const workspaceListing = run.payload.steps[2].listing;
  assert.equal(workspaceListing.ok, true);
  assert.deepEqual(workspaceListing.tasks, [], '不得在应用工作区新建导入任务或镜像');

  // 源文件夹完整树与文件内容都没有变化，也没有多出 task.json 或新子目录。
  const afterSource = snapshotTree(sourceDir);
  assert.deepEqual(afterSource, beforeSource, '打开失败不得写入或改写源文件夹');
  assert.equal(fs.existsSync(path.join(sourceDir, 'task.json')), false, '不能往源文件夹写 task.json');
});

test('工作区外 write_in_place 的原位任务刷新：补登记根影像并清掉失效登记', {
  timeout: 240000,
}, async (t) => {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-in-place-refresh-'));
  t.after(() => fs.rmSync(base, { recursive: true, force: true }));
  const workspaceRoot = path.join(base, 'workspace');
  const configHome = path.join(base, 'config');
  const externalRoot = path.join(base, '用户原位任务');
  const taskId = 'task-in-place';
  for (const directory of ['input', 'results', 'reports', 'conversations']) {
    fs.mkdirSync(path.join(externalRoot, directory), { recursive: true });
  }
  const metadata = {
    task_id: taskId,
    name: '用户原位任务',
    root: externalRoot,
    created_at: new Date().toISOString(),
    write_in_place: true,
  };
  fs.writeFileSync(
    path.join(externalRoot, 'task.json'),
    `${JSON.stringify(metadata, null, 2)}\n`,
    'utf8',
  );
  const rootScene = createReflectanceFixture(path.join(externalRoot, '用户拷入.tif'));
  const inputScene = createReflectanceFixture(path.join(externalRoot, 'input', '原有.tif'));
  const missing = path.join(externalRoot, 'input', '已删除.tif');
  fs.writeFileSync(
    path.join(externalRoot, 'layers.json'),
    `${JSON.stringify({
      layers: [{
        layer_id: 'stale',
        path: missing,
        display_name: '已删除.tif',
        role: 'input',
        added_at: new Date().toISOString(),
      }],
    }, null, 2)}\n`,
    'utf8',
  );

  const run = await runWorkspace([
    { type: 'taskOpen', taskRoot: externalRoot },
    { type: 'folderList' },
  ], { workspaceRoot, configHome });
  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);

  const opened = run.payload.steps[0];
  assert.equal(opened.response.ok, true, JSON.stringify(opened.response));
  assert.equal(opened.response.in_place, true, '应原地打开 write_in_place 任务');
  assert.equal(path.resolve(opened.response.task.root), path.resolve(externalRoot));

  const listed = run.payload.steps[1].snapshot;
  assert.deepEqual(listed.folderListing.input.sort(), [rootScene, inputScene].sort(),
    '原位任务刷新应列出根这一层和 input/ 的影像');

  const layers = JSON.parse(fs.readFileSync(path.join(externalRoot, 'layers.json'), 'utf8')).layers;
  const layerPaths = layers.map((layer) => path.resolve(layer.path));
  assert.ok(layerPaths.includes(path.resolve(rootScene)), '根这一层的新影像应补登记');
  assert.ok(layerPaths.includes(path.resolve(inputScene)));
  assert.equal(layerPaths.includes(path.resolve(missing)), false, '失效登记应被清掉');
  assert.equal(fs.existsSync(rootScene), true, '只改登记，不删除影像');

  // 工作区外原位任务不建镜像。
  const workspaceEntries = fs.existsSync(workspaceRoot)
    ? fs.readdirSync(workspaceRoot)
    : [];
  assert.deepEqual(workspaceEntries, [], 'write_in_place 任务不应另建工作区镜像');
});

test('选取已有 task.json 的文件夹按打开处理：不重复导入、在工作区建镜像且不改写元数据', {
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
  const mirrorRoot = opened.response.task.root;
  assert.notEqual(mirrorRoot, existingRoot, '返回的可写任务根应是工作区镜像');
  assert.equal(path.dirname(mirrorRoot), workspaceRoot, '镜像必须建在应用工作区');
  assert.notEqual(opened.response.task.task_id, taskId, '镜像应使用新的工作区 task_id');
  assert.equal(opened.response.external, true);
  assert.equal(opened.response.task.external_source_root, existingRoot);
  assert.equal(opened.snapshot.currentTaskId, opened.response.task.task_id);
  assert.equal(opened.snapshot.currentTaskRoot, mirrorRoot);

  const listed = run.payload.steps[1].snapshot;
  assert.deepEqual(listed.folderListing.input, [scene], '打开已有任务后仍应列出任务内影像');

  // 源任务只读：task.json、layers.json 与整棵源树都必须原样保持不变。
  assert.equal(fs.readFileSync(metadataPath, 'utf8'), beforeMetadata, '不得改写已有 task.json');
  const afterMetadata = JSON.parse(beforeMetadata);
  assert.deepEqual(afterMetadata, metadata);
  assert.deepEqual(snapshotTree(existingRoot), beforeSource, '打开外部已有任务不得改写源目录');

  // 工作区只应有一个镜像任务，不能把源目录也当成第二个可写任务。
  const workspaceEntries = fs.existsSync(workspaceRoot)
    ? fs.readdirSync(workspaceRoot, { withFileTypes: true })
      .filter((entry) => entry.isDirectory())
      .map((entry) => entry.name)
    : [];
  assert.deepEqual(workspaceEntries, [path.basename(mirrorRoot)], '应在工作区建一个镜像任务');
  const mirrorMetadata = JSON.parse(fs.readFileSync(path.join(mirrorRoot, 'task.json'), 'utf8'));
  assert.equal(mirrorMetadata.external_source_root, existingRoot);
});

test('导入工作区外仅有 task.json 的文件夹：建工作区镜像，源目录不补目录也不写清单', {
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
  assert.equal(opened.response.external, true, '仍应标记来源在工作区外');
  const mirrorRoot = opened.response.task.root;
  assert.equal(path.dirname(mirrorRoot), workspaceRoot, '应返回工作区镜像作为可写任务根');
  assert.notEqual(opened.response.task.task_id, taskId, '镜像不沿用源 task_id');
  assert.equal(opened.response.task.external_source_root, externalRoot);
  assert.equal(opened.snapshot.currentTaskId, opened.response.task.task_id);
  assert.equal(opened.snapshot.currentTaskRoot, mirrorRoot);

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
  // 工作区里只有一个镜像任务，源外路径不会变成第二个可写任务。
  const workspaceEntries = fs.readdirSync(workspaceRoot, { withFileTypes: true })
    .filter((entry) => entry.isDirectory())
    .map((entry) => entry.name);
  assert.deepEqual(workspaceEntries, [path.basename(mirrorRoot)]);
});

test('打开工作区外已有 layers.json 的任务：复制进镜像起点，源 layers.json 哈希不变', {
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
  const mirrorRoot = opened.response.task.root;
  assert.equal(path.dirname(mirrorRoot), workspaceRoot, '打开外部任务应返回工作区镜像');
  assert.notEqual(opened.response.task.task_id, taskId);
  assert.equal(opened.response.task.external_source_root, externalRoot);
  assert.equal(opened.snapshot.currentTaskId, opened.response.task.task_id);
  assert.equal(opened.snapshot.currentTaskRoot, mirrorRoot);

  const afterLayersHash = crypto.createHash('sha256')
    .update(fs.readFileSync(layersPath))
    .digest('hex');
  assert.equal(afterLayersHash, beforeLayersHash, '已有 layers.json 不得被改写');
  // 镜像里的 layers.json 是源文件的副本，作为后续可写起点。
  assert.equal(
    crypto.createHash('sha256')
      .update(fs.readFileSync(path.join(mirrorRoot, 'layers.json')))
      .digest('hex'),
    beforeLayersHash,
    '源 layers.json 应复制到镜像',
  );
  assert.deepEqual(snapshotTree(externalRoot), beforeSource, '打开外部任务不得改动源目录');
  for (const directory of ['input', 'results', 'reports', 'conversations']) {
    assert.equal(fs.existsSync(path.join(externalRoot, directory)), false,
      `不得补建 ${directory}/`);
  }
});

test('外部任务打开后登记影像与新建对话只写镜像；二次打开复用同一镜像', {
  timeout: 240000,
}, async (t) => {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-external-write-'));
  t.after(() => fs.rmSync(base, { recursive: true, force: true }));
  const workspaceRoot = path.join(base, 'workspace');
  const configHome = path.join(base, 'config');
  const externalRoot = path.join(base, '外部只读任务');
  const taskId = 'task-external-readonly';
  seedTaskJsonOnly(externalRoot, '外部只读任务', taskId);
  const outsideScene = createReflectanceFixture(path.join(base, '外部影像', 'outside.tif'));
  const beforeSource = snapshotTree(externalRoot);

  const run = await runWorkspace([
    { type: 'taskOpen', taskRoot: externalRoot },
    { type: 'open', path: outsideScene },
    { type: 'conversationCreate', title: '镜像对话' },
    // 草稿不落盘；写第一句话才生成镜像 conversations/。
    { type: 'appendMessage', role: 'assistant', content: '镜像对话第一句' },
    { type: 'actionFinish' },
    { type: 'taskOpen', taskRoot: externalRoot },
  ], { workspaceRoot, configHome });
  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);

  const opened = run.payload.steps[0];
  assert.equal(opened.response.ok, true, JSON.stringify(opened.response));
  const mirrorRoot = opened.response.task.root;
  const mirrorId = opened.response.task.task_id;
  assert.equal(path.dirname(mirrorRoot), workspaceRoot);

  const afterOpenScene = run.payload.steps[1].snapshot;
  assert.equal(afterOpenScene.currentTaskRoot, mirrorRoot, '打开影像后仍停留在镜像任务');
  const mirrorLayers = JSON.parse(fs.readFileSync(path.join(mirrorRoot, 'layers.json'), 'utf8'));
  assert.ok(
    mirrorLayers.layers.some((layer) => layer.path === outsideScene),
    '外部影像应登记到镜像 layers.json',
  );

  const afterChat = run.payload.steps[4].snapshot;
  assert.equal(afterChat.currentTaskRoot, mirrorRoot);
  assert.equal(fs.existsSync(path.join(mirrorRoot, 'conversations', 'index.json')), true,
    '首句话后对话应写入镜像 conversations/');

  // 源目录全程无写入：没有 layers.json、conversations/ 或新增子目录。
  assert.equal(fs.existsSync(path.join(externalRoot, 'layers.json')), false,
    '登记外部影像不得在源目录建 layers.json');
  assert.equal(fs.existsSync(path.join(externalRoot, 'conversations')), false,
    '新建对话不得在源目录建 conversations/');
  assert.deepEqual(snapshotTree(externalRoot), beforeSource, '源目录必须保持只读');

  const reopened = run.payload.steps[5];
  assert.equal(reopened.response.ok, true, JSON.stringify(reopened.response));
  assert.equal(reopened.response.task.task_id, mirrorId, '同一源路径二次打开必须复用镜像');
  assert.equal(reopened.response.task.root, mirrorRoot);
});
