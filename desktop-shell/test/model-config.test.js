'use strict';

/**
 * 模型配置的纯 Node 启动加载与 sidecar 落盘测试。
 *
 * 所有文件都在临时目录，使用假配置；不读取仓库根真实 .env，也不打印密钥。
 */

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const readline = require('node:readline');
const { spawn } = require('node:child_process');
const {
  loadStartupEnvironment,
  modelSummary,
  proxyEnvironment,
  readModelConfigValues,
} = require('../src/model-config');
const { postJson } = require('../src/sidecar-client');

const ROOT = path.resolve(__dirname, '..');
const SIDECAR = path.join(ROOT, 'sidecar', 'server.py');

function pythonPath() {
  if (process.env.RS_AGENT_PYTHON) {
    return process.env.RS_AGENT_PYTHON;
  }
  const venv = path.resolve(ROOT, '..', '.venv', 'bin', 'python');
  return fs.existsSync(venv) ? venv : 'python3';
}

function waitForListening(proc, timeoutMs = 6000) {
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
          resolve(message);
        }
      } catch {
        // 忽略非 JSON 日志。
      }
    });
    proc.once('error', reject);
    proc.once('exit', (code) => {
      if (!settled) {
        settled = true;
        reject(new Error(`sidecar 提前退出：${code}`));
      }
    });
  });
}

