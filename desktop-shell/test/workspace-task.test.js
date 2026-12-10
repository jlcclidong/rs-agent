'use strict';

/**
 * 工作区 / 任务 / 对话 sidecar 接口的纯 Node 端到端测试。
 *
 * 每个用例都用临时 RS_AGENT_WORKSPACE_ROOT 或 XDG_DATA_HOME，不写用户真实
 * `~/.local/share/rs-agent/rs-agent/workspace`，也不把仓库当任务数据。
 */

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const readline = require('node:readline');
const { spawn } = require('node:child_process');
const { postJson } = require('../src/sidecar-client');
const { defaultWorkspaceRoot } = require('../src/workspace');
const { pythonPath } = require('./fixture-raster');

const ROOT = path.resolve(__dirname, '..');
const SIDECAR = path.join(ROOT, 'sidecar', 'server.py');

function waitForListening(proc, timeoutMs = 8000) {
  return new Promise((resolve, reject) => {
    let settled = false;
    const timer = setTimeout(() => {
      if (!settled) {
        settled = true;
        reject(new Error('sidecar 启动超时'));
      }
    }, timeoutMs);
    const lines = readline.createInterface({ input: proc.stdout });
    lines.on('line', (line) => {
      if (settled) {
        return;
      }
      try {
        const message = JSON.parse(line);
        if (message.event === 'listening' && Number.isInteger(message.port)) {
          settled = true;
          clearTimeout(timer);
          resolve(message.port);
        }
      } catch {
        // 忽略非握手日志。
      }
    });
    proc.once('error', (err) => {
      if (!settled) {
        settled = true;
        clearTimeout(timer);
        reject(err);
      }
    });
    proc.once('exit', (code) => {
      if (!settled) {
        settled = true;
        clearTimeout(timer);
        reject(new Error(`sidecar 提前退出：${code}`));
      }
    });
  });
}

async function startSidecar(t, envPatch) {
  const env = { ...process.env, ...envPatch };
  for (const [key, value] of Object.entries(envPatch || {})) {
    if (value === null) {
      delete env[key];
    }
  }
  const proc = spawn(pythonPath(), [SIDECAR, '--host', '127.0.0.1', '--port', '0'], {
    stdio: ['ignore', 'pipe', 'pipe'],
    env,
  });
  t.after(() => {
    if (!proc.killed) {
      proc.kill('SIGTERM');
    }
  });
  return waitForListening(proc);
}

function tempDir(prefix) {
  return fs.mkdtempSync(path.join(os.tmpdir(), prefix));
}

test('主进程默认工作区根是 XDG data 路径，不是 Electron userData 或仓库路径', () => {
  const home = '/home/example';
  assert.equal(
    defaultWorkspaceRoot({}, home),
    path.join(home, '.local', 'share', 'rs-agent', 'rs-agent', 'workspace'),
  );
  assert.equal(
    defaultWorkspaceRoot({ XDG_DATA_HOME: '/tmp/xdg-data' }, home),
    path.join('/tmp/xdg-data', 'rs-agent', 'rs-agent', 'workspace'),
  );
  assert.equal(
    defaultWorkspaceRoot({ RS_AGENT_WORKSPACE_ROOT: '/tmp/task-root' }, home),
    '/tmp/task-root',
  );

  const resolved = defaultWorkspaceRoot({}, home);
  assert.notEqual(resolved, path.join(home, '.config', 'rs-agent-desktop-shell'));
  assert.notEqual(resolved, ROOT);
  assert.equal(resolved.startsWith(path.join(home, '.local', 'share')), true);
});

