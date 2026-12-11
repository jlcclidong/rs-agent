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
const { createHash, randomUUID } = require('node:crypto');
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
  return createHash('sha256').update(fs.readFileSync(filePath)).digest('hex');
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

function startMockOpenAI(reply, options = {}) {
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
      if (options.fail) {
        const error = JSON.stringify({
          error: {
            message: 'mock upstream failure',
            type: 'server_error',
            code: 'mock_failure',
          },
        });
        res.writeHead(500, {
          'Content-Type': 'application/json',
          'Content-Length': Buffer.byteLength(error),
        });
        res.end(error);
        return;
      }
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
    { type: 'planCalibrationConfirm', options: { confirmed: true } },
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

  const plan = steps[3].snapshot;
  // 新建对话先是草稿，出现方案卡时才落盘；真实 id 从这里开始。
  const firstConversationId = plan.currentConversationId;
  assert.ok(firstConversationId && !firstConversationId.startsWith('draft-'));
  assert.equal(plan.planVisible, true, '关键词意图应先出方案卡');
  assert.equal(plan.planIndex, 'ndvi');
  assert.equal(steps[4].chatRequests.length, 0, '方案卡之前不得调用 /agent/chat');
  assert.equal(plan.currentConversationMessages.length, 2, '方案卡与用户输入应写入真历史');

  const result = steps[6].snapshot;
  assert.equal(result.hasLiveResult, true);
  assert.equal(result.openState, 'opened');

  const chat = steps[7].snapshot;
  assert.equal(steps[8].chatRequests.length, 1, '非指数输入应经 sidecar 真发');
  assert.equal(steps[8].chatRequests[0].message, '请说明这个任务适合做什么');
  assert.equal(mock.requests.length, 1);
  assert.equal(mock.requests[0].payload.model, 'mock-model', '请求体应去掉 openai-chat: 前缀');
  assert.match(chat.liveText, /mock 回复：这里只说明任务用途/);
  assert.equal(chat.openState, 'opened', '对话不能清掉已打开影像');
  assert.equal(chat.hasLiveResult, true, '对话不能清掉已有结果');
  const chatMessages = chat.currentConversationMessages;
  assert.ok(chatMessages.length >= 4, '历史应包含方案卡两轮与本次问答');
  assert.equal(chatMessages[chatMessages.length - 1].role, 'assistant');
  assert.match(chatMessages[chatMessages.length - 1].content, /mock 回复/);

  const second = steps[9].snapshot;
  assert.notEqual(second.currentConversationId, firstConversationId);
  assert.equal(second.currentConversationMessages.length, 0);
  assert.equal(second.openState, 'opened', '新对话不得清掉影像');
  assert.equal(second.hasLiveResult, false, '新对话不得沿用上一段对话的 liveResult');
  assert.equal(second.conversationItems.length, 2);

  // 回看第一段：消息从 sidecar/磁盘重新加载，并保留影像与结果。
  const reopened = steps[10];
  assert.equal(reopened.snapshot.currentConversationId, firstConversationId);
  assert.ok(reopened.snapshot.currentConversationMessages.length >= 4);
  assert.equal(reopened.snapshot.openState, 'opened');
  assert.equal(reopened.snapshot.hasLiveResult, true);
  assert.equal(reopened.snapshot.conversationItems.length, 2);

  assert.equal(steps[11].listing.tasks.length, 1);
  // 历史文件在隔离重启后仍能读到，且包含 mock 回复。
  const historyFile = path.join(
    steps[0].response.task.root,
    'conversations',
    `${firstConversationId}.json`,
  );
  const history = JSON.parse(fs.readFileSync(historyFile, 'utf8'));
  assert.ok(history.messages.some((item) => /mock 回复/.test(item.content || '')));
});

