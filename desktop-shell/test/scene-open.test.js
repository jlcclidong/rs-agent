'use strict';

/**
 * /scene/open 与 /preview 的纯 Node 端到端测试。
 *
 * 不打开 Electron 窗口：验证主进程将要使用的 sidecar-client 请求字段
 * （绝对路径、显式 results_dir、布尔 png）以及出错时的明确错误码。
 */

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const readline = require('node:readline');
const { spawn } = require('node:child_process');
const { postJson } = require('../src/sidecar-client');
const { createFixtureGeoTiff, pythonPath } = require('./fixture-raster');

const ROOT = path.resolve(__dirname, '..');
const SIDECAR = path.join(ROOT, 'sidecar', 'server.py');

function waitForListening(proc, timeoutMs = 8000) {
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
          resolve(message.port);
        }
      } catch {
        // 忽略非握手日志。
      }
    });
    proc.once('error', (err) => {
      if (!settled) {
        settled = true;
        clearTimeout(timer);
        reject(err);
      }
    });
    proc.once('exit', (code) => {
      if (!settled) {
        settled = true;
        clearTimeout(timer);
        reject(new Error(`sidecar 提前退出：${code}`));
      }
    });
  });
}

test('sidecar 预览：先打开真实栅格再显式 results_dir 生成可显示 PNG', { timeout: 60000 }, async (t) => {
  const work = fs.mkdtempSync(path.join(os.tmpdir(), 'rs-agent-scene-open-'));
  t.after(() => fs.rmSync(work, { recursive: true, force: true }));
  const scene = createFixtureGeoTiff(path.join(work, 'fixture-真实.tif'));

  const proc = spawn(pythonPath(), [SIDECAR, '--host', '127.0.0.1', '--port', '0'], {
    stdio: ['ignore', 'pipe', 'pipe'],
  });
  t.after(() => {
    if (!proc.killed) {
      proc.kill('SIGTERM');
    }
  });
  const port = await waitForListening(proc);

  const opened = await postJson(port, '/scene/open', { path: scene });
  assert.equal(opened.statusCode, 200);
  assert.equal(opened.body.ok, true);
  assert.equal(opened.body.scene.path, scene);
  assert.deepEqual(opened.body.scene.available_indices, []);
  assert.equal(opened.body.scene.files[0].metadata.band_count, 3);

  const resultsDir = path.join(work, 'results', 'open-1');
  const preview = await postJson(port, '/preview', {
    source_path: scene,
    results_dir: resultsDir,
    png: true,
  });
  assert.equal(preview.statusCode, 200, JSON.stringify(preview.body));
  assert.equal(preview.body.ok, true);
  assert.equal(preview.body.source_path, scene);
  assert.equal(path.dirname(preview.body.preview_path), resultsDir);
  assert.equal(path.dirname(preview.body.preview_png_path), resultsDir);
  assert.notEqual(path.resolve(preview.body.preview_path), path.resolve(scene));
  assert.notEqual(path.resolve(preview.body.preview_png_path), path.resolve(scene));
  assert.ok(fs.existsSync(preview.body.preview_path), '预览 GeoTIFF 应存在');
  const png = fs.readFileSync(preview.body.preview_png_path);
  assert.deepEqual([...png.subarray(0, 8)], [0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);

  const failed = await postJson(port, '/scene/open', {
    path: path.join(work, '不存在.tif'),
  });
  assert.equal(failed.statusCode, 400);
  assert.equal(failed.body.ok, false);
  assert.equal(failed.body.error, 'raster_unreadable');
  assert.match(failed.body.message, /无法读取栅格/);
});