test('默认工作区根对齐 Qt 的 XDG data 路径，并可用 RS_AGENT_WORKSPACE_ROOT 覆盖', async (t) => {
  const xdg = tempDir('rs-agent-a2-xdg-');
  t.after(() => fs.rmSync(xdg, { recursive: true, force: true }));
  const defaultEnv = {
    XDG_DATA_HOME: xdg,
    RS_AGENT_WORKSPACE_ROOT: null,
  };
  const defaultPort = await startSidecar(t, defaultEnv);
  const listed = await postJson(defaultPort, '/workspace/list', {});
  assert.equal(listed.statusCode, 200);
  const expected = path.join(xdg, 'rs-agent', 'rs-agent', 'workspace');
  assert.equal(listed.body.workspace_root, expected);
  assert.notEqual(listed.body.workspace_root, path.join(xdg, 'rs-agent-desktop-shell'));
  assert.equal(listed.body.workspace_root.includes(`${path.sep}.config${path.sep}`), false);

  const override = tempDir('rs-agent-a2-override-');
  t.after(() => fs.rmSync(override, { recursive: true, force: true }));
  const overridePort = await startSidecar(t, {
    XDG_DATA_HOME: xdg,
    RS_AGENT_WORKSPACE_ROOT: override,
  });
  const overridden = await postJson(overridePort, '/workspace/list', {});
  assert.equal(overridden.body.workspace_root, path.resolve(override));
});

test('新建任务按 tasks.py 落盘，对话 CRUD 与并发写锁都经 sidecar', async (t) => {
  const workspace = tempDir('rs-agent-a2-workspace-');
  t.after(() => fs.rmSync(workspace, { recursive: true, force: true }));
  const port = await startSidecar(t, { RS_AGENT_WORKSPACE_ROOT: workspace });

  const first = await postJson(port, '/task/create', { name: '任务甲' });
  assert.equal(first.statusCode, 200);
  assert.equal(first.body.ok, true);
  const task = first.body.task;
  assert.equal(first.body.workspace_root, workspace);
  assert.equal(task.name, '任务甲');
  assert.equal(path.dirname(task.root), workspace);
  for (const directory of ['input', 'results', 'reports', 'conversations']) {
    assert.ok(fs.statSync(path.join(task.root, directory)).isDirectory(), `缺少 ${directory}/`);
  }
  const metadata = JSON.parse(fs.readFileSync(path.join(task.root, 'task.json'), 'utf8'));
  assert.equal(metadata.task_id, task.task_id);
  assert.equal(metadata.name, '任务甲');
  assert.deepEqual(
    JSON.parse(fs.readFileSync(path.join(task.root, 'layers.json'), 'utf8')),
    { layers: [] },
  );

  const second = await postJson(port, '/task/create', { name: '任务乙' });
  assert.equal(second.statusCode, 200);

  const listed = await postJson(port, '/workspace/list', { workspace_root: workspace });
  assert.equal(listed.statusCode, 200);
  assert.equal(listed.body.workspace_root, workspace);
  assert.deepEqual(new Set(listed.body.tasks.map((item) => item.name)), new Set(['任务甲', '任务乙']));
  assert.deepEqual(listed.body.warnings, []);

  const opened = await postJson(port, '/workspace/open', { task_dir: task.root });
  assert.equal(opened.statusCode, 200);
  assert.equal(opened.body.ok, true);
  assert.equal(opened.body.task.task_id, task.task_id);
  assert.deepEqual(opened.body.conversations, []);
  assert.deepEqual(opened.body.layers, []);
  assert.deepEqual(opened.body.warnings, []);

  const created = await postJson(port, '/conversation/create', {
    task_root: task.root,
    title: '第一段对话',
  });
  assert.equal(created.statusCode, 200);
  const conversation = created.body.conversation;
  assert.equal(conversation.title, '第一段对话');
  assert.deepEqual(conversation.messages, []);
  assert.ok(fs.existsSync(path.join(task.root, 'conversations', `${conversation.conversation_id}.json`)));
  assert.ok(fs.existsSync(path.join(task.root, 'conversations', 'index.json')));

  // 并发创建多段对话：sidecar 的全局任务写锁必须保住 index.json，不丢记录。
  const parallel = await Promise.all(
    [2, 3, 4, 5].map((number) => postJson(port, '/conversation/create', {
      task_root: task.root,
      title: `并发对话 ${number}`,
    })),
  );
  assert.equal(parallel.length, 4);
  for (const response of parallel) {
    assert.equal(response.statusCode, 200, JSON.stringify(response.body));
  }

  const conversations = await postJson(port, '/conversation/list', { task_root: task.root });
  assert.equal(conversations.statusCode, 200);
  assert.equal(conversations.body.conversations.length, 5);
  assert.deepEqual(
    new Set(conversations.body.conversations.map((item) => item.title)),
    new Set(['第一段对话', '并发对话 2', '并发对话 3', '并发对话 4', '并发对话 5']),
  );

  const loaded = await postJson(port, '/conversation/get', {
    task_root: task.root,
    conversation_id: conversation.conversation_id,
  });
  assert.equal(loaded.statusCode, 200);
  assert.equal(loaded.body.conversation.title, '第一段对话');
  assert.deepEqual(loaded.body.conversation.messages, []);

  // 单个坏图层不能让整任务打不开；坏任务目录只记 warning，不拖垮列表。
  fs.writeFileSync(path.join(task.root, 'layers.json'), '{"layers":[{"bad":true}]}\n', 'utf8');
  const tolerant = await postJson(port, '/workspace/open', { task_dir: task.root });
  assert.equal(tolerant.statusCode, 200);
  assert.equal(tolerant.body.ok, true);
  assert.deepEqual(tolerant.body.layers, []);
  assert.ok(tolerant.body.warnings.length >= 1);

  const broken = path.join(workspace, '坏任务');
  fs.mkdirSync(broken, { recursive: true });
  fs.writeFileSync(path.join(broken, 'task.json'), '{not-json}\n', 'utf8');
  const withBroken = await postJson(port, '/workspace/list', { workspace_root: workspace });
  assert.equal(withBroken.statusCode, 200);
  assert.equal(withBroken.body.tasks.length, 2);
  assert.ok(withBroken.body.warnings.some((item) => item.path === broken));
});

