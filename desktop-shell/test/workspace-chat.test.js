'use strict';

/**
 * 对话真发、多段历史与 @ 引用的隐藏窗验收。
 *
 * 模型请求全部发到测试进程内启动的 mock OpenAI 兼容接口；窗口始终 show:false，
 * 不向 DISPLAY 发送键鼠。工作区、配置目录和用户数据都放在临时目录，
 * 假密钥只在子进程环境里生成，不打印到测试输出。
 */

const test = require('node:test');
const assert = require('node:assert/strict');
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
        // 与真实接口一致：带提供方前缀的标识会被拒绝，钉住去前缀行为。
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
        id: 'chatcmpl-desktop-mock',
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

async function runWorkspace(steps, options = {}) {
  const base = options.base || fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-b4-ui-'));
  const workspaceRoot = options.workspaceRoot || path.join(base, 'workspace');
  const configHome = options.configHome || path.join(base, 'config');
  const emptyEnv = path.join(base, 'empty.env');
  fs.mkdirSync(configHome, { recursive: true });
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

function mockEnv(mockUrl) {
  return {
    // 桌面配置允许带提供方前缀；请求侧应只发送剥离后的标识。
    MODEL: 'openai-chat:mock-model',
    OPENAI_BASE_URL: mockUrl,
    OPENAI_API_KEY: `sk-test-${randomUUID()}`,
    RSAGENT_USE_SYSTEM_PROXY: '0',
    PYDANTIC_AI_NO_BANNER: '1',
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

test('隐藏窗：方案卡先于 LLM，非指数对话经 mock 真发并按对话落盘历史', {
  timeout: 240000,
}, async (t) => {
  const mock = await startMockOpenAI('mock 回复：这里只说明任务用途，不做影像计算。');
  t.after(() => mock.close());
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-b4-fixture-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const fixture = createReflectanceFixture(path.join(dir, 'reflectance-4band.tif'));

  const run = await runWorkspace([
    { type: 'taskCreate', name: '对话任务' },
    { type: 'conversationCreate', title: '第一段' },
    { type: 'open', path: fixture },
    { type: 'submitComposer', text: '看看植被情况' },
    { type: 'chatInfo' },
    { type: 'confirm' },
    { type: 'submitComposer', text: '请说明这个任务适合做什么' },
    { type: 'chatInfo' },
    { type: 'conversationCreate', title: '第二段' },
    { type: 'conversationOpen', conversationId: '' },
    { type: 'workspace' },
  ], { env: mockEnv(mock.url) });
  t.after(() => fs.rmSync(run.base, { recursive: true, force: true }));
  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);

  const steps = run.payload.steps;
  assert.equal(steps[0].response.ok, true);
  assert.equal(steps[1].response.ok, true);
  const firstConversationId = steps[1].snapshot.currentConversationId;

  const plan = steps[3].snapshot;
  assert.equal(plan.planVisible, true, '关键词意图应先出方案卡');
  assert.equal(plan.planIndex, 'ndvi');
  assert.equal(steps[4].chatRequests.length, 0, '方案卡之前不得调用 /agent/chat');
  assert.equal(plan.currentConversationMessages.length, 2, '方案卡与用户输入应写入真历史');

  const result = steps[5].snapshot;
  assert.equal(result.hasLiveResult, true);
  assert.equal(result.openState, 'opened');

  const chat = steps[6].snapshot;
  assert.equal(steps[7].chatRequests.length, 1, '非指数输入应经 sidecar 真发');
  assert.equal(steps[7].chatRequests[0].message, '请说明这个任务适合做什么');
  assert.equal(mock.requests.length, 1);
  assert.equal(mock.requests[0].payload.model, 'mock-model', '请求体应去掉 openai-chat: 前缀');
  assert.match(chat.liveText, /mock 回复：这里只说明任务用途/);
  assert.equal(chat.openState, 'opened', '对话不能清掉已打开影像');
  assert.equal(chat.hasLiveResult, true, '对话不能清掉已有结果');
  const chatMessages = chat.currentConversationMessages;
  assert.ok(chatMessages.length >= 4, '历史应包含方案卡两轮与本次问答');
  assert.equal(chatMessages[chatMessages.length - 1].role, 'assistant');
  assert.match(chatMessages[chatMessages.length - 1].content, /mock 回复/);

  const second = steps[8].snapshot;
  assert.notEqual(second.currentConversationId, firstConversationId);
  assert.equal(second.currentConversationMessages.length, 0);
  assert.equal(second.openState, 'opened', '新对话不得清掉影像');
  assert.equal(second.hasLiveResult, true, '新对话不得清掉结果');
  assert.equal(second.conversationItems.length, 2);

  // 回看第一段：消息从 sidecar/磁盘重新加载，并保留影像与结果。
  const reopened = steps[9];
  assert.equal(reopened.snapshot.currentConversationId, firstConversationId);
  assert.ok(reopened.snapshot.currentConversationMessages.length >= 4);
  assert.equal(reopened.snapshot.openState, 'opened');
  assert.equal(reopened.snapshot.hasLiveResult, true);
  assert.equal(reopened.snapshot.conversationItems.length, 2);

  assert.equal(steps[10].listing.tasks.length, 1);
  // 历史文件在隔离重启后仍能读到，且包含 mock 回复。
  const historyFile = path.join(
    steps[0].response.task.root,
    'conversations',
    `${firstConversationId}.json`,
  );
  const history = JSON.parse(fs.readFileSync(historyFile, 'utf8'));
  assert.ok(history.messages.some((item) => /mock 回复/.test(item.content || '')));
});

test('隐藏窗：无 MODEL 时发送仍禁用且不调用聊天接口', {
  timeout: 240000,
}, async (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-b4-nomodel-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const fixture = createReflectanceFixture(path.join(dir, 'scene.tif'));

  const env = {
    ...process.env,
    PYDANTIC_AI_NO_BANNER: '1',
  };
  for (const key of [
    'MODEL',
    'OPENAI_BASE_URL',
    'OPENAI_API_KEY',
    'RSAGENT_USE_SYSTEM_PROXY',
  ]) {
    delete env[key];
  }

  const run = await runWorkspace([
    { type: 'taskCreate', name: '无模型任务' },
    { type: 'open', path: fixture },
    { type: 'submitComposer', text: '你好' },
  ], { env });
  t.after(() => fs.rmSync(run.base, { recursive: true, force: true }));
  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);

  const before = run.payload.steps[0].snapshot;
  assert.equal(before.modelConfigured, false);
  assert.equal(before.sendDisabled, true);
  assert.equal(run.payload.chatRequests.length, 0);
  const after = run.payload.steps[2].snapshot;
  assert.equal(after.sendDisabled, true);
});

test('隐藏窗：@ 候选来自当前任务真实文件，芯片可移除，发送注入路径并让角色带独立路径与波段', {
  timeout: 240000,
}, async (t) => {
  const mock = await startMockOpenAI('mock 回复：已收到 @ 引用的文件。');
  t.after(() => mock.close());
  const base = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-b4-at-'));
  t.after(() => fs.rmSync(base, { recursive: true, force: true }));
  const workspaceRoot = path.join(base, 'workspace');
  const taskRoot = createWorkspaceTask(workspaceRoot, 'task-at', '引用任务');
  const sceneA = createReflectanceFixture(path.join(taskRoot, 'input', 'scene-a.tif'));
  const sceneB = createReflectanceFixture(path.join(taskRoot, 'input', 'scene-b.tif'));

  const run = await runWorkspace([
    { type: 'workspace' },
    { type: 'open', path: sceneA },
    { type: 'listMentions', query: 'scene-b' },
    { type: 'addMention', path: sceneB },
    { type: 'removeMention', path: sceneB },
    { type: 'addMention', path: sceneB },
    { type: 'submitComposer', text: '看看植被情况' },
    { type: 'chatInfo' },
    { type: 'confirm' },
    { type: 'removeMention', path: sceneB },
    { type: 'addMention', path: sceneA },
    { type: 'submitComposer', text: '请说明 @ 引用的这个文件' },
    { type: 'chatInfo' },
  ], { env: mockEnv(mock.url), workspaceRoot });
  t.after(() => fs.rmSync(run.base, { recursive: true, force: true }));
  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);

  const steps = run.payload.steps;
  const name = steps[0].snapshot.currentTaskName;
  assert.equal(name, '引用任务');

  const mentionList = steps[2].snapshot;
  assert.equal(mentionList.mentionMenuVisible, true);
  assert.ok(mentionList.mentionCandidates.includes(sceneB), '@ 候选应包含当前任务真实文件');

  const added = steps[3].snapshot;
  assert.deepEqual(added.mentionChips, [sceneB]);
  const removed = steps[4].snapshot;
  assert.deepEqual(removed.mentionChips, []);
  const readded = steps[5].snapshot;
  assert.deepEqual(readded.mentionChips, [sceneB]);

  const plan = steps[6].snapshot;
  assert.equal(plan.planVisible, true);
  assert.equal(plan.chatSending, false);
  assert.equal(steps[7].chatRequests.length, 0, '@ 关键词仍先出方案卡');
  assert.match(plan.planText, /scene-b\.tif/);

  const computed = run.payload.computeRequests[0];
  assert.equal(computed.sourcePath, sceneB);
  assert.equal(computed.bands.red.path, sceneB);
  assert.equal(computed.bands.nir.path, sceneB);
  assert.equal(computed.bands.red.band > 0, true);
  assert.equal(steps[8].snapshot.hasLiveResult, true);

  const chat = steps[11].snapshot;
  assert.equal(steps[12].chatRequests.length, 1);
  assert.deepEqual(steps[12].chatRequests[0].selectedPaths, [sceneA]);
  assert.match(chat.liveText, /mock 回复：已收到 @ 引用的文件/);
  assert.equal(chat.openState, 'opened');
  assert.equal(chat.hasLiveResult, true);
});

