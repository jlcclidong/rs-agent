'use strict';

/**
 * 隐藏 Electron 窗口：产品窗不再用 Ctrl/Cmd+1..6 切换评审态。
 *
 * 先打开一景真实夹具进入 opened/empty，再逐个派发 Ctrl+1..6、Meta+1..6
 * 的 keydown。数字键既不能把 body class 切到 nomodel/plan/plan-bands/result/
 * compare，也不能像旧逻辑那样经 setState('empty') 清掉已打开影像。
 * 最后确认 Escape 仍能关闭模型配置对话框。
 */

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { launch } = require('../src/launch');
const { createReflectanceFixture } = require('./fixture-raster');

const ROOT = path.resolve(__dirname, '..');
const DIGITS = ['1', '2', '3', '4', '5', '6'];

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

async function runWorkspace(steps) {
  const work = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-no-digit-'));
  const spec = path.join(work, 'probe.json');
  fs.writeFileSync(spec, JSON.stringify({ steps }), 'utf8');
  const sink = captureSink();
  const env = {
    ...process.env,
    XDG_CONFIG_HOME: path.join(work, 'xdg'),
    RS_AGENT_MODEL_CONFIG_PATH: path.join(work, 'model.env'),
    // 指向不存在的假仓库 .env，避免测试读取真实仓库密钥。
    RS_AGENT_PROJECT_ENV_PATH: path.join(work, 'missing-repo.env'),
    RS_AGENT_WORKSPACE_ROOT: path.join(work, 'workspace'),
  };
  delete env.MODEL;
  delete env.OPENAI_BASE_URL;
  delete env.OPENAI_API_KEY;
  const code = await launch({
    appPath: ROOT,
    userArgs: [`--workspace-probe=${spec}`],
    env,
    stdout: sink,
    stderr: sink,
    forwardSignals: false,
    logger: { info() {}, warn() {}, error() {} },
  });
  return { code, output: sink.text(), work, payload: parseWorkspaceResult(sink.text()) };
}

test('隐藏窗：Ctrl/Cmd+1..6 不切评审态、不清已打开影像，Escape 仍关弹窗', {
  timeout: 180000,
}, async (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-no-digit-fixture-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const fixture = createReflectanceFixture(path.join(dir, 'reflectance-4band.tif'));

  const steps = [{ type: 'open', path: fixture }];
  for (const key of DIGITS) {
    steps.push({ type: 'keydown', options: { key, ctrlKey: true } });
  }
  for (const key of DIGITS) {
    steps.push({ type: 'keydown', options: { key, metaKey: true } });
  }
  steps.push({ type: 'modelDialogOpen' });
  steps.push({ type: 'keydown', options: { key: 'Escape' } });

  const run = await runWorkspace(steps);
  t.after(() => fs.rmSync(run.work, { recursive: true, force: true }));
  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);

  const results = run.payload.steps;
  const opened = results[0].snapshot;
  assert.match(opened.currentState, /(?:^|\s)state-empty(?:\s|$)/);
  assert.equal(opened.openState, 'opened');
  assert.equal(opened.openedRasterPath, fixture);

  // Ctrl+1..6 与 Meta+1..6 都不能切到任何评审态，也不能清掉已打开影像。
  for (let offset = 1; offset <= 12; offset += 1) {
    const kind = offset <= 6 ? 'Ctrl' : 'Meta';
    const key = DIGITS[(offset - 1) % 6];
    const step = results[offset];
    const snapshot = step.snapshot;
    const label = `${kind}+${key} 不应切换评审态`;
    assert.match(snapshot.currentState, /(?:^|\s)state-empty(?:\s|$)/, label);
    assert.doesNotMatch(
      snapshot.currentState,
      /(?:^|\s)state-(?:nomodel|plan|plan-bands|result|compare)(?:\s|$)/,
      label,
    );
    assert.equal(snapshot.openState, 'opened', `${kind}+${key} 不应清掉 opened 状态`);
    assert.equal(snapshot.openedRasterPath, fixture, `${kind}+${key} 不应清掉已打开影像`);
    assert.equal(snapshot.sceneSrcKind, 'data-url', `${kind}+${key} 不应重置画布来源`);
    assert.equal(step.defaultPrevented, false, `${kind}+${key} 不应再被评审快捷键拦截`);
  }

  // 保留正常快捷键：Escape 关闭模型配置对话框。
  const dialogOpen = results[13];
  assert.equal(dialogOpen.modelDialogVisible, true, '设置菜单应能打开模型配置对话框');
  const escaped = results[14].snapshot;
  assert.equal(escaped.modelDialogVisible, false, 'Escape 仍应关闭模型配置对话框');
  assert.match(escaped.currentState, /(?:^|\s)state-empty(?:\s|$)/, 'Escape 不应改动当前状态');
  assert.equal(escaped.openedRasterPath, fixture, 'Escape 不应清掉已打开影像');
});
