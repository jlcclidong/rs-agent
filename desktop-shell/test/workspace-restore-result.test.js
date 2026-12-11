'use strict';

/**
 * 切回已算完的对话：不能像「还没开算」。
 *
 * 复现步骤：算完 NDVI → 文件夹点选把 previewOnly 置 true → 切到新对话 →
 * 切回原对话。旧实现缓存恢复不清 previewOnly，右下角「对比」一直禁用；
 * 缓存里没有 liveResult 时还会返回 true 跳过磁盘结果卡恢复。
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

async function runWorkspace(steps, options = {}) {
  const base = options.base || fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-restore-result-'));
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

test('隐藏窗：算完切走再切回，完成消息、liveResult 与对比按钮都恢复', {
  timeout: 240000,
}, async (t) => {
  const base = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-restore-result-case-'));
  t.after(() => fs.rmSync(base, { recursive: true, force: true }));
  const fixture = createReflectanceFixture(path.join(base, 'restore-result.tif'));

  const run = await runWorkspace([
    { type: 'taskCreate', name: '切回结果任务' },
    // 标题不能叫「对话 N」：首句用户话会把占位标题替换掉，导致按标题切回失效。
    { type: 'conversationCreate', title: '结果对话' },
    { type: 'open', path: fixture },
    { type: 'submitComposer', text: '算 NDVI' },
    { type: 'planCalibrationConfirm', options: { confirmed: true } },
    { type: 'confirm' },
    { type: 'actionFinish' },
    // 文件夹点选只预览：把 previewOnly 置 true，liveResult 仍保留在对话里。
    { type: 'folderSelect', path: fixture },
    { type: 'conversationCreate', title: '另一段' },
    { type: 'conversationOpen', title: '结果对话' },
    { type: 'actionFinish' },
  ], { base });

  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);
  const steps = run.payload.steps;
  const computed = steps[6].snapshot;
  const conversationId = computed.currentConversationId;
  assert.ok(conversationId && !conversationId.startsWith('draft-'), '对话应已落盘');
  assert.equal(computed.resultVisible, true);
  assert.equal(computed.hasLiveResult, true);
  assert.ok(
    computed.currentConversationMessages.some(
      (message) => message.role === 'assistant'
        && /已完成本地 NDVI 计算：/.test(message.content || ''),
    ),
    '开算成功后应追加一条助手完成消息',
  );
  assert.ok(
    computed.currentConversationMessages.some(
      (message) => /等待你在本地确认后开算/.test(message.content || ''),
    ),
    '旧的等待文案不应被改写',
  );

  const previewed = steps[7].snapshot;
  assert.equal(previewed.previewOnly, true, '文件夹点选应是预览态');

  const restored = steps[10].snapshot;
  assert.equal(restored.currentConversationId, conversationId);
  assert.equal(restored.hasLiveResult, true, '切回后应恢复该对话自己的结果');
  assert.equal(restored.resultVisible, true, '切回后结果卡仍在');
  assert.equal(restored.previewOnly, false, '切回对话必须清掉 previewOnly');
  assert.equal(restored.compareBtnDisabled, false, '清掉 previewOnly 后「对比」应可用');
  assert.ok(
    !/开算之后才能与来源快照对比/.test(restored.compareBtnTitle || ''),
    '对比按钮不应再提示「开算之后才能与来源快照对比」',
  );
  assert.ok(
    restored.currentConversationMessages.some(
      (message) => /已完成本地 NDVI 计算：/.test(message.content || ''),
    ),
    '切回后对话区应能看到完成消息',
  );
});
