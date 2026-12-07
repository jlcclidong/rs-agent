'use strict';

/**
 * 隐藏 Electron 窗口里的模型配置验收。
 *
 * 使用临时 RS_AGENT_MODEL_CONFIG_PATH / XDG_CONFIG_HOME / 假仓库 .env，
 * 不读取真实仓库 .env；窗口 show:false，不向 DISPLAY 发送键鼠。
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

async function runModelProbe({ work, modelEnv, steps }) {
  const spec = path.join(work, 'probe.json');
  fs.writeFileSync(spec, JSON.stringify({ steps }), 'utf8');
  const sink = captureSink();
  const env = {
    ...process.env,
    XDG_CONFIG_HOME: path.join(work, 'xdg'),
    RS_AGENT_MODEL_CONFIG_PATH: modelEnv,
    // 指向不存在的假仓库 .env，避免测试读取真实仓库密钥。
    RS_AGENT_PROJECT_ENV_PATH: path.join(work, 'missing-repo.env'),
    RS_AGENT_WORKSPACE_ROOT: path.join(work, 'workspace'),
  };
  delete env.MODEL;
  delete env.OPENAI_BASE_URL;
  delete env.OPENAI_API_KEY;
  delete env.RSAGENT_USE_SYSTEM_PROXY;
  for (const name of [
    'HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY',
    'http_proxy', 'https_proxy', 'all_proxy',
  ]) {
    delete env[name];
  }

  const code = await launch({
    appPath: ROOT,
    userArgs: [`--workspace-probe=${spec}`],
    env,
    stdout: sink,
    stderr: sink,
    forwardSignals: false,
    logger: { info() {}, warn() {}, error() {} },
  });
  return { code, output: sink.text(), payload: parseWorkspaceResult(sink.text()) };
}

test('隐藏窗：未配置禁用发送，保存后状态诚实，清空 MODEL 再禁用', {
  timeout: 180000,
}, async (t) => {
  const work = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-model-dialog-'));
  t.after(() => fs.rmSync(work, { recursive: true, force: true }));
  const modelEnv = path.join(work, 'user-config', 'config', 'model.env');

  const run = await runModelProbe({
    work,
    modelEnv,
    steps: [
      { type: 'modelInfo' },
      { type: 'modelDialogOpen' },
      {
        type: 'modelDialogSave',
        config: {
          model: 'fake:model',
          baseUrl: 'https://example.invalid/v1',
          apiKey: 'sk-test-old',
          useSystemProxy: false,
        },
      },
      { type: 'modelGet' },
      { type: 'modelInfo' },
      {
        type: 'modelDialogSave',
        config: { model: '', baseUrl: '', apiKey: '', useSystemProxy: false },
      },
      { type: 'modelInfo' },
    ],
  });
  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);

  const steps = run.payload.steps;
  const initial = steps[0].snapshot;
  assert.equal(initial.modelConfigured, false);
  assert.equal(initial.sendDisabled, true, '未配置 MODEL 时发送按钮必须禁用');
  assert.match(initial.statusText, /未配置模型/);
  assert.doesNotMatch(initial.statusText, /模型已就绪/);

  const opened = steps[1];
  assert.equal(opened.modelDialogVisible, true, '设置菜单应能打开模型配置对话框');
  assert.equal(opened.openedFromMenu, 'settings', '模型配置应从「设置」菜单打开');
  assert.equal(opened.modelKeyState, '未配置');
  assert.equal(opened.modelApiKeyEmpty, true, '密钥输入框不能回显明文');

  const saved = steps[2];
  assert.equal(saved.modelConfigured, true);
  assert.equal(saved.sendDisabled, false, '已配置 MODEL 后发送按钮应可用');
  assert.match(saved.statusText, /模型已配置/);
  assert.doesNotMatch(saved.statusText, /未配置模型/);
  assert.doesNotMatch(saved.statusText, /模型已就绪/);
  assert.equal(saved.modelDialogVisible, false, '保存成功后对话框应关闭');
  assert.equal(saved.modelKeyState, '已配置');
  assert.equal(saved.modelApiKeyEmpty, true, '保存后必须清空密钥输入框');
  assert.ok(fs.existsSync(modelEnv), '配置应写入临时用户目录');
  assert.equal(fs.statSync(modelEnv).mode & 0o777, 0o600);
  assert.equal(
    fs.readFileSync(modelEnv, 'utf8').includes('OPENAI_API_KEY=sk-test-old'),
    true,
    '新输入的假密钥应落盘',
  );

  const loaded = steps[3].response;
  assert.equal(loaded.ok, true);
  assert.equal(loaded.config.model, 'fake:model');
  assert.equal(loaded.config.apiKeyConfigured, true);
  assert.equal(JSON.stringify(loaded).includes('sk-test-old'), false, '配置读取不能回传密钥');

  const infoAfterSave = steps[4].info;
  assert.equal(infoAfterSave.model.configured, true);
  assert.equal(infoAfterSave.model.apiKeyConfigured, true);
  assert.equal(JSON.stringify(infoAfterSave).includes('sk-test-old'), false, 'app:info 不能包含密钥');
  assert.equal(JSON.stringify(infoAfterSave).includes('fake:model'), false, 'app:info 不返回模型值');

  const cleared = steps[5];
  assert.equal(cleared.modelConfigured, false, '清空 MODEL 后应回到未配置');
  assert.equal(cleared.sendDisabled, true, '清空 MODEL 后发送按钮必须禁用');
  assert.match(cleared.statusText, /未配置模型/);
  assert.doesNotMatch(cleared.statusText, /模型已就绪/);
  assert.equal(
    fs.readFileSync(modelEnv, 'utf8').includes('OPENAI_API_KEY=sk-test-old'),
    true,
    '空密钥不能覆盖已保存的密钥',
  );
  assert.equal(
    fs.readFileSync(modelEnv, 'utf8').includes('MODEL=\n'),
    true,
    '清空 MODEL 应写为空值',
  );

  const infoAfterClear = steps[6].info;
  assert.equal(infoAfterClear.model.configured, false);
  assert.equal(JSON.stringify(infoAfterClear).includes('sk-test-old'), false);
});

test('隐藏窗：无代理变量时开启系统代理给出诚实提示', {
  timeout: 180000,
}, async (t) => {
  const work = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-model-proxy-'));
  t.after(() => fs.rmSync(work, { recursive: true, force: true }));
  const modelEnv = path.join(work, 'user-config', 'config', 'model.env');

  const run = await runModelProbe({
    work,
    modelEnv,
    steps: [{
      type: 'modelDialogSave',
      config: {
        model: 'fake:model',
        baseUrl: 'https://example.invalid/v1',
        apiKey: 'sk-test-proxy',
        useSystemProxy: true,
      },
    }],
  });
  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);

  const saved = run.payload.steps[0];
  assert.equal(saved.modelConfigured, true);
  assert.match(saved.toastText, /未检测到可用的系统代理变量/);
  assert.match(saved.toastText, /不会使用虚假代理/);
  assert.equal(saved.toastText.includes('sk-test-proxy'), false, '提示不能回显密钥');
  const text = fs.readFileSync(modelEnv, 'utf8');
  assert.match(text, /RSAGENT_USE_SYSTEM_PROXY=1/, '开关本身仍应如实落盘');
  assert.equal(/^(HTTP|HTTPS|ALL)_PROXY=/m.test(text), false, '不能伪造代理变量');
});

test('隐藏窗：启动读取用户目录配置，已保存配置也算已配置', {
  timeout: 180000,
}, async (t) => {
  const work = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-model-startup-'));
  t.after(() => fs.rmSync(work, { recursive: true, force: true }));
  const modelEnv = path.join(work, 'user-config', 'config', 'model.env');
  fs.mkdirSync(path.dirname(modelEnv), { recursive: true });
  fs.writeFileSync(
    modelEnv,
    'MODEL=fake:saved\nOPENAI_BASE_URL=https://saved.invalid/v1\n'
      + 'OPENAI_API_KEY=sk-test-saved\nRSAGENT_USE_SYSTEM_PROXY=0\n',
    { encoding: 'utf8', mode: 0o600 },
  );

  const run = await runModelProbe({
    work,
    modelEnv,
    steps: [{ type: 'modelInfo' }, { type: 'modelDialogOpen' }],
  });
  assert.equal(run.code, 0, `隐藏窗流程失败：\n${run.output}`);

  const info = run.payload.steps[0].info;
  assert.equal(info.model.configured, true, '用户目录已保存的 MODEL 也算已配置');
  assert.equal(info.model.apiKeyConfigured, true);
  assert.equal(JSON.stringify(info).includes('sk-test-saved'), false);

  const opened = run.payload.steps[1];
  assert.equal(opened.modelDialogVisible, true);
  assert.equal(opened.openedFromMenu, 'settings', '模型配置应从「设置」菜单打开');
  assert.equal(opened.modelKeyState, '已配置');
  assert.match(opened.modelKeyPlaceholder, /已保存/);
  assert.equal(opened.modelApiKeyEmpty, true, '已保存的密钥不能回显到输入框');
  assert.equal(opened.sendDisabled, false);
  assert.match(opened.statusText, /模型已配置/);
  assert.doesNotMatch(opened.statusText, /未配置模型|模型已就绪/);
});
