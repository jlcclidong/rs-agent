'use strict';

/**
 * 纯 Node 的 Electron 启动参数工具。
 *
 * 这里刻意不 require('electron')，也不创建子进程，方便离线单测：
 * - 判断 chrome-sandbox 是否已按 Chromium 要求配置（root + setuid 4755）；
 * - 构造 Electron 命令行参数，按需附加无沙箱或软件渲染降级开关。
 */

const fs = require('node:fs');

const SOFTWARE_RENDER_SWITCHES = ['disable-gpu', 'disable-gpu-compositing'];

function inspectChromeSandbox(sandboxPath, statSyncImpl = fs.statSync) {
  try {
    const stat = statSyncImpl(sandboxPath);
    const mode = stat.mode & 0o7777;
    return {
      path: sandboxPath,
      exists: true,
      uid: stat.uid,
      mode,
      // Chromium 要求 chrome-sandbox 归 root 所有且带 setuid 位。
      configured: stat.uid === 0 && (mode & 0o4000) !== 0,
    };
  } catch {
    return {
      path: sandboxPath,
      exists: false,
      uid: null,
      mode: null,
      configured: false,
    };
  }
}

function sandboxIssue(sandbox) {
  if (!sandbox || !sandbox.exists) {
    return 'chrome-sandbox 不存在';
  }
  if (sandbox.uid !== 0) {
    return `chrome-sandbox 属主 uid=${sandbox.uid}，不是 root`;
  }
  if ((sandbox.mode & 0o4000) === 0) {
    return `chrome-sandbox 权限 ${sandbox.mode.toString(8)}，缺少 setuid 位（应为 4755）`;
  }
  return null;
}

function needsSandboxFallback(sandbox) {
  return sandboxIssue(sandbox) !== null;
}

function hasSwitch(args, name) {
  return args.some((arg) => arg === `--${name}` || arg.startsWith(`--${name}=`));
}

/**
 * 把 Electron 自身的开关放在应用路径之前，再把调用方参数原样放在后面。
 * 调用方已显式传入 --no-sandbox 时不再重复添加，避免命令行走样。
 */
function buildElectronArgs(options) {
  const {
    appPath,
    userArgs = [],
    sandbox = { exists: false },
    softwareRendering = false,
    platform = process.platform,
  } = options;

  const switches = [];

  if (platform === 'linux' && needsSandboxFallback(sandbox) && !hasSwitch(userArgs, 'no-sandbox')) {
    switches.push('--no-sandbox', '--disable-setuid-sandbox');
  }

  if (softwareRendering) {
    for (const name of SOFTWARE_RENDER_SWITCHES) {
      if (!hasSwitch(userArgs, name)) {
        switches.push(`--${name}`);
      }
    }
  }

  return [...switches, appPath, ...userArgs];
}

/**
 * 首次启动失败时是否需要改用软件渲染再试一次。
 * 用户正常退出（code 0、无信号）不重试。
 */
function shouldRetryWithSoftware(result, options = {}) {
  const { softwareRendering = false, disabled = false } = options;
  if (disabled || softwareRendering) {
    return false;
  }

  const { code, signal } = result ?? {};
  if (signal) {
    // 用户主动结束（SIGINT / SIGTERM）不应触发重试。
    if (signal === 'SIGINT' || signal === 'SIGTERM') {
      return false;
    }
    // SIGTRAP 是 chrome-sandbox / GPU 初始化失败时常见的信号。
    return true;
  }

  if (code === 0 || code === null || code === undefined) {
    return false;
  }

  // 非 0 退出即视为启动失败；日志里的 GPU / 沙箱线索由启动器打印出来便于排查。
  return true;
}

function softwareRenderEnv(env) {
  return {
    ...env,
    LIBGL_ALWAYS_SOFTWARE: '1',
  };
}

module.exports = {
  SOFTWARE_RENDER_SWITCHES,
  inspectChromeSandbox,
  sandboxIssue,
  needsSandboxFallback,
  hasSwitch,
  buildElectronArgs,
  shouldRetryWithSoftware,
  softwareRenderEnv,
};
