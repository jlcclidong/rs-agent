'use strict';

/**
 * 纯 Node 的模型配置启动加载工具。
 *
 * Electron 主进程在创建窗口前按优先级补充进程环境：
 * 进程环境 > 用户配置目录 model.env > 仓库根 .env（后者只补缺失）。
 * 这里只读值并写入 process.env，不把值打印到日志，也不向渲染进程返回密钥。
 * 保存由 sidecar 的 /config/model/save 完成，以便统一使用 Python env.py 语义。
 */

const fs = require('node:fs');
const path = require('node:path');

const PROXY_ENVIRONMENT_NAMES = [
  'HTTP_PROXY',
  'HTTPS_PROXY',
  'ALL_PROXY',
  'http_proxy',
  'https_proxy',
  'all_proxy',
];

function parseEnvText(text) {
  const values = {};
  for (const rawLine of String(text ?? '').split(/\r?\n/)) {
    let line = rawLine.trim();
    if (!line || line.startsWith('#')) {
      continue;
    }
    if (line.startsWith('export ')) {
      line = line.slice('export '.length).trimStart();
    }
    const equals = line.indexOf('=');
    if (equals <= 0) {
      continue;
    }
    const key = line.slice(0, equals).trim();
    if (!key || !/^[A-Za-z0-9_]+$/.test(key)) {
      continue;
    }
    let value = line.slice(equals + 1).trim();
    if (value.length >= 2 && value[0] === value[value.length - 1] && (value[0] === "'" || value[0] === '"')) {
      const quote = value[0];
      value = value.slice(1, -1);
      if (quote === '"') {
        value = value
          .replace(/\\n/g, '\n')
          .replace(/\\t/g, '\t')
          .replace(/\\"/g, '"')
          .replace(/\\\\/g, '\\');
      }
    } else {
      const comment = value.indexOf(' #');
      if (comment >= 0) {
        value = value.slice(0, comment).trim();
      }
    }
    values[key] = value;
  }
  return values;
}

function readEnvFile(filePath) {
  try {
    if (!filePath || !fs.statSync(filePath).isFile()) {
      return null;
    }
    return parseEnvText(fs.readFileSync(filePath, 'utf8'));
  } catch {
    return null;
  }
}

/** 只补充缺失键；已有键即使是空字符串也保持最高优先级。 */
function applyEnvFile(filePath, environ = process.env) {
  const values = readEnvFile(filePath);
  if (!values) {
    return false;
  }
  for (const [key, value] of Object.entries(values)) {
    if (!(key in environ)) {
      environ[key] = value;
    }
  }
  return true;
}

/**
 * 启动加载优先级：进程环境 > 用户配置 > 仓库 .env。
 *
 * 仓库文件先读成“默认值”，用户配置只补缺失；最后再把仓库默认值补到仍缺失的键，
 * 这样用户配置可以覆盖仓库 .env，而进程里已有的值始终最高。
 */
function loadStartupEnvironment(options = {}) {
  const environ = options.environ || process.env;
  const loaded = [];
  const projectValues = options.projectEnvPath
    ? readEnvFile(options.projectEnvPath)
    : null;
  if (projectValues) {
    loaded.push(options.projectEnvPath);
  }

  const userLoaded = Boolean(
    options.userEnvPath
    && options.userEnvPath !== options.projectEnvPath
    && applyEnvFile(options.userEnvPath, environ),
  );
  if (userLoaded) {
    loaded.push(options.userEnvPath);
  }

  if (projectValues) {
    for (const [key, value] of Object.entries(projectValues)) {
      if (!(key in environ)) {
        environ[key] = value;
      }
    }
  }
  return { loaded, summary: modelSummary(environ) };
}

function proxyEnabled(environ = process.env) {
  const value = String(environ.RSAGENT_USE_SYSTEM_PROXY || '').trim().toLowerCase();
  return ['1', 'true', 'yes', 'on'].includes(value);
}

/** 只含非敏感布尔状态，可以安全进入 app:info / 状态栏。 */
function modelSummary(environ = process.env) {
  const model = String(environ.MODEL || '').trim();
  return {
    configured: Boolean(model),
    modelIdentifierConfigured: Boolean(model),
    apiKeyConfigured: Boolean(String(environ.OPENAI_API_KEY || '').trim()),
    useSystemProxy: proxyEnabled(environ),
  };
}

/**
 * 对话框回填用：含模型标识和接口地址，但绝不返回密钥值。
 * 进程环境优先于用户配置文件。
 */
function readModelConfigValues(envPath, environ = process.env) {
  const fileValues = readEnvFile(envPath) || {};
  const value = (key) => (key in environ ? String(environ[key] || '') : String(fileValues[key] || ''));
  const model = value('MODEL').trim();
  const apiKey = value('OPENAI_API_KEY').trim();
  const useProxy = 'RSAGENT_USE_SYSTEM_PROXY' in environ
    ? proxyEnabled(environ)
    : ['1', 'true', 'yes', 'on'].includes(value('RSAGENT_USE_SYSTEM_PROXY').trim().toLowerCase());
  return {
    model,
    baseUrl: value('OPENAI_BASE_URL').trim(),
    configured: Boolean(model),
    modelIdentifierConfigured: Boolean(model),
    apiKeyConfigured: Boolean(apiKey),
    useSystemProxy: useProxy,
  };
}

function modelConfigPath(userData) {
  return path.join(userData, 'config', 'model.env');
}

function normalizeProxyUrl(url) {
  const text = String(url || '').trim();
  if (!text) {
    return text;
  }
  let parsed;
  try {
    parsed = new URL(text);
  } catch {
    return text;
  }
  if (!parsed.protocol.toLowerCase().startsWith('socks')) {
    return text;
  }
  // URL 对象不支持把 socks* 直接改成 http，手动替换 scheme，保留凭证、主机和端口。
  const colon = text.indexOf(':');
  return colon >= 0 ? `http:${text.slice(colon + 1)}` : text;
}

/**
 * 只提取当前进程里真实存在的代理变量，并把 socks* 规范化为 http。
 * 空对象表示无法可靠注入代理，调用方不得把它当作“已启用”。
 */
function proxyEnvironment(environ = process.env) {
  const values = {};
  for (const name of PROXY_ENVIRONMENT_NAMES) {
    const value = String(environ[name] || '').trim();
    if (value) {
      values[name] = normalizeProxyUrl(value);
    }
  }
  return values;
}

function safeConfigErrorMessage(error, environ = process.env) {
  let message = String(error?.message || error || '').trim() || '未知错误';
  for (const name of [
    'OPENAI_API_KEY',
    'ANTHROPIC_API_KEY',
    'GOOGLE_API_KEY',
    'AZURE_OPENAI_API_KEY',
  ]) {
    const value = String(environ[name] || '');
    if (value) {
      message = message.split(value).join('***');
    }
  }
  message = message
    .replace(/sk-[A-Za-z0-9_-]{6,}/g, '***')
    .replace(/(api[_-]?key|authorization|token)\s*[:=]\s*\S+/gi, '$1=***')
    .replace(/:\/\/[^/\s:@]+:[^/\s@]+@/g, '://***:***@');
  if (/socks|proxy.*scheme|unsupported proxy/i.test(message)) {
    return '代理地址协议不受支持。请关闭“使用系统代理”，或把代理地址改为 http:// 后重试。';
  }
  if (/[\u4e00-\u9fff]/.test(message)) {
    return message;
  }
  return '保存模型配置失败。请检查用户配置目录是否可写、接口地址与代理设置是否正确。';
}

module.exports = {
  PROXY_ENVIRONMENT_NAMES,
  parseEnvText,
  readEnvFile,
  applyEnvFile,
  loadStartupEnvironment,
  modelSummary,
  readModelConfigValues,
  modelConfigPath,
  proxyEnabled,
  proxyEnvironment,
  normalizeProxyUrl,
  safeConfigErrorMessage,
};