test('隐藏窗：无 MODEL 时普通聊天仍禁用，但指数意图能在模型门禁前出卡且不调用聊天/计算', {
  timeout: 240000,
}, async (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-b4-nomodel-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const fixture = createReflectanceFixture(path.join(dir, 'scene.tif'));
  const beforeHash = hashFile(fixture);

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
    // 指数意图必须在 !modelConfigured 门禁之前分流。
    { type: 'submitComposer', text: '算 NDVI' },
  ], { env });
  t.after(() => fs.rmSync(run.base, { recursive: true, force: true }));
  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);

  const before = run.payload.steps[0].snapshot;
  assert.equal(before.modelConfigured, false);
  assert.equal(before.sendDisabled, true);
  assert.equal(run.payload.chatRequests.length, 0);

  const afterHello = run.payload.steps[2].snapshot;
  assert.equal(afterHello.sendDisabled, true, '普通聊天在无模型时仍不可发送');
  assert.equal(afterHello.planVisible, false, '「你好」不能被当成指数');
  assert.equal(run.payload.chatRequests.length, 0, '普通聊天不能绕过模型门禁发网络请求');

  const indexPlan = run.payload.steps[3].snapshot;
  assert.equal(indexPlan.planVisible, true, '无模型时「算 NDVI」也必须出方案卡');
  assert.equal(indexPlan.planIndex, 'ndvi');
  assert.equal(indexPlan.workingCount, 0, '方案卡出现后「工作中」不能残留');
  assert.match(indexPlan.planText, /NDVI = \(NIR/);
  assert.equal(run.payload.chatRequests.length, 0, '指数方案卡绝不能调用 /agent/chat');
  assert.equal(run.payload.computeRequests.length, 0, '确认前不能调用 /index/compute');
  assert.deepEqual(listTifs(dir), [fixture], '未确认时不能写出任何新 tif');
  assert.equal(hashFile(fixture), beforeHash, '源影像哈希必须保持不变');

  const taskRoot = run.payload.steps[2].snapshot.currentTaskRoot;
  assert.deepEqual(listTifs(path.join(taskRoot, 'results')), [], 'results/ 不得有新 tif');
});

test('隐藏窗：对话里的「工作中」覆盖准备方案、计算中、等待模型，并在结束后被卡片或回复替换', {
  timeout: 240000,
}, async (t) => {
  const mock = await startMockOpenAI('mock 回复：已经按你的方案算完了，这里只做结果解读。');
  t.after(() => mock.close());
  const base = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-b4-working-'));
  t.after(() => fs.rmSync(base, { recursive: true, force: true }));
  const workspaceRoot = path.join(base, 'workspace');
  const taskRoot = createWorkspaceTask(workspaceRoot, 'task-working', '阶段任务');
  const fixture = createReflectanceFixture(path.join(taskRoot, 'input', 'working.tif'));

  const run = await runWorkspace([
    { type: 'addMention', path: fixture },
    // @ 文件需要走 inspectRaster；拉长它来观察「工作中 · 准备方案」。
    { type: 'setDelay', inspect: 250 },
    { type: 'composerStart', text: '算 NDVI', options: { settleMs: 80 } },
    { type: 'actionFinish' },
    // 真正点开算按钮，拉长 computeIndex 来观察「工作中 · 计算中」。
    { type: 'setDelay', compute: 250 },
    { type: 'planCalibrationConfirm', options: { confirmed: true } },
    { type: 'confirmStart', options: { settleMs: 80 } },
    { type: 'actionFinish' },
    // 非指数对话：拉长 chat:send 来观察「工作中 · 等待模型」。
    { type: 'setDelay', chat: 250 },
    { type: 'composerStart', text: '请说明刚才的结果', options: { settleMs: 80 } },
    { type: 'actionFinish' },
  ], { env: mockEnv(mock.url), base, workspaceRoot });
  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);

  const steps = run.payload.steps;
  assert.equal(steps.length, 11);

  const preparing = steps[2].snapshot;
  assert.equal(preparing.workingVisible, true, '准备方案时对话里应有「工作中」');
  assert.equal(preparing.workingStage, 'plan');
  assert.match(preparing.workingText, /^工作中 · 准备方案$/);
  assert.equal(preparing.planVisible, false, '准备方案期间还没有方案卡');

  const planned = steps[3].snapshot;
  assert.equal(planned.planVisible, true);
  assert.equal(planned.planIndex, 'ndvi');
  assert.equal(planned.planConfirmDisabled, false, '方案卡按钮可点，由用户确认后计算');
  assert.equal(planned.workingCount, 0, '方案卡出现后「工作中」必须被替换');
  assert.doesNotMatch(planned.liveText, /工作中/);

  const computing = steps[6].snapshot;
  assert.equal(computing.workingVisible, true, '计算时对话里应有「工作中」');
  assert.equal(computing.workingStage, 'compute');
  assert.match(computing.workingText, /^工作中 · 计算中$/);

  const computed = steps[7].snapshot;
  assert.equal(computed.resultVisible, true, '确认后应写出真实结果');
  assert.equal(computed.workingCount, 0, '结果卡出现后「工作中」必须被替换');
  assert.doesNotMatch(computed.liveText, /工作中/);

  const waiting = steps[9].snapshot;
  assert.equal(waiting.workingVisible, true, '等待模型时对话里应有「工作中」');
  assert.equal(waiting.workingStage, 'model');
  assert.match(waiting.workingText, /^工作中 · 等待模型$/);
  assert.equal(waiting.chatSending, true);

  const replied = steps[10].snapshot;
  assert.equal(replied.workingCount, 0, '模型回复后「工作中」必须被替换');
  assert.doesNotMatch(replied.liveText, /工作中/);
  assert.match(replied.liveText, /mock 回复：已经按你的方案算完了/);
  assert.equal(run.payload.chatRequests.length, 1, '只有非指数对话发给模型');
  assert.equal(run.payload.computeRequests.length, 1, '指数只按方案卡确认计算一次');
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
    { type: 'planCalibrationConfirm', options: { confirmed: true } },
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
  assert.equal(steps[9].snapshot.hasLiveResult, true);

  const chat = steps[12].snapshot;
  assert.equal(steps[13].chatRequests.length, 1);
  assert.deepEqual(steps[13].chatRequests[0].selectedPaths, [sceneA]);
  assert.match(chat.liveText, /mock 回复：已收到 @ 引用的文件/);
  assert.equal(chat.openState, 'opened');
  assert.equal(chat.hasLiveResult, true);
});

