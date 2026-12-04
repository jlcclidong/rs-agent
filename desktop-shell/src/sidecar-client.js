'use strict';

/**
 * sidecar 的极简 JSON HTTP 客户端。
 *
 * 刻意不依赖 Electron，方便在普通 Node 测试里直接对 sidecar 发请求；
 * 主进程只负责选择文件、准备 results_dir 和把结果转成可显示的数据。
 */

const http = require('node:http');

function postJson(port, pathname, payload, options = {}) {
  const host = options.host || '127.0.0.1';
  const timeout = options.timeout ?? 15000;
  const body = Buffer.from(JSON.stringify(payload ?? {}), 'utf8');

  return new Promise((resolve, reject) => {
    let settled = false;
    const finish = (callback, value) => {
      if (settled) {
        return;
      }
      settled = true;
      callback(value);
    };

    const req = http.request(
      {
        host,
        port,
        path: pathname,
        method: 'POST',
        timeout,
        headers: {
          Accept: 'application/json',
          'Content-Type': 'application/json; charset=utf-8',
          'Content-Length': body.length,
        },
      },
      (res) => {
        const chunks = [];
        res.on('data', (chunk) => chunks.push(chunk));
        res.on('end', () => {
          const text = Buffer.concat(chunks).toString('utf8');
          let parsed = null;
          try {
            parsed = text ? JSON.parse(text) : null;
          } catch {
            finish(reject, new Error(`sidecar 返回的不是 JSON（HTTP ${res.statusCode}）`));
            return;
          }
          finish(resolve, { statusCode: res.statusCode, body: parsed });
        });
      },
    );

    req.on('timeout', () => {
      req.destroy();
      finish(reject, new Error(`sidecar 请求超时：${pathname}`));
    });
    req.on('error', (err) => {
      finish(reject, new Error(`sidecar 请求失败：${err.message}`));
    });
    req.end(body);
  });
}

module.exports = { postJson };
