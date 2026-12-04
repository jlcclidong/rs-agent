'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { EventEmitter } = require('node:events');
const { spawnSync } = require('node:child_process');
const {
  inspectChromeSandbox,
  needsSandboxFallback,
  buildElectronArgs,
  shouldRetryWithSoftware,
  softwareRenderEnv,
} = require('../src/launch-utils');
const { launch } = require('../src/launch');

const ROOT = path.resolve(__dirname, '..');
const SILENT_STREAM = { write() {} };

function fakeSpawn(results) {
  const calls = [];
  const spawnImpl = (binary, args, options) => {
    const index = calls.length;
    calls.push({ binary, args, options });
    const child = new EventEmitter();
    child.stdout = new EventEmitter();
    child.stderr = new EventEmitter();
    child.kill = () => {};
    const result = results[Math.min(index, results.length - 1)];
    setImmediate(() => {
      if (result.output) {
        child.stderr.emit('data', Buffer.from(result.output));
      }
      child.emit('exit', result.code ?? null, result.signal ?? null);
    });
    return child;
  };
  return { spawnImpl, calls };
}

function launchOptions(overrides = {}) {
  const messages = [];
  return {
    messages,
    options: {
      electronBinary: '/tmp/fake-electron',
      appPath: '/tmp/fake-app',
      sandboxPath: '/tmp/fake-electron-dir/chrome-sandbox',
      sandbox: { path: '/tmp/fake', exists: true, uid: 0, mode: 0o104755, configured: true },
      platform: 'linux',
      env: {},
      stdout: SILENT_STREAM,
      stderr: SILENT_STREAM,
      forwardSignals: false,
      logger: {
        info: (message) => messages.push(message),
        warn: (message) => messages.push(message),
        error: (message) => messages.push(message),
      },
      ...overrides,
    },
  };
}

test('chrome-sandbox 不存在、属主非 root 或缺少 setuid 时判定需要降级', () => {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-sandbox-'));
  const sandboxPath = path.join(dir, 'chrome-sandbox');
  fs.writeFileSync(sandboxPath, 'fake sandbox');
  fs.chmodSync(sandboxPath, 0o755);

  const missing = inspectChromeSandbox(path.join(dir, 'missing'));
  assert.equal(missing.exists, false);
  assert.equal(missing.configured, false);
  assert.equal(needsSandboxFallback(missing), true);

  const installedAsUser = inspectChromeSandbox(sandboxPath);
  assert.equal(installedAsUser.exists, true);
  assert.equal(installedAsUser.configured, false);
  assert.equal(needsSandboxFallback(installedAsUser), true);

  const rootWithoutSetuid = { exists: true, uid: 0, mode: 0o100755, configured: false };
  assert.equal(needsSandboxFallback(rootWithoutSetuid), true);

  const userWithSetuid = { exists: true, uid: 1000, mode: 0o104755, configured: false };
  assert.equal(needsSandboxFallback(userWithSetuid), true);
});

test('沙箱未配置时启动参数包含 --no-sandbox，且不会重复添加', () => {
  const broken = { exists: true, uid: 1000, mode: 0o100755, configured: false };
  const args = buildElectronArgs({
    appPath: '/app',
    userArgs: ['--state=plan'],
    sandbox: broken,
    platform: 'linux',
  });

  assert.deepEqual(args, [
    '--no-sandbox',
    '--disable-setuid-sandbox',
    '/app',
    '--state=plan',
  ]);

  const explicit = buildElectronArgs({
    appPath: '/app',
    userArgs: ['--no-sandbox'],
    sandbox: broken,
    platform: 'linux',
  });
  assert.equal(explicit.filter((arg) => arg === '--no-sandbox').length, 1);
  assert.equal(explicit.includes('--disable-setuid-sandbox'), false);
});

test('chrome-sandbox 已配置为 root + 4755 时不关闭 Chromium 沙箱', () => {
  const healthy = { exists: true, uid: 0, mode: 0o104755, configured: true };
  assert.equal(needsSandboxFallback(healthy), false);

  const args = buildElectronArgs({
    appPath: '/app',
    userArgs: ['--state=result'],
    sandbox: healthy,
    platform: 'linux',
  });

  assert.deepEqual(args, ['/app', '--state=result']);
  assert.equal(args.includes('--no-sandbox'), false);
  assert.equal(args.includes('--disable-setuid-sandbox'), false);
});

test('非 Linux 平台不自动添加无沙箱参数', () => {
  const args = buildElectronArgs({
    appPath: '/app',
    userArgs: [],
    sandbox: { exists: false, uid: null, mode: null },
    platform: 'darwin',
  });
  assert.deepEqual(args, ['/app']);
});

test('正常退出码 0 不会触发软件渲染重试', async () => {
  const { spawnImpl, calls } = fakeSpawn([{ code: 0 }]);
  const { options } = launchOptions({ spawnImpl });

  const code = await launch(options);
  assert.equal(code, 0);
  assert.equal(calls.length, 1);
});

test('启动失败（非 0 / SIGTRAP / GPU 日志）会以软件渲染重试并添加 --disable-gpu', async () => {
  for (const firstResult of [
    { code: 1, output: 'MESA-LOADER: failed to open dri_gbm.so: Permission denied' },
    { code: null, signal: 'SIGTRAP' },
  ]) {
    const { spawnImpl, calls } = fakeSpawn([firstResult, { code: 0 }]);
    const { options, messages } = launchOptions({ spawnImpl });

    const code = await launch(options);

    assert.equal(code, 0);
    assert.equal(calls.length, 2);
    assert.equal(calls[1].args.includes('--disable-gpu'), true);
    assert.equal(calls[1].args.includes('--disable-gpu-compositing'), true);
    assert.equal(calls[1].options.env.LIBGL_ALWAYS_SOFTWARE, '1');
    assert.ok(messages.some((message) => message.includes('已降级软件渲染')));
  }
});