test('隐藏窗：普通对话成功后，方案卡与结果卡仍留在对话流且可确认开算', {
  timeout: 240000,
}, async (t) => {
  const mock = await startMockOpenAI('mock 回复：普通聊天只追加文本，不清掉已有的卡。');
  t.after(() => mock.close());
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-p1-4-fixture-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const fixture = createReflectanceFixture(path.join(dir, 'plan-persist.tif'));

  const run = await runWorkspace([
    { type: 'taskCreate', name: '保卡任务' },
    { type: 'open', path: fixture },
    { type: 'submitComposer', text: '算 NDVI' },
    { type: 'planCalibrationConfirm', options: { confirmed: true } },
    { type: 'chatInfo' },
    { type: 'computeInfo' },
    { type: 'submitComposer', text: '请说明这个任务适合做什么' },
    { type: 'chatInfo' },
    { type: 'computeInfo' },
    { type: 'confirm' },
    { type: 'computeInfo' },
    { type: 'submitComposer', text: '请解读刚才的结果' },
    { type: 'chatInfo' },
    { type: 'computeInfo' },
  ], { env: mockEnv(mock.url) });
  t.after(() => fs.rmSync(run.base, { recursive: true, force: true }));
  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);

  const steps = run.payload.steps;
  const plan = steps[2].snapshot;
  assert.equal(plan.planVisible, true);
  assert.equal(plan.planIndex, 'ndvi');
  assert.equal(plan.planConfirmDisabled, false, '浮点按当前数值可直接点按钮');
  assert.equal(steps[4].chatRequests.length, 0, '指数意图不能先打模型');
  assert.equal(steps[5].computeRequests.length, 0, '用户点按钮前不得计算');

  // 普通聊天成功后：方案卡仍在 DOM、确认仍绑定原 plan，回复可见。
  const afterChat = steps[6].snapshot;
  assert.equal(steps[7].chatRequests.length, 1);
  assert.equal(afterChat.planVisible, true, '普通对话不能清掉方案卡');
  assert.equal(afterChat.planIndex, 'ndvi');
  assert.equal(afterChat.planConfirmDisabled, false, '尚未开算时按钮仍可用');
  assert.match(afterChat.planButton, /按 NDVI 开算/);
  assert.equal(afterChat.resultVisible, false, '普通聊天不能替用户开算');
  assert.equal(afterChat.workingCount, 0, '回复后「工作中」不能残留');
  assert.match(afterChat.liveText, /mock 回复：普通聊天只追加文本/);
  assert.equal(steps[8].computeRequests.length, 0, '普通聊天不能触发计算');

  // 仍能点原方案卡开算，说明 pendingPlans 没被普通聊天清掉。
  const confirmed = steps[9].snapshot;
  assert.equal(confirmed.resultVisible, true, '普通聊天后点开算应写出真实结果卡');
  assert.equal(confirmed.hasLiveResult, true);
  assert.equal(confirmed.resultIndex, 'ndvi');
  assert.equal(confirmed.planLocked, true, '开算后方案卡锁定');
  assert.equal(confirmed.planConfirmDisabled, true);
  assert.equal(steps[10].computeRequests.length, 1);
  assert.equal(steps[10].computeRequests[0].index, 'ndvi');

  // 有结果卡后再发普通聊天：结果卡不能只留在 liveResult 对象里。
  const afterResultChat = steps[11].snapshot;
  assert.equal(steps[12].chatRequests.length, 2);
  assert.equal(afterResultChat.resultVisible, true, '普通对话不能清掉结果卡');
  assert.equal(afterResultChat.resultIndex, 'ndvi');
  assert.equal(afterResultChat.hasLiveResult, true);
  assert.equal(afterResultChat.planVisible, true, '方案卡也应继续留在对话流');
  assert.match(afterResultChat.liveText, /mock 回复：普通聊天只追加文本/);
  assert.equal(afterResultChat.workingCount, 0);
  assert.equal(steps[13].computeRequests.length, 1, '普通聊天不能重复计算');
});

