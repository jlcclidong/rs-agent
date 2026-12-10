'use strict';

/**
 * 纯 Node 的 sidecar 管理模块。
 *
 * 这里刻意不 require('electron')，这样离线冒烟测试可以单独导入它，
 * 也可以在没有窗口的环境里验证健康检查与失败容错。
 */

const fs = require('node:fs');
const http = require('node:http');
const path = require('node:path');
const { spawn } = require('node:child_process');

const DEFAULT_SCRIPT = path.join(__dirname, '..', 'sidecar', 'server.py');
const VENV_PYTHON = path.resolve(__dirname, '..', '..', '.venv', 'bin', 'python');
// Windows 的虚拟环境解释器在 .venv\Scripts\python.exe，与 Linux 不同。
const WINDOWS_VENV_PYTHON = path.resolve(
  __dirname,
  '..',
  '..',
  '.venv',
  'Scripts',
  'python.exe',
);
const START_TIMEOUT_MS = 6000;
const HEALTH_ATTEMPTS = 24;

function defaultPythonPath() {
  if (process.env.RS_AGENT_PYTHON) {
    return process.env.RS_AGENT_PYTHON;
  }
  const candidates = process.platform === 'win32'
    ? [WINDOWS_VENV_PYTHON]
    : [VENV_PYTHON];
  for (const candidate of candidates) {
    try {
      if (fs.existsSync(candidate)) {
        return candidate;
      }
    } catch {
      // 忽略不可访问的路径，继续找下一个。
    }
  }
  // Windows 没有命中文档约定的 venv 时退回 PATH 里的 python；Linux 仍用 python3。
  return process.platform === 'win32' ? 'python' : 'python3';
}

function probeHealth(port, options = {}) {
  const timeout = options.timeout ?? 800;
  return new Promise((resolve) => {
    let settled = false;
    const done = (value) => {
      if (!settled) {
        settled = true;
        resolve(value);
      }
    };
    const req = http.get(
      {
        host: '127.0.0.1',
        port,
        path: '/health',
        timeout,
        headers: { Accept: 'application/json' },
      },
      (res) => {
        let body = '';
        res.setEncoding('utf8');
        res.on('data', (chunk) => {
          body += chunk;
        });
        res.on('end', () => {
          if (res.statusCode !== 200) {
            done({ ok: false, error: `HTTP ${res.statusCode}` });
            return;
          }
          try {
            const payload = JSON.parse(body);
            done({ ok: payload.ok === true, payload });
          } catch {
            done({ ok: false, error: '健康检查返回的不是 JSON' });
          }
        });
      },
    );
    req.on('timeout', () => {
      req.destroy();
      done({ ok: false, error: '健康检查超时' });
    });
    req.on('error', (err) => {
      done({ ok: false, error: err.code || err.message });
    });
  });
}

/**
 * 创建 sidecar 管理器。start() 永不抛异常；启动失败只会进入 failed 状态，
 * 让渲染进程继续展示静态界面。
 */
