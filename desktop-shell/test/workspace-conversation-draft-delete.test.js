'use strict';

/**
 * 对话草稿与删除：
 *
 * - 「＋ 新对话」只建内存草稿，不写 index.json，编号按已落盘对话数生成；
 * - 第一句话 / 第一张卡出现后才调用 /conversation/create；
 * - 空对话与有内容对话都能删除，删除前必须确认；
 * - 删当前对话时切到相邻对话，不白屏、不串话。
 */

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { launch } = require('../src/launch');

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

async function runWorkspace(steps, options = {}) {
  const base = options.base || fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-draft-delete-'));
  const workspaceRoot = options.workspaceRoot || path.join(base, 'workspace');
  const configHome = options.configHome || path.join(base, 'config');
  const emptyEnv = path.join(base, 'empty.env');
  fs.mkdirSync(configHome, { recursive: true });
  fs.writeFileSync(emptyEnv, '', 'utf8');
  const spec = path.join(base, 'probe.json');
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
  return {
    code,
    output: sink.text(),
    base,
    payload: parseWorkspaceResult(sink.text()),
  };
}

test('隐藏窗：草稿不落盘、首句落盘，空/有内容对话删除都要确认', {
  timeout: 240000,
}, async (t) => {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-draft-delete-case-'));
  t.after(() => fs.rmSync(base, { recursive: true, force: true }));

  const run = await runWorkspace([
    { type: 'taskCreate', name: '草稿删除任务' },
    // 只新建、不说话：此刻不能有 conversations/*.json。
    { type: 'conversationCreate', title: '草稿 A' },
    { type: 'actionFinish' },
    // 只有草稿时，磁盘/索引里不能有这段会话。
    { type: 'conversationList' },
    // 第一句话落盘，之后 currentConversationId 变成真实 id。
    { type: 'appendMessage', role: 'assistant', content: '草稿 A 的第一句' },
    { type: 'actionFinish' },
    // 新建空对话，先取消一次删除，再确认删除。
    { type: 'conversationCreate', title: '空对话' },
    { type: 'actionFinish' },
    { type: 'conversationDelete', title: '空对话', options: { confirm: false } },
    { type: 'actionFinish' },
    { type: 'conversationDelete', title: '空对话', options: { confirm: true } },
    { type: 'actionFinish' },
    // 有内容的对话也要能删；删当前对话后应切到相邻的草稿 A。
    { type: 'conversationCreate', title: '有内容' },
    { type: 'appendMessage', role: 'assistant', content: '有内容的第一句' },
    { type: 'actionFinish' },
    { type: 'conversationDelete', title: '有内容', options: { confirm: true } },
    { type: 'actionFinish' },
  ], { base });

  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);
  const steps = run.payload.steps;
  const taskRoot = steps[0].response.task.root;
  const conversationsDir = path.join(taskRoot, 'conversations');

  const draft = steps[2].snapshot;
  assert.ok(draft.currentConversationId.startsWith('draft-'), '新对话应是内存草稿');
  assert.equal(draft.currentConversationMessages.length, 0);
  const draftList = steps[3].response;
  assert.equal(draftList.ok, true);
  assert.deepEqual(draftList.conversations, [], '只建草稿时 sidecar 索引里没有对话');

  const persisted = steps[5].snapshot;
  const persistedId = persisted.currentConversationId;
  assert.ok(persistedId && !persistedId.startsWith('draft-'), '第一句话后应变真实对话');
  assert.ok(
    steps[3].response.conversations.length === 0,
    '草稿不占编号；第一句话之前索引为空',
  );

  const afterCancel = steps[9].snapshot;
  assert.ok(
    afterCancel.conversationItems.some((item) => item.title === '空对话'),
    '取消确认后不能删除空对话',
  );

  const afterEmptyDelete = steps[11].snapshot;
  assert.ok(
    !afterEmptyDelete.conversationItems.some((item) => item.title === '空对话'),
    '确认后应删除空对话',
  );

  const afterContentDelete = steps[16].snapshot;
  assert.ok(
    !afterContentDelete.conversationItems.some((item) => item.title === '有内容'),
    '有内容的对话也应能删除',
  );
  assert.equal(
    afterContentDelete.currentConversationId,
    persistedId,
    '删当前对话后应切到相邻的草稿 A，不能白屏',
  );
  assert.ok(
    afterContentDelete.currentConversationMessages.some(
      (message) => /草稿 A 的第一句/.test(message.content || ''),
    ),
    '切到相邻对话后应显示它自己的历史',
  );

  const finalIndex = JSON.parse(
    fs.readFileSync(path.join(conversationsDir, 'index.json'), 'utf8'),
  );
  assert.deepEqual(
    finalIndex.conversations.map((item) => item.conversation_id),
    [persistedId],
    '删除后 index.json 只保留真实存在的对话',
  );
  const remainingFiles = fs.readdirSync(conversationsDir)
    .filter((name) => name.endsWith('.json') && name !== 'index.json')
    .sort();
  assert.deepEqual(remainingFiles, [`${persistedId}.json`]);
});
