'use strict';

/**
 * 隔离工作区的启动恢复与任务切换验收。
 *
 * 每个进程都用同一个临时 RS_AGENT_WORKSPACE_ROOT 与隔离的 XDG_CONFIG_HOME，
 * 通过 --workspace-probe 拉起真实主进程和 sidecar，窗口 show:false，不发键鼠。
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

async function runWorkspace(steps, { workspaceRoot, configHome }) {
  const work = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-a2-restart-'));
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

function taskNames(listing) {
  return (listing?.tasks || []).map((task) => task.name);
}

function findRecentTasksFile(root) {
  const pending = [root];
  while (pending.length) {
    const directory = pending.shift();
    let entries = [];
    try {
      entries = fs.readdirSync(directory, { withFileTypes: true });
    } catch {
      continue;
    }
    for (const entry of entries) {
      const absolute = path.join(directory, entry.name);
      if (entry.isDirectory()) {
        pending.push(absolute);
      } else if (entry.name === 'recent-tasks.json') {
        return absolute;
      }
    }
  }
  return '';
}

test('隔离重启：恢复最近命名任务，已有任务时打开影像不再建「未命名任务」', {
  timeout: 240000,
}, async (t) => {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-a2-restart-case-'));
  t.after(() => fs.rmSync(base, { recursive: true, force: true }));
  const workspaceRoot = path.join(base, 'workspace');
  const configHome = path.join(base, 'config');
  const fixture = createReflectanceFixture(path.join(base, 'scene.tif'));

  const first = await runWorkspace([
    { type: 'taskCreate', name: '长春植被情况' },
    { type: 'conversationCreate', title: '看看植被' },
    { type: 'workspace' },
  ], { workspaceRoot, configHome });
  assert.equal(first.code, 0, `首次启动失败：\n${first.output}`);
  const created = first.payload.steps[0].response.task;
  assert.equal(created.name, '长春植被情况');
  assert.deepEqual(taskNames(first.payload.steps[2].listing), ['长春植被情况']);

  const second = await runWorkspace([
    { type: 'workspace' },
    { type: 'open', path: fixture },
    { type: 'workspace' },
  ], { workspaceRoot, configHome });
  assert.equal(second.code, 0, `二次启动失败：\n${second.output}`);

  const before = second.payload.steps[0];
  assert.equal(before.info.current_task?.name, '长春植被情况', '主进程应恢复当前任务');
  assert.equal(before.info.current_task?.task_id, created.task_id);
  assert.equal(before.snapshot.currentTaskName, '长春植被情况', '渲染侧应高亮同一任务');
  assert.equal(before.snapshot.currentTaskId, created.task_id);
  assert.equal(before.snapshot.taskRowCount, 1);

  const afterOpen = second.payload.steps[1].snapshot;
  assert.equal(afterOpen.openState, 'opened');
  assert.equal(afterOpen.openedRasterPath, fixture);
  assert.equal(afterOpen.currentTaskName, '长春植被情况', '影像应贴到恢复的任务上');
  assert.equal(afterOpen.taskRowCount, 1, '已有任务时打开影像不得再建任务');
  assert.deepEqual(afterOpen.taskNames, ['长春植被情况']);
  assert.doesNotMatch(afterOpen.taskListText, /未命名任务/);

  assert.deepEqual(taskNames(second.payload.steps[2].listing), ['长春植被情况']);
  const directories = fs.readdirSync(workspaceRoot, { withFileTypes: true })
    .filter((entry) => entry.isDirectory())
    .map((entry) => entry.name);
  assert.deepEqual(directories, [path.basename(created.root)]);
  assert.doesNotMatch(directories.join('\n'), /未命名任务/);
});

test('切换任务：清掉渲染画布与主进程 openedRaster，旧 sourcePath 不能再开算', {
  timeout: 240000,
}, async (t) => {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-a2-switch-case-'));
  t.after(() => fs.rmSync(base, { recursive: true, force: true }));
  const workspaceRoot = path.join(base, 'workspace');
  const configHome = path.join(base, 'config');
  const fixture = createReflectanceFixture(path.join(base, 'scene.tif'));

  const first = await runWorkspace([
    { type: 'taskCreate', name: '任务甲' },
    { type: 'taskCreate', name: '任务乙' },
    { type: 'workspace' },
  ], { workspaceRoot, configHome });
  assert.equal(first.code, 0, `准备任务失败：\n${first.output}`);
  const taskA = first.payload.steps[0].response.task;
  const taskB = first.payload.steps[1].response.task;

  // 人为把最近任务指向更早创建的任务甲，验证恢复优先级是 recent 而不是 created_at。
  const recentFile = findRecentTasksFile(configHome);
  assert.ok(recentFile, '启动后应写入 recent-tasks.json');
  fs.writeFileSync(recentFile, `${JSON.stringify([taskA.root])}\n`, 'utf8');

  const second = await runWorkspace([
    { type: 'workspace' },
    { type: 'open', path: fixture },
    { type: 'taskOpen', taskRoot: taskB.root },
    {
      type: 'computeDirect',
      request: {
        index: 'ndvi',
        sourcePath: fixture,
        confirmed: true,
        bands: { red: { band: 3 }, nir: { band: 4 } },
      },
    },
    { type: 'workspace' },
  ], { workspaceRoot, configHome });
  assert.equal(second.code, 0, `切换任务流程失败：\n${second.output}`);

  const before = second.payload.steps[0].snapshot;
  assert.equal(before.currentTaskName, '任务甲', 'recent 有效时应优先于更近创建的任务乙');
  assert.equal(before.currentTaskId, taskA.task_id);

  const opened = second.payload.steps[1].snapshot;
  assert.equal(opened.openState, 'opened');
  assert.equal(opened.openedRasterPath, fixture);
  assert.equal(opened.currentTaskName, '任务甲');

  const afterSwitch = second.payload.steps[2].snapshot;
  assert.equal(afterSwitch.currentTaskName, '任务乙');
  assert.equal(afterSwitch.currentTaskId, taskB.task_id);
  assert.equal(afterSwitch.openedRasterPath, '', '切任务后渲染侧不得保留上一景');
  assert.equal(afterSwitch.viewingRasterPath, '', '切任务后不得保留上一景预览');
  assert.equal(afterSwitch.openState, '');
  assert.equal(afterSwitch.rightPaneMode, 'folder', '切任务后右栏应列出新任务的文件夹');
  assert.equal(afterSwitch.folderEmptyVisible, true, '新任务还没有文件时应是真实文件夹空态');

  const compute = second.payload.steps[3];
  assert.equal(compute.response.ok, false);
  assert.equal(compute.response.needs_input, true);
  assert.equal(compute.response.reason, 'raster_not_opened');
  assert.equal(compute.snapshot.openedRasterPath, '');

  const last = second.payload.steps[4];
  assert.equal(last.info.current_task?.name, '任务乙');
  assert.equal(second.payload.currentTaskName, '任务乙');
  assert.equal(second.payload.openedRasterPath, '', '主进程 openedRaster 必须已清空');
  assert.equal(second.payload.computeRequests.length, 1);
  assert.equal(second.payload.computeRequests[0].sourcePath, fixture);
});
