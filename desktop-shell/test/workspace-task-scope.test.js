'use strict';

/**
 * P0-4 任务作用域：异步计算/聊天返回时若已切到别的任务，
 * 结果只留在发起任务，不写到新任务的对话、画布或 results/。
 *
 * 全部通过 src/launch.js 拉起真实隐藏 Electron 窗口（--workspace-probe），
 * 不向 DISPLAY 发送键鼠；工作区、夹具和 mock 模型都在临时目录里。
 */

const test = require('node:test');
const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const fs = require('node:fs');
const http = require('node:http');
const os = require('node:os');
const path = require('node:path');
const { randomUUID } = require('node:crypto');
const { spawnSync } = require('node:child_process');
const { launch } = require('../src/launch');
const { createReflectanceFixture, pythonPath } = require('./fixture-raster');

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

async function runWorkspace(steps, options = {}) {
  const base = options.base || fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-task-scope-'));
  const workspaceRoot = options.workspaceRoot || path.join(base, 'workspace');
  const configHome = options.configHome || path.join(base, 'config');
  fs.mkdirSync(configHome, { recursive: true });
  const emptyEnv = path.join(base, 'empty.env');
  fs.writeFileSync(emptyEnv, '', 'utf8');
  const spec = path.join(base, 'probe.json');
  fs.writeFileSync(spec, JSON.stringify({ steps }), 'utf8');
  const sink = captureSink();
  const env = {
    ...process.env,
    RS_AGENT_WORKSPACE_ROOT: workspaceRoot,
    XDG_CONFIG_HOME: configHome,
    RS_AGENT_MODEL_CONFIG_PATH: path.join(configHome, 'model.env'),
    RS_AGENT_PROJECT_ENV_PATH: emptyEnv,
    ...(options.env || {}),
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
  return {
    code,
    output: sink.text(),
    base,
    workspaceRoot,
    payload: parseWorkspaceResult(sink.text()),
  };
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

function startMockOpenAI(reply) {
  const requests = [];
  const server = http.createServer((req, res) => {
    let body = '';
    req.setEncoding('utf8');
    req.on('data', (chunk) => {
      body += chunk;
    });
    req.on('end', () => {
      let payload = {};
      try {
        payload = JSON.parse(body || '{}');
      } catch {
        payload = {};
      }
      requests.push({ url: req.url, payload });
      if (String(payload.model || '').includes(':')) {
        const error = JSON.stringify({
          error: {
            message: `The model \`${payload.model}\` does not exist`,
            type: 'invalid_request_error',
            code: 'model_not_found',
          },
        });
        res.writeHead(404, {
          'Content-Type': 'application/json',
          'Content-Length': Buffer.byteLength(error),
        });
        res.end(error);
        return;
      }
      const data = JSON.stringify({
        id: 'chatcmpl-task-scope',
        object: 'chat.completion',
        created: 1,
        model: payload.model || 'mock-model',
        choices: [{
          index: 0,
          message: { role: 'assistant', content: reply },
          finish_reason: 'stop',
        }],
        usage: { prompt_tokens: 1, completion_tokens: 1, total_tokens: 2 },
      });
      res.writeHead(200, {
        'Content-Type': 'application/json',
        'Content-Length': Buffer.byteLength(data),
      });
      res.end(data);
    });
  });
  return new Promise((resolve) => {
    server.listen(0, '127.0.0.1', () => {
      resolve({
        server,
        url: `http://127.0.0.1:${server.address().port}/v1`,
        requests,
        close: () => new Promise((done) => server.close(done)),
      });
    });
  });
}

function mockEnv(mockUrl) {
  return {
    MODEL: 'openai-chat:mock-model',
    OPENAI_BASE_URL: mockUrl,
    OPENAI_API_KEY: `sk-test-${randomUUID()}`,
    RSAGENT_USE_SYSTEM_PROXY: '0',
    PYDANTIC_AI_NO_BANNER: '1',
  };
}

test('计算延迟返回期间切任务：结果只落在发起任务，不写进新任务的画布/对话/results', {
  timeout: 240000,
}, async (t) => {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-scope-compute-'));
  t.after(() => fs.rmSync(base, { recursive: true, force: true }));
  const workspaceRoot = path.join(base, 'workspace');
  const taskA = createWorkspaceTask(workspaceRoot, 'task-scope-a', '任务甲');
  const taskB = createWorkspaceTask(workspaceRoot, 'task-scope-b', '任务乙');
  const fixture = createReflectanceFixture(path.join(base, 'scene.tif'));
  const fixtureHash = hashFile(fixture);
  assert.deepEqual(listTifs(path.join(taskA, 'results')), []);
  assert.deepEqual(listTifs(path.join(taskB, 'results')), []);

  const run = await runWorkspace([
    { type: 'taskOpen', taskRoot: taskA },
    { type: 'open', path: fixture },
    // 拉长 compute IPC：让「切到任务乙」发生在主进程真正开算之前。
    { type: 'setDelay', compute: 900 },
    { type: 'submitComposer', text: '看看植被情况' },
    { type: 'planCalibrationConfirm', options: { confirmed: true, awaitAuto: false } },
    { type: 'confirmStart', options: { settleMs: 80 } },
    { type: 'taskOpen', taskRoot: taskB },
    { type: 'actionFinish' },
    { type: 'folderList' },
    { type: 'taskOpen', taskRoot: taskA },
    { type: 'folderList' },
  ], { workspaceRoot });
  t.after(() => fs.rmSync(run.base, { recursive: true, force: true }));
  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);

  const steps = run.payload.steps;
  assert.equal(steps.length, 11, `步骤数量不符：\n${run.output}`);
  assert.ok(steps[3].snapshot, `第 4 步缺少快照：${JSON.stringify(steps[3])}`);
  assert.equal(steps[3].snapshot.planVisible, true, '应先出现方案卡');
  assert.equal(steps[3].snapshot.planCalibrationNeeded, true, '未缩放浮点先停问');
  assert.equal(steps[5].snapshot.workingStage, 'compute');
  assert.equal(steps[6].snapshot.currentTaskId, taskB.split(path.sep).pop());

  const afterSwitch = steps[6].snapshot;
  assert.equal(afterSwitch.openState, '', '切到任务乙后画布不能保留任务甲影像');
  assert.equal(afterSwitch.resultVisible, false);

  const finished = steps[7].snapshot;
  assert.equal(finished.currentTaskId, taskB.split(path.sep).pop());
  assert.equal(finished.planVisible, false, '任务乙对话不得出现任务甲的方案卡');
  assert.equal(finished.resultVisible, false, '任务乙对话不得出现任务甲的结果卡');
  assert.equal(finished.hasLiveResult, false, '任务乙画布不得出现任务甲的结果');
  assert.equal(finished.resultOutputPath, '');
  assert.doesNotMatch(finished.liveText, /已按确认的方案算完/);

  const folderB = steps[8];
  assert.deepEqual(folderB.snapshot.folderListing.results, [], '任务乙文件夹不得列出任务甲结果');
  assert.deepEqual(listTifs(path.join(taskB, 'results')), [], '任务乙 results/ 不得有新文件');
  assert.deepEqual(listTifs(path.join(taskA, 'results')).length, 1, '结果必须落在发起任务甲 results/');

  const resultA = listTifs(path.join(taskA, 'results'))[0];
  assert.ok(fs.existsSync(resultA));
  assert.equal(path.dirname(resultA), path.join(taskA, 'results'));
  assert.notEqual(path.dirname(resultA), path.join(taskB, 'results'));
  assert.equal(hashFile(fixture), fixtureHash, '源影像不能被计算改写');

  const compute = run.payload.computeRequests;
  assert.equal(compute.length, 1);
  assert.equal(compute[0].task_root, taskA, '主进程必须使用发起任务的 taskRoot');
  assert.equal(path.dirname(compute[0].results_dir), taskA, '计算 results_dir 必须属于任务甲');

  const folderA = steps[10];
  assert.equal(folderA.snapshot.currentTaskId, taskA.split(path.sep).pop(), '切回任务甲应恢复其上下文');
  assert.deepEqual(folderA.snapshot.folderListing.results, [resultA], '切回任务甲能看到结果属于自己');
});

test('聊天延迟返回期间切任务：回复只写发起任务的 conversations，不重绘新任务', {
  timeout: 240000,
}, async (t) => {
  const mock = await startMockOpenAI('mock 回复：这段对话只属于任务甲。');
  t.after(() => mock.close());
  const base = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-scope-chat-'));
  t.after(() => fs.rmSync(base, { recursive: true, force: true }));
  const workspaceRoot = path.join(base, 'workspace');
  const taskA = createWorkspaceTask(workspaceRoot, 'task-chat-a', '聊天甲');
  const taskB = createWorkspaceTask(workspaceRoot, 'task-chat-b', '聊天乙');

  const run = await runWorkspace([
    { type: 'taskOpen', taskRoot: taskA },
    { type: 'conversationCreate', title: '甲对话' },
    { type: 'setDelay', chat: 900 },
    { type: 'composerStart', text: '请说明这个任务', options: { settleMs: 80 } },
    { type: 'taskOpen', taskRoot: taskB },
    { type: 'actionFinish' },
    { type: 'taskOpen', taskRoot: taskA },
  ], { workspaceRoot, env: mockEnv(mock.url) });
  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);

  const steps = run.payload.steps;
  assert.equal(steps.length, 7, `步骤数量不符：\n${run.output}`);
  assert.ok(steps[3].snapshot, `第 4 步缺少快照：${JSON.stringify(steps[3])}`);
  assert.equal(steps[3].snapshot.workingStage, 'model');
  assert.equal(steps[3].snapshot.currentTaskId, taskA.split(path.sep).pop());

  const afterSwitch = steps[4].snapshot;
  assert.equal(afterSwitch.currentTaskId, taskB.split(path.sep).pop());
  assert.doesNotMatch(afterSwitch.liveText, /请说明这个任务/);
  assert.doesNotMatch(afterSwitch.liveText, /mock 回复：这段对话只属于任务甲/);

  const finished = steps[5].snapshot;
  assert.equal(finished.currentTaskId, taskB.split(path.sep).pop());
  assert.equal(finished.currentConversationId, '');
  assert.deepEqual(finished.currentConversationMessages, []);
  assert.doesNotMatch(finished.liveText, /mock 回复：这段对话只属于任务甲/, '任务乙不能被任务甲的回复重绘');
  assert.doesNotMatch(finished.liveText, /请说明这个任务/, '任务甲的用户消息不能出现在任务乙');
  assert.equal(run.payload.chatRequests.length, 1);
  assert.equal(run.payload.chatRequests[0].taskRoot, taskA, '聊天请求必须按发送时任务甲发出');
  assert.equal(mock.requests.length, 1);

  const conversationFiles = fs.readdirSync(path.join(taskA, 'conversations'))
    .filter((name) => name !== 'index.json' && name.endsWith('.json'));
  assert.equal(conversationFiles.length, 1);
  const history = JSON.parse(
    fs.readFileSync(path.join(taskA, 'conversations', conversationFiles[0]), 'utf8'),
  );
  assert.ok(history.messages.some((item) => item.role === 'user' && item.content === '请说明这个任务'));
  assert.ok(history.messages.some(
    (item) => item.role === 'assistant' && /mock 回复：这段对话只属于任务甲/.test(item.content),
  ));
  assert.deepEqual(
    fs.readdirSync(path.join(taskB, 'conversations')).filter((name) => name !== 'index.json'),
    [],
    '任务乙 conversations/ 不得出现任务甲的消息',
  );

  const reopened = steps[6].snapshot;
  assert.equal(reopened.currentTaskId, taskA.split(path.sep).pop());
  assert.ok(
    reopened.currentConversationMessages.some(
      (item) => /mock 回复：这段对话只属于任务甲/.test(item.content),
    ),
    '切回任务甲应能看到回复来自自己的历史',
  );
});