test('隐藏窗：模型请求失败并重载历史时，也不清掉方案卡与待确认方案', {
  timeout: 240000,
}, async (t) => {
  const mock = await startMockOpenAI('', { fail: true });
  t.after(() => mock.close());
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-p1-4-fail-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const fixture = createReflectanceFixture(path.join(dir, 'plan-fail.tif'));

  const run = await runWorkspace([
    { type: 'taskCreate', name: '失败保卡任务' },
    { type: 'open', path: fixture },
    { type: 'submitComposer', text: '算 NDVI' },
    // 先不开算：模型失败后才能验证方案卡没被清掉。
    { type: 'submitComposer', text: '这次模型会失败' },
    { type: 'chatInfo' },
    { type: 'workspace' },
    // 失败重载后仍可点原方案卡开算。
    { type: 'confirm' },
    { type: 'computeInfo' },
  ], { env: mockEnv(mock.url) });
  t.after(() => fs.rmSync(run.base, { recursive: true, force: true }));
  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);

  const steps = run.payload.steps;
  assert.equal(steps[2].snapshot.planVisible, true);
  const failed = steps[5].snapshot;
  assert.equal(steps[4].chatRequests.length, 1, '失败请求也应先真发到模型');
  assert.equal(failed.planVisible, true, '失败重载不能清掉方案卡');
  assert.equal(failed.planIndex, 'ndvi');
  assert.equal(failed.planConfirmDisabled, false, '失败重载后按钮仍应可用');
  assert.equal(failed.resultVisible, false);
  assert.equal(failed.workingCount, 0, '失败后「工作中」不能残留');
  assert.match(failed.liveText, /这次模型会失败/, '用户气泡应在失败重载后仍可见');

  // 磁盘历史重载没有清 pendingPlans，原方案卡仍能确认开算。
  const confirmed = steps[6].snapshot;
  assert.equal(confirmed.resultVisible, true, '失败后仍可用原方案卡开算');
  assert.equal(steps[7].computeRequests.length, 1);
  assert.equal(steps[7].computeRequests[0].index, 'ndvi');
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
  // 草稿在第一句话真发时落盘；重启后只应看到这段已落盘对话。
  const conversationId = first.payload.steps[2].snapshot.currentConversationId;
  assert.ok(conversationId && !conversationId.startsWith('draft-'));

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

test('隐藏窗：整句能力问题走固定说明，不调用模型并按 Markdown 显示', {
  timeout: 240000,
}, async (t) => {
  const mock = await startMockOpenAI('不应被调用');
  t.after(() => mock.close());
  const run = await runWorkspace([
    { type: 'taskCreate', name: '能力说明任务' },
    { type: 'conversationCreate', title: '能力说明' },
    { type: 'submitComposer', text: '你能做什么' },
    { type: 'chatInfo' },
  ], { env: mockEnv(mock.url) });
  t.after(() => fs.rmSync(run.base, { recursive: true, force: true }));
  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);
  assert.equal(run.payload.chatRequests.length, 1, '固定说明仍由 sidecar 落盘并返回');
  assert.equal(mock.requests.length, 0, '固定说明不能发模型请求');

  const chat = run.payload.steps[2].snapshot;
  assert.match(chat.liveText, /这个工作台目前能做四类事/);
  assert.match(chat.liveText, /NDVI、NDWI、EVI、SAVI/);
  const messages = chat.currentConversationMessages;
  assert.equal(messages[messages.length - 1].role, 'assistant');
  assert.match(
    messages[messages.length - 1].content,
    /这个工作台目前能做四类事/,
  );
});