test('删除任务：工作区自建目录整目录删，用户自选文件夹只取消登记', async (t) => {
  const base = tempDir('rs-agent-task-delete-');
  t.after(() => fs.rmSync(base, { recursive: true, force: true }));
  const workspace = path.join(base, 'workspace');
  const userFolder = path.join(base, 'user-folder');
  fs.mkdirSync(workspace, { recursive: true });
  fs.mkdirSync(userFolder, { recursive: true });
  const userImage = path.join(userFolder, 'image.tif');
  fs.writeFileSync(userImage, 'user-original\n', 'utf8');
  const port = await startSidecar(t, { RS_AGENT_WORKSPACE_ROOT: workspace });

  const created = await postJson(port, '/task/create', { name: '工作区任务' });
  assert.equal(created.statusCode, 200);
  const taskRoot = created.body.task.root;
  const resultPath = path.join(taskRoot, 'results', 'result.tif');
  fs.writeFileSync(resultPath, 'result\n', 'utf8');

  const deleted = await postJson(port, '/task/delete', { task_root: taskRoot });
  assert.equal(deleted.statusCode, 200, JSON.stringify(deleted.body));
  assert.equal(deleted.body.ok, true);
  assert.equal(deleted.body.mode, 'delete');
  assert.equal(deleted.body.deleted_directory, true);
  assert.equal(fs.existsSync(taskRoot), false, '工作区自建任务目录应被删除');
  const afterDelete = await postJson(port, '/workspace/list', { workspace_root: workspace });
  assert.equal(afterDelete.body.tasks.length, 0);

  const inPlace = await postJson(port, '/task/create-in-folder', { folder: userFolder });
  assert.equal(inPlace.statusCode, 200, JSON.stringify(inPlace.body));
  assert.ok(fs.existsSync(path.join(userFolder, 'task.json')));
  assert.ok(fs.existsSync(path.join(userFolder, 'layers.json')));

  const unregistered = await postJson(port, '/task/delete', { task_root: userFolder });
  assert.equal(unregistered.statusCode, 200, JSON.stringify(unregistered.body));
  assert.equal(unregistered.body.mode, 'unregister');
  assert.equal(unregistered.body.deleted_directory, false);
  assert.equal(fs.existsSync(userFolder), true, '用户文件夹本身不能被删除');
  assert.equal(fs.existsSync(userImage), true, '用户原始影像不能被删除');
  assert.equal(fs.existsSync(path.join(userFolder, 'task.json')), false);
  assert.equal(fs.existsSync(path.join(userFolder, 'layers.json')), false);

  const refused = await postJson(port, '/task/delete', { task_root: workspace });
  assert.equal(refused.statusCode, 400, '工作区根不能被当作任务递归删除');
  assert.equal(fs.existsSync(workspace), true);
});