test('方案准备 inspect 较慢时切任务：方案卡不画到新任务对话里', {
  timeout: 240000,
}, async (t) => {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-scope-inspect-'));
  t.after(() => fs.rmSync(base, { recursive: true, force: true }));
  const workspaceRoot = path.join(base, 'workspace');
  const taskA = createWorkspaceTask(workspaceRoot, 'task-inspect-a', '方案甲');
  const taskB = createWorkspaceTask(workspaceRoot, 'task-inspect-b', '方案乙');
  const sceneA = createReflectanceFixture(path.join(taskA, 'input', 'scene-a.tif'));

  const run = await runWorkspace([
    { type: 'taskOpen', taskRoot: taskA },
    { type: 'addMention', path: sceneA },
    { type: 'setDelay', inspect: 900 },
    { type: 'composerStart', text: '算 NDVI', options: { settleMs: 80 } },
    { type: 'taskOpen', taskRoot: taskB },
    { type: 'actionFinish' },
  ], { workspaceRoot });
  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);

  const steps = run.payload.steps;
  assert.equal(steps[3].snapshot.workingStage, 'plan');

  const finished = steps[5].snapshot;
  assert.equal(finished.currentTaskId, taskB.split(path.sep).pop());
  assert.equal(finished.planVisible, false, '任务乙不得出现任务甲的方案卡');
  assert.equal(finished.workingCount, 0, '切走后不得在新任务残留「工作中」');
  assert.doesNotMatch(finished.liveText, /算 NDVI/);
  assert.equal(run.payload.computeRequests.length, 0, '准备方案阶段不得调用计算');
  assert.equal(run.payload.chatRequests.length, 0, '方案卡不得先调用聊天');
});