function createSidecar(options = {}) {
  const spawnImpl = options.spawnImpl || spawn;
  const probe = options.probe || probeHealth;
  const logger = options.logger || console;
  const pythonPath = options.pythonPath || defaultPythonPath();
  const scriptPath = options.scriptPath || DEFAULT_SCRIPT;

  let child = null;
  let stopRequested = false;
  let startTimer = null;
  let status = {
    state: 'idle',
    ok: false,
    port: null,
    detail: '本地计算服务尚未启动',
  };
  const listeners = new Set();

  function snapshot() {
    return { ...status };
  }

  function emit(patch) {
    status = { ...status, ...patch };
    const value = snapshot();
    for (const listener of listeners) {
      try {
        listener(value);
      } catch (err) {
        logger.warn?.('[sidecar] 状态监听器异常：' + err.message);
      }
    }
    return value;
  }

  function onStatusChange(listener) {
    listeners.add(listener);
    return () => listeners.delete(listener);
  }

  function fail(detail) {
    emit({ state: 'failed', ok: false, port: null, detail });
  }

  function pollHealth(proc, port, attempt) {
    if (child !== proc) {
      return;
    }
    probe(port)
      .then((result) => {
        if (child !== proc) {
          return;
        }
        if (result.ok) {
          emit({
            state: 'ready',
            ok: true,
            port,
            detail: `本地计算服务已连接（端口 ${port}）`,
          });
          return;
        }
        if (attempt >= HEALTH_ATTEMPTS) {
          fail('本地计算服务健康检查超时，界面继续以静态预览运行');
          return;
        }
        const timer = setTimeout(() => pollHealth(proc, port, attempt + 1), 180);
        timer.unref?.();
      })
      .catch(() => {
        if (child === proc && attempt < HEALTH_ATTEMPTS) {
          const timer = setTimeout(() => pollHealth(proc, port, attempt + 1), 180);
          timer.unref?.();
        } else if (child === proc) {
          fail('本地计算服务健康检查失败，界面继续以静态预览运行');
        }
      });
  }

  function handleStdoutLine(proc, line) {
    if (child !== proc || !line.trim()) {
      return;
    }
    let message;
    try {
      message = JSON.parse(line);
    } catch {
      return;
    }
    if (message.event === 'listening' && Number.isInteger(message.port)) {
      if (startTimer) {
        clearTimeout(startTimer);
        startTimer = null;
      }
      emit({ state: 'starting', ok: false, port: message.port, detail: '正在检查本地计算服务' });
      pollHealth(proc, message.port, 0);
    }
  }

  function start() {
    if (child) {
      return snapshot();
    }
    stopRequested = false;
    emit({ state: 'starting', ok: false, port: null, detail: '正在启动本地计算服务' });

    let proc;
    const spawnOptions = { stdio: ['ignore', 'pipe', 'pipe'] };
    if (options.env && typeof options.env === 'object') {
      // 主进程显式传入已规范化的代理环境，确保 sidecar 与请求侧看到同一份值。
      spawnOptions.env = options.env;
    }
    try {
      proc = spawnImpl(
        pythonPath,
        [scriptPath, '--host', '127.0.0.1', '--port', '0'],
        spawnOptions,
      );
    } catch (err) {
      fail(`本地计算服务启动失败：${err.message}；界面继续以静态预览运行`);
      return snapshot();
    }

    child = proc;
    let buffer = '';
    let gotPort = false;

    proc.stdout?.setEncoding?.('utf8');
    proc.stdout?.on?.('data', (chunk) => {
      buffer += chunk;
      const lines = buffer.split(/\r?\n/);
      buffer = lines.pop() ?? '';
      for (const line of lines) {
        if (line.includes('"listening"')) {
          gotPort = true;
        }
        handleStdoutLine(proc, line);
      }
    });
    proc.stderr?.setEncoding?.('utf8');
    proc.stderr?.on?.('data', (chunk) => {
      const text = String(chunk).trim();
      if (text) {
        logger.info?.('[sidecar] ' + text);
      }
    });

    proc.on?.('error', (err) => {
      if (startTimer) {
        clearTimeout(startTimer);
        startTimer = null;
      }
      if (child === proc) {
        child = null;
      }
      fail(`本地计算服务启动失败：${err.message}；界面继续以静态预览运行`);
    });

    proc.on?.('exit', (code, signal) => {
      if (startTimer) {
        clearTimeout(startTimer);
        startTimer = null;
      }
      if (child === proc) {
        child = null;
      }
      if (stopRequested) {
        emit({ state: 'stopped', ok: false, port: null, detail: '本地计算服务已停止' });
        return;
      }
      fail(
        `本地计算服务已退出（${signal || `code ${code}`}）；界面继续以静态预览运行`,
      );
    });

    startTimer = setTimeout(() => {
      startTimer = null;
      if (child === proc && !gotPort) {
        fail('本地计算服务启动超时，界面继续以静态预览运行');
      }
    }, START_TIMEOUT_MS);
    startTimer.unref?.();

    return snapshot();
  }

  function stop() {
    stopRequested = true;
    if (startTimer) {
      clearTimeout(startTimer);
      startTimer = null;
    }
    const proc = child;
    if (!proc) {
      emit({ state: 'stopped', ok: false, port: null, detail: '本地计算服务未运行' });
      return Promise.resolve(snapshot());
    }
    child = null;
    try {
      proc.kill('SIGTERM');
    } catch {
      // 进程可能已经退出，忽略。
    }
    emit({ state: 'stopped', ok: false, port: null, detail: '本地计算服务已停止' });
    return Promise.resolve(snapshot());
  }

  return {
    start,
    stop,
    getStatus: snapshot,
    onStatusChange,
    get pythonPath() {
      return pythonPath;
    },
  };
}

module.exports = { createSidecar, probeHealth };
