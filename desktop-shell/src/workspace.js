'use strict';

/**
 * 工作区根的纯 Node 计算，刻意不依赖 Electron，便于离线测试。
 *
 * Qt `MainWindow.default_workspace_root()` 在 organizationName 与
 * applicationName 都是 `rs-agent` 时使用
 * `$XDG_DATA_HOME/rs-agent/rs-agent/workspace`。Electron 的
 * `app.getPath('userData')`（通常是 `~/.config/rs-agent-desktop-shell`）
 * 不是任务目录，不能拿来代替。测试可用 RS_AGENT_WORKSPACE_ROOT 覆盖。
 */

const os = require('node:os');
const path = require('node:path');

function expandUser(value, home) {
  const text = String(value || '').trim();
  if (!text) {
    return '';
  }
  if (text === '~') {
    return home;
  }
  if (text.startsWith('~/') || text.startsWith('~\\')) {
    return path.join(home, text.slice(2));
  }
  return text;
}

function defaultWorkspaceRoot(env = process.env, home = os.homedir()) {
  const override = expandUser(env.RS_AGENT_WORKSPACE_ROOT, home);
  if (override) {
    return path.resolve(override);
  }
  const xdg = expandUser(env.XDG_DATA_HOME, home);
  const base = xdg && path.isAbsolute(xdg)
    ? xdg
    : path.join(home, '.local', 'share');
  return path.resolve(base, 'rs-agent', 'rs-agent', 'workspace');
}

module.exports = { defaultWorkspaceRoot, expandUser };