test('隐藏窗：隔离重启后对话列表与真历史仍在', {
  timeout: 240000,
}, async (t) => {
  const mock = await startMockOpenAI('mock 回复：历史会留在任务对话目录。');
  t.after(() => mock.close());
  const base = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-b4-restart-'));
  t.after(() => fs.rmSync(base, { recursive: true, force: true }));
  const workspaceRoot = path.join(base, 'workspace');
  const configHome = path.join(base, 'config');

  const first = await runWorkspace([
    { type: 'taskCreate', name: '重启历史任务' },
    { type: 'conversationCreate', title: '保留对话' },
    { type: 'submitComposer', text: '请记住这段对话' },
  ], {
    base,
    workspaceRoot,
    configHome,
    env: mockEnv(mock.url),
  });
  assert.equal(first.code, 0, `首次启动失败：\n${first.output}`);
  const conversationId = first.payload.steps[1].snapshot.currentConversationId;
  assert.ok(conversationId);

  const second = await runWorkspace([
    { type: 'workspace' },
  ], {
    base,
    workspaceRoot,
    configHome,
  });
  assert.equal(second.code, 0, `二次启动失败：\n${second.output}`);
  const restored = second.payload.steps[0].snapshot;
  assert.equal(restored.currentTaskName, '重启历史任务');
  assert.equal(restored.conversationItems.length, 1);
  assert.equal(restored.conversationItems[0].id, conversationId);
  assert.ok(restored.currentConversationMessages.length >= 2);
  assert.equal(restored.currentConversationMessages[0].content, '请记住这段对话');
  assert.match(
    restored.currentConversationMessages[restored.currentConversationMessages.length - 1].content,
    /mock 回复：历史会留在任务对话目录/,
  );
  assert.equal(second.payload.chatRequests.length, 0, '重启只读历史，不应再次请求模型');
});
