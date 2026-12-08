'use strict';

/**
 * desktop-shell 启动器。
 *
 * 职责：
 * 1. 检查 Electron 自带的 chrome-sandbox 是否已按 Chromium 要求配置；
 * 2. 未配置时在命令行层追加 --no-sandbox（这一步必须发生在 Electron 进程内检查之前）；
 * 3. 首次启动失败时自动附加软件渲染开关重试一次；
 * 4. 把 Electron 的退出码原样返回。
 *
 * 沙箱辅助程序需要 root 拥有并带 setuid（4755）。开发机 npm install 后通常不具备
 * 这两个条件，因此只对开发启动做降级；正式安装包仍应把它装成 root:root 4755。
 */

const path = require('node:path');
const { spawn } = require('node:child_process');
const {
  inspectChromeSandbox,
  sandboxIssue,
  needsSandboxFallback,
  buildElectronArgs,
  shouldRetryWithSoftware,
  softwareRenderEnv,
} = require('./launch-utils');

const MAX_LOG_CHARS = 64 * 1024;

function resolveElectronBinary() {
  // 在普通 Node 进程中，electron 包的入口导出的是可执行文件路径。
  return require('electron');
}

function resolveSandboxPath(electronBinary) {
  if (process.env.RS_AGENT_SHELL_SANDBOX) {
    return process.env.RS_AGENT_SHELL_SANDBOX;
  }
  return path.join(path.dirname(electronBinary), 'chrome-sandbox');
}

function runOnce(options) {
  const {
    electronBinary,
    args,
    env,
    spawnImpl,
    logger,
    stdout,
    stderr,
    forwardSignals,
  } = options;

  return new Promise((resolve) => {
    let settled = false;
    let output = '';
    let child;

    const finish = (result) => {
      if (settled) {
        return;
      }
      settled = true;
      cleanupSignals();
      resolve(result);
    };

    const onData = (stream, chunk) => {
      const text = String(chunk);
      output += text;
      if (output.length > MAX_LOG_CHARS) {
        output = output.slice(-MAX_LOG_CHARS);
      }
      stream.write(chunk);
    };

    const forward = (signal) => {
      try {
        child?.kill(signal);
      } catch {
        // 子进程可能已经退出，忽略。
      }
    };
    const onSigint = () => forward('SIGINT');
    const onSigterm = () => forward('SIGTERM');
    const cleanupSignals = () => {
      if (!forwardSignals) {
        return;
      }
      process.removeListener('SIGINT', onSigint);
      process.removeListener('SIGTERM', onSigterm);
    };

    try {
      child = spawnImpl(electronBinary, args, {
        stdio: ['ignore', 'pipe', 'pipe'],
        env,
      });
    } catch (error) {
      logger.error(`[launch] 无法启动 Electron：${error.message}`);
      finish({ code: 1, signal: null, output: String(error), spawnError: error });
      return;
    }

    if (forwardSignals) {
      process.once('SIGINT', onSigint);
      process.once('SIGTERM', onSigterm);
    }

    child.stdout?.on('data', (chunk) => onData(stdout, chunk));
    child.stderr?.on('data', (chunk) => onData(stderr, chunk));
    // 子进程输出按 UTF-8 解码。否则一个汉字可能被切在两个 Buffer 之间，
    // String(chunk) 逐块解码会把它变成 U+FFFD，隐藏窗验收读到的中文就不稳定。
    child.stdout?.setEncoding?.('utf8');
    child.stderr?.setEncoding?.('utf8');

    child.once('error', (error) => {
      logger.error(`[launch] Electron 进程错误：${error.message}`);
      finish({ code: 1, signal: null, output, spawnError: error });
    });

    child.once('exit', (code, signal) => {
      finish({ code, signal, output });
    });
  });
}

function describeResult(result) {
  if (result.signal) {
    return `信号 ${result.signal}`;
  }
  return `退出码 ${result.code}`;
}

async function launch(options = {}) {
  const logger = options.logger ?? console;
  const env = options.env ?? process.env;
  const platform = options.platform ?? process.platform;
  const stdout = options.stdout ?? process.stdout;
  const stderr = options.stderr ?? process.stderr;
  const spawnImpl = options.spawnImpl ?? spawn;
  const forwardSignals = options.forwardSignals ?? true;
  const electronBinary = options.electronBinary ?? resolveElectronBinary();
  const appPath = options.appPath ?? path.resolve(__dirname, '..');
  const userArgs = options.userArgs ?? process.argv.slice(2);
  const sandboxPath = options.sandboxPath ?? resolveSandboxPath(electronBinary);

  const statSyncImpl = options.statSyncImpl;
  const sandbox = options.sandbox
    ?? (statSyncImpl
      ? inspectChromeSandbox(sandboxPath, statSyncImpl)
      : inspectChromeSandbox(sandboxPath));

  if (platform === 'linux') {
    const issue = sandboxIssue(sandbox);
    if (issue) {
      logger.warn(`[launch] ${issue}；已降级无沙箱启动（--no-sandbox）。`);
      logger.warn('[launch] 这是开发机 npm install 后的正常现象，无需每次 sudo chmod chrome-sandbox。');
    } else {
      logger.info('[launch] chrome-sandbox 已正确配置，保持 Chromium 沙箱开启。');
    }
  }

  const baseArgs = buildElectronArgs({
    appPath,
    userArgs,
    sandbox,
    platform,
  });

  logger.info(`[launch] 启动 Electron：${electronBinary} ${baseArgs.join(' ')}`);
  const first = await runOnce({
    electronBinary,
    args: baseArgs,
    env,
    spawnImpl,
    logger,
    stdout,
    stderr,
    forwardSignals,
  });

  if (first.code === 0 && !first.signal) {
    return 0;
  }

  const retryDisabled = env.RS_AGENT_SHELL_DISABLE_RETRY === '1';
  if (!shouldRetryWithSoftware(first, {
    softwareRendering: false,
    disabled: retryDisabled,
  })) {
    if (retryDisabled) {
      logger.warn(`[launch] 首次启动失败（${describeResult(first)}），软件渲染重试已被 RS_AGENT_SHELL_DISABLE_RETRY=1 禁用。`);
    } else {
      logger.warn(`[launch] Electron 结束（${describeResult(first)}）。`);
    }
    return typeof first.code === 'number' ? first.code : 1;
  }

  logger.warn(`[launch] 首次启动失败（${describeResult(first)}），已降级软件渲染后重试（--disable-gpu）。`);

  const retryArgs = buildElectronArgs({
    appPath,
    userArgs,
    sandbox,
    softwareRendering: true,
    platform,
  });

  logger.info(`[launch] 软件渲染重试：${electronBinary} ${retryArgs.join(' ')}`);
  const second = await runOnce({
    electronBinary,
    args: retryArgs,
    env: softwareRenderEnv(env),
    spawnImpl,
    logger,
    stdout,
    stderr,
    forwardSignals,
  });

  if (second.code !== 0 || second.signal) {
    logger.error(`[launch] 软件渲染重试仍失败（${describeResult(second)}）。`);
  }

  return typeof second.code === 'number' ? second.code : 1;
}

if (require.main === module) {
  launch()
    .then((code) => {
      // 不用 process.exit，避免截断 Electron 最后几行日志。
      process.exitCode = code;
    })
    .catch((error) => {
      console.error(`[launch] 启动器异常：${error?.stack ?? error}`);
      process.exitCode = 1;
    });
}

module.exports = {
  launch,
  runOnce,
  resolveElectronBinary,
  resolveSandboxPath,
};
