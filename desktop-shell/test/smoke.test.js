'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const net = require('node:net');
const path = require('node:path');
const readline = require('node:readline');
const { spawn, spawnSync } = require('node:child_process');
const { createSidecar, probeHealth } = require('../src/sidecar');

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
        // sidecar 可能先打印别的日志，忽略非 JSON 行。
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

function closedPort() {
  return new Promise((resolve, reject) => {
    const server = net.createServer();
    server.once('error', reject);
    server.listen(0, '127.0.0.1', () => {
      const { port } = server.address();
      server.close(() => resolve(port));
    });
  });
}

test('sidecar 健康检查端点可在无显示环境下访问', async (t) => {
  const proc = spawn(pythonPath(), [SIDECAR, '--host', '127.0.0.1', '--port', '0'], {
    stdio: ['ignore', 'pipe', 'pipe'],
  });
  t.after(() => {
    if (!proc.killed) {
      proc.kill('SIGTERM');
    }
  });

  const listening = await waitForListening(proc);
  assert.equal(listening.host, '127.0.0.1');
  assert.ok(listening.port > 0);

  const result = await probeHealth(listening.port, { timeout: 2000 });
  assert.equal(result.ok, true);
  assert.equal(result.payload.service, 'rs-agent-sidecar');
  assert.equal(result.payload.mode, 'static-smoke');
  assert.equal(result.payload.ok, true);
});

test('sidecar 管理器能启动、就绪并停止', async (t) => {
  const manager = createSidecar({
    pythonPath: pythonPath(),
    logger: { info() {}, warn() {} },
  });
  t.after(() => manager.stop());

  const ready = await new Promise((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error('等待 sidecar 就绪超时')), 9000);
    const off = manager.onStatusChange((status) => {
      if (status.state === 'ready') {
        clearTimeout(timer);
        off();
        resolve(status);
      } else if (status.state === 'failed') {
        clearTimeout(timer);
        off();
        reject(new Error(status.detail));
      }
    });
    manager.start();
  });

  assert.equal(ready.ok, true);
  assert.ok(ready.port > 0);
  assert.match(ready.detail, /已连接/);

  await manager.stop();
  assert.equal(manager.getStatus().state, 'stopped');
});

test('sidecar 启动失败不会抛出，也不会打崩调用方', async () => {
  const manager = createSidecar({
    spawnImpl: () => {
      throw new Error('模拟：找不到 Python');
    },
    logger: { info() {}, warn() {} },
  });
  assert.doesNotThrow(() => manager.start());
  const status = manager.getStatus();
  assert.equal(status.state, 'failed');
  assert.equal(status.ok, false);
  assert.match(status.detail, /静态预览/);
});

test('健康检查在服务未启动时返回失败而不是抛异常', async () => {
  const port = await closedPort();
  const result = await probeHealth(port, { timeout: 400 });
  assert.equal(result.ok, false);
  assert.ok(result.error);
});

test('主界面 HTML 同时包含 plan 与 result 两个状态的关键文案', () => {
  const html = fs.readFileSync(path.join(ROOT, 'renderer', 'index.html'), 'utf8');
  const required = [
    'rs-agent',
    '长春 · Sentinel-2 L2A',
    '文件',
    '编辑',
    '视图',
    '指数',
    '帮助',
    '长春植被情况',
    '净月潭水体范围',
    '秋季两期绿度对比',
    '伊通河岸带',
    '模型已就绪 · 本地计算',
    '看看植被情况',
    '按 NDVI 开算',
    '改用 SAVI',
    '调整波段',
    'NDVI = (NIR − Red) / (NIR + Red)',
    'NDVI',
    '(NIR − Red) / (NIR + Red)',
    '13,247,891',
    '95.8%',
    '−0.184',
    '0.863',
    '0.218',
    '0.146',
    '未做云掩膜',
    '这次用了什么',
    '查看图层',
    '与来源对比',
    '生成报告',
    'NDVI 是绿度代理，不能当作植被覆盖度百分比',
    'EPSG:32651 · 10 m · 4096 × 3472',
    '缩放 100%',
    '继续询问这景影像，或输入 @ 引用图层',
    '指数计算在本地完成，不上传影像',
    '真彩 · 源影像',
    'NDVI · 结果图层',
    'S2L2A_20260918_Changchun.tif',
    'NDVI_S2L2A_20260918_Changchun.tif',
    '拉伸 · 线性 2–98%',
  ];
  for (const text of required) {
    assert.ok(html.includes(text), `缺少关键文案：${text}`);
  }
  assert.equal(html.includes('平移'), false, '工具栏不应出现「平移」按钮');
  assert.ok(html.includes('state-plan'));
  assert.ok(html.includes('state-result'));
  assert.ok(html.includes('data-command="state-plan"'));
  assert.ok(html.includes('data-command="state-result"'));
});

test('温润留白色板、示意静帧与独立入口都已落地', () => {
  const css = fs.readFileSync(path.join(ROOT, 'renderer', 'styles.css'), 'utf8').toLowerCase();
  for (const color of [
    '#e4ded2',
    '#ede8de',
    '#f6f3ec',
    '#fffcf7',
    '#efeae1',
    '#e4ddd2',
    '#d5cec2',
    '#1c1a16',
    '#5c574f',
    '#8a847a',
    '#c45e3e',
    '#a44c32',
    '#ebe4d6',
    '#f4e6cf',
    '#7a5a20',
    '#c4584a',
    '#3f6b4a',
  ]) {
    assert.ok(css.includes(color), `色板缺少 ${color}`);
  }

  for (const name of [
    'scene-truecolor.png',
    'scene-ndvi.png',
    'overview-truecolor.png',
    'overview-ndvi.png',
    'ndvi-colorbar.png',
  ]) {
    const file = path.join(ROOT, 'renderer', 'assets', name);
    assert.ok(fs.existsSync(file), `缺少示意静帧 ${name}`);
    assert.ok(fs.statSync(file).size > 100, `示意静帧为空 ${name}`);
  }

  const html = fs.readFileSync(path.join(ROOT, 'renderer', 'index.html'), 'utf8');
  for (const name of [
    'scene-truecolor.png',
    'scene-ndvi.png',
    'overview-truecolor.png',
    'overview-ndvi.png',
    'ndvi-colorbar.png',
  ]) {
    assert.ok(html.includes(`assets/${name}`), `HTML 未引用 ${name}`);
  }
  assert.equal(html.includes('/home/li/tmp-rsagent-mockups'), false);
});

test('Electron 主进程、preload 与渲染脚本语法正确', () => {
  for (const file of ['src/main.js', 'src/preload.js', 'src/sidecar.js', 'renderer/app.js']) {
    const result = spawnSync(process.execPath, ['--check', path.join(ROOT, file)], {
      encoding: 'utf8',
    });
    assert.equal(result.status, 0, `${file} 语法错误：${result.stderr}`);
  }
});