test('软件渲染重试失败时返回第二次退出的码，环境变量可禁用重试', async () => {
  const failTwice = fakeSpawn([{ code: 2 }, { code: 3 }]);
  const first = launchOptions({
    spawnImpl: failTwice.spawnImpl,
    sandbox: { exists: true, uid: 1000, mode: 0o100755, configured: false },
  });
  const code = await launch(first.options);
  assert.equal(code, 3);
  assert.equal(failTwice.calls.length, 2);
  assert.equal(failTwice.calls[0].args.includes('--no-sandbox'), true);

  const disabled = fakeSpawn([{ code: 4 }]);
  const second = launchOptions({
    spawnImpl: disabled.spawnImpl,
    env: { RS_AGENT_SHELL_DISABLE_RETRY: '1' },
  });
  const disabledCode = await launch(second.options);
  assert.equal(disabledCode, 4);
  assert.equal(disabled.calls.length, 1);
  assert.ok(second.messages.some((message) => message.includes('禁用')));
});

test('shouldRetryWithSoftware 不重试用户主动结束', () => {
  assert.equal(shouldRetryWithSoftware({ code: 0 }), false);
  assert.equal(shouldRetryWithSoftware({ code: null, signal: 'SIGINT' }), false);
  assert.equal(shouldRetryWithSoftware({ code: null, signal: 'SIGTERM' }), false);
  assert.equal(shouldRetryWithSoftware({ code: null, signal: 'SIGTRAP' }), true);
  assert.equal(shouldRetryWithSoftware({ code: 1 }), true);
  assert.equal(shouldRetryWithSoftware({ code: 1 }, { softwareRendering: true }), false);
  assert.equal(shouldRetryWithSoftware({ code: 1 }, { disabled: true }), false);
});

test('软件渲染重试环境会开启 Mesa 软件渲染', () => {
  const env = softwareRenderEnv({ FOO: 'bar' });
  assert.equal(env.FOO, 'bar');
  assert.equal(env.LIBGL_ALWAYS_SOFTWARE, '1');
});

test('npm 启动脚本全部经过启动器而不是裸 electron .', () => {
  const pkg = JSON.parse(fs.readFileSync(path.join(ROOT, 'package.json'), 'utf8'));
  for (const name of [
    'start',
    'dev',
    'start:empty',
    'start:nomodel',
    'start:plan',
    'start:plan-bands',
    'start:result',
    'start:compare',
  ]) {
    assert.match(pkg.scripts[name], /node src\/launch\.js/);
    assert.equal(pkg.scripts[name].startsWith('electron '), false);
  }
  assert.match(pkg.scripts['start:empty'], /--state=empty/);
  assert.match(pkg.scripts['start:nomodel'], /--state=nomodel/);
  assert.match(pkg.scripts['start:plan-bands'], /--state=plan-bands/);
  assert.match(pkg.scripts['start:compare'], /--state=compare/);
  assert.match(pkg.scripts['smoke:window'], /--smoke-test/);
});

test('README 写清开发 / 打包沙箱区别、软件渲染降级与六个评审状态', () => {
  const readme = fs.readFileSync(path.join(ROOT, 'README.md'), 'utf8');
  for (const text of [
    'chrome-sandbox',
    '--no-sandbox',
    '4755',
    'root',
    '--disable-gpu',
    'LIBGL_ALWAYS_SOFTWARE',
    'RS_AGENT_SHELL_DISABLE_RETRY',
    '--smoke-test',
    'sudo',
    'npm run start:empty',
    'npm run start:nomodel',
    'npm run start:plan',
    'npm run start:plan-bands',
    'npm run start:result',
    'npm run start:compare',
    '?state=',
    '#state=',
    '--state=',
    '不是产品界面',
  ]) {
    assert.ok(readme.includes(text), `README 缺少说明：${text}`);
  }
});

test('启动器与主进程通过 node --check', () => {
  for (const file of [
    'src/launch.js',
    'src/launch-utils.js',
    'src/main.js',
    'src/preload.js',
    'src/sidecar.js',
  ]) {
    const result = spawnSync(process.execPath, ['--check', path.join(ROOT, file)], {
      encoding: 'utf8',
    });
    assert.equal(result.status, 0, `${file} 语法错误：${result.stderr}`);
  }
});

test('真实窗口冒烟：--smoke-test 创建窗口后立即退出', {
  skip: process.env.RS_AGENT_RUN_ELECTRON_SMOKE !== '1'
    ? '设置 RS_AGENT_RUN_ELECTRON_SMOKE=1 且有显示环境时运行'
    : false,
}, () => {
  const result = spawnSync(process.execPath, ['src/launch.js', '--smoke-test'], {
    cwd: ROOT,
    encoding: 'utf8',
    timeout: 45000,
    env: {
      ...process.env,
      RS_AGENT_SHELL_DISABLE_RETRY: '1',
    },
  });
  const output = `${result.stdout ?? ''}${result.stderr ?? ''}`;
  assert.equal(result.status, 0, `冒烟启动失败：\n${output}`);
  assert.doesNotMatch(output, /The SUID sandbox helper binary was found, but is not configured correctly/);
  assert.doesNotMatch(output, /SIGTRAP/);
  assert.match(output, /\[smoke\]/);
});