test('启动加载只补缺失：进程环境 > 用户配置 > 仓库 .env', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-model-env-'));
  try {
    const repoEnv = path.join(dir, 'repo.env');
    const userEnv = path.join(dir, 'user', 'config', 'model.env');
    fs.mkdirSync(path.dirname(userEnv), { recursive: true });
    fs.writeFileSync(
      repoEnv,
      'MODEL=fake:repo\nOPENAI_API_KEY=sk-test-repo\nSHARED=from-repo\n',
      'utf8',
    );
    fs.writeFileSync(
      userEnv,
      'MODEL=fake:user\nOPENAI_BASE_URL=https://user.invalid/v1\nSHARED=from-user\n',
      'utf8',
    );

    const environ = {};
    const result = loadStartupEnvironment({
      environ,
      projectEnvPath: repoEnv,
      userEnvPath: userEnv,
    });

    assert.equal(environ.MODEL, 'fake:user', '用户配置应覆盖仓库 .env');
    assert.equal(environ.SHARED, 'from-user', '用户配置优先于仓库 .env');
    assert.equal(environ.OPENAI_BASE_URL, 'https://user.invalid/v1');
    assert.equal(environ.OPENAI_API_KEY, 'sk-test-repo', '仓库 .env 只补仍未存在的键');
    assert.equal(result.summary.configured, true);

    const processEnvironment = { MODEL: 'fake:process' };
    const processWins = loadStartupEnvironment({
      environ: processEnvironment,
      projectEnvPath: repoEnv,
      userEnvPath: userEnv,
    });
    assert.equal(processEnvironment.MODEL, 'fake:process', '进程环境不能被文件覆盖');
    assert.equal(processWins.summary.configured, true);

    const summaryText = JSON.stringify(modelSummary(environ));
    assert.equal(summaryText.includes('sk-test-repo'), false, '摘要不能包含密钥');
    assert.equal(summaryText.includes('fake:user'), false, '摘要不返回模型值');
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test('对话框回填值不含密钥，只给是否已配置', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-model-values-'));
  try {
    const envPath = path.join(dir, 'config', 'model.env');
    fs.mkdirSync(path.dirname(envPath), { recursive: true });
    fs.writeFileSync(
      envPath,
      'MODEL=fake:model\nOPENAI_BASE_URL=https://example.invalid/v1\n'
        + 'OPENAI_API_KEY=sk-test-old\nRSAGENT_USE_SYSTEM_PROXY=1\n',
      'utf8',
    );
    const values = readModelConfigValues(envPath, {});
    assert.equal(values.model, 'fake:model');
    assert.equal(values.baseUrl, 'https://example.invalid/v1');
    assert.equal(values.configured, true);
    assert.equal(values.apiKeyConfigured, true);
    assert.equal(values.useSystemProxy, true);
    assert.equal(JSON.stringify(values).includes('sk-test-old'), false);
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
});

test('代理环境只规范化真实存在的变量，没有变量时为空', () => {
  assert.deepEqual(proxyEnvironment({}), {});
  const values = proxyEnvironment({
    ALL_PROXY: 'socks5://127.0.0.1:1080',
    HTTP_PROXY: 'http://127.0.0.1:7890/',
    NO_PROXY: 'localhost',
  });
  assert.equal(values.ALL_PROXY, 'http://127.0.0.1:1080');
  assert.equal(values.HTTP_PROXY, 'http://127.0.0.1:7890/');
  assert.equal('NO_PROXY' in values, false);
  assert.equal(JSON.stringify(values).includes('socks'), false);
});

test('sidecar 模型配置接口写用户目录、0600、空密钥不覆盖、可清空 MODEL', async (t) => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-model-sidecar-'));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const envPath = path.join(dir, 'config', 'model.env');
  const sidecarEnv = { ...process.env, OPENAI_API_KEY: '' };
  // 隔离真实桌面代理，确保“无代理变量”分支可复现。
  for (const name of [
    'HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY',
    'http_proxy', 'https_proxy', 'all_proxy',
  ]) {
    delete sidecarEnv[name];
  }
  const proc = spawn(pythonPath(), [SIDECAR, '--host', '127.0.0.1', '--port', '0'], {
    stdio: ['ignore', 'pipe', 'pipe'],
    env: sidecarEnv,
  });
  t.after(() => {
    if (!proc.killed) {
      proc.kill('SIGTERM');
    }
  });

  const listening = await waitForListening(proc);
  const saved = await postJson(listening.port, '/config/model/save', {
    env_path: envPath,
    model: 'fake:first',
    base_url: 'https://example.invalid/v1',
    api_key: 'sk-test-old',
    use_system_proxy: false,
  }, { timeout: 5000 });
  assert.equal(saved.body.ok, true);
  assert.equal(JSON.stringify(saved.body).includes('sk-test-old'), false, '响应不能回传密钥');
  assert.equal(fs.statSync(envPath).mode & 0o777, 0o600, '配置文件必须是 0600');
  assert.equal(fs.statSync(path.dirname(envPath)).mode & 0o777, 0o700, '配置目录应为 0700');

  const blankKey = await postJson(listening.port, '/config/model/save', {
    env_path: envPath,
    model: '',
    base_url: '',
    api_key: '',
    use_system_proxy: false,
  }, { timeout: 5000 });
  assert.equal(blankKey.body.ok, true);
  assert.equal(blankKey.body.config.configured, false, '清空 MODEL 后应为未配置');
  assert.equal(blankKey.body.config.apiKeyConfigured, true, '空密钥不能覆盖旧密钥');
  assert.equal(blankKey.body.config.useSystemProxy, false);
  assert.equal(JSON.stringify(blankKey.body).includes('sk-test-old'), false);
  assert.equal(fs.readFileSync(envPath, 'utf8').includes('OPENAI_API_KEY=sk-test-old'), true);
  assert.equal(fs.readFileSync(envPath, 'utf8').includes('MODEL=\n'), true);

  const loaded = await postJson(listening.port, '/config/model/get', {
    env_path: envPath,
  }, { timeout: 5000 });
  assert.equal(loaded.body.ok, true);
  assert.equal(loaded.body.config.configured, false);
  assert.equal(loaded.body.config.apiKeyConfigured, true);
  assert.equal(JSON.stringify(loaded.body).includes('sk-test-old'), false);

  const proxyOn = await postJson(listening.port, '/config/model/save', {
    env_path: envPath,
    model: 'fake:proxy',
    base_url: 'https://example.invalid/v1',
    api_key: '',
    use_system_proxy: true,
  }, { timeout: 5000 });
  assert.equal(proxyOn.body.ok, true);
  assert.equal(proxyOn.body.proxy_active, false, '没有代理变量时不能标记为生效');
  assert.match(proxyOn.body.warning, /未检测到可用的系统代理变量/);
  assert.match(proxyOn.body.warning, /不会使用虚假代理/);
  assert.equal(JSON.stringify(proxyOn.body).includes('sk-test-old'), false);
});
