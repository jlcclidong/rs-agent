'use strict';

const fs = require('node:fs');
const path = require('node:path');
const { randomUUID } = require('node:crypto');
const { app, BrowserWindow, Menu, dialog, ipcMain } = require('electron');
const { createSidecar } = require('./sidecar');
const { postJson } = require('./sidecar-client');
const { STATES, DEFAULT_STATE } = require('../renderer/states');

const INDEX_HTML = path.join(__dirname, '..', 'renderer', 'index.html');
const PRELOAD_JS = path.join(__dirname, 'preload.js');
const SMOKE_TEST = process.argv.includes('--smoke-test');
const OPEN_PROBE_PATH = readArgValue('--open-probe');
const SIDECAR_READY_TIMEOUT_MS = 8000;
const PREVIEW_TIMEOUT_MS = 30000;
// 每次应用启动使用一个新会话目录，打开文件时再在其下建唯一 results_dir。
const SESSION_ID = `${Date.now()}-${randomUUID().slice(0, 8)}`;

let mainWindow = null;
let sidecar = null;
let smokeTimer = null;
let openCounter = 0;
let probeRunning = false;

function readArgValue(prefix) {
  const inline = process.argv.find((arg) => arg.startsWith(`${prefix}=`));
  if (inline) {
    return inline.slice(prefix.length + 1);
  }
  const index = process.argv.indexOf(prefix);
  if (index >= 0) {
    return process.argv[index + 1] || '';
  }
  return '';
}

function resolvePython() {
  if (process.env.RS_AGENT_PYTHON) {
    return process.env.RS_AGENT_PYTHON;
  }
  const candidates = [
    path.resolve(__dirname, '..', '..', '.venv', 'bin', 'python'),
    '/usr/bin/python3',
    '/usr/local/bin/python3',
  ];
  for (const candidate of candidates) {
    try {
      if (fs.existsSync(candidate)) {
        return candidate;
      }
    } catch {
      // 忽略不可访问的路径，继续找下一个。
    }
  }
  return 'python3';
}

function readInitialState() {
  const envState = process.env.RS_AGENT_SHELL_STATE;
  if (STATES.includes(envState)) {
    return envState;
  }
  const inline = process.argv.find((arg) => arg.startsWith('--state='));
  if (inline) {
    const value = inline.slice('--state='.length);
    if (STATES.includes(value)) {
      return value;
    }
  }
  const index = process.argv.indexOf('--state');
  if (index >= 0) {
    const value = process.argv[index + 1];
    if (STATES.includes(value)) {
      return value;
    }
  }
  return DEFAULT_STATE;
}

function broadcastSidecarStatus(status) {
  if (mainWindow && !mainWindow.isDestroyed()) {
    mainWindow.webContents.send('sidecar:status', status);
  }
}

function broadcastSceneOpened(payload) {
  if (mainWindow && !mainWindow.isDestroyed()) {
    mainWindow.webContents.send('scene:opened', payload);
  }
}

function broadcastSceneOpenFailed(payload) {
  if (mainWindow && !mainWindow.isDestroyed()) {
    mainWindow.webContents.send('scene:open-failed', payload);
  }
}

function waitForSidecarReady(timeoutMs = SIDECAR_READY_TIMEOUT_MS) {
  if (!sidecar) {
    return Promise.reject(new Error('本地计算服务不可用'));
  }
  const current = sidecar.getStatus();
  if (current?.state === 'ready' && current.port) {
    return Promise.resolve(current);
  }
  return new Promise((resolve, reject) => {
    let timer = null;
    const off = sidecar.onStatusChange((status) => {
      if (status.state === 'ready' && status.port) {
        if (timer) {
          clearTimeout(timer);
        }
        off();
        resolve(status);
      } else if (status.state === 'failed' || status.state === 'stopped') {
        if (timer) {
          clearTimeout(timer);
        }
        off();
        reject(new Error(status.detail || '本地计算服务未就绪'));
      }
    });
    timer = setTimeout(() => {
      off();
      reject(new Error('等待本地计算服务就绪超时'));
    }, timeoutMs);
    timer.unref?.();
    sidecar.start();
  });
}

function createResultsDir() {
  openCounter += 1;
  const directory = path.join(
    app.getPath('userData'),
    'previews',
    SESSION_ID,
    `open-${openCounter}-${Date.now()}`,
  );
  fs.mkdirSync(directory, { recursive: true });
  return directory;
}

function describeFailure(error) {
  const message = error instanceof Error ? error.message : String(error);
  return message || '打开影像失败';
}

/**
 * 打开真实栅格的唯一路径：先 /scene/open 检查可读性，再 /preview 生成新预览。
 *
 * 这里显式传入本次打开专用的 results_dir，且只请求预览、不调用
 * /index/compute，也不发送 roles_confirmed。
 */
async function openRasterPath(inputPath) {
  const raw = typeof inputPath === 'string' ? inputPath.trim() : '';
  if (!raw || !path.isAbsolute(raw)) {
    throw new Error('打开影像需要绝对路径');
  }
  const absolute = path.resolve(raw);
  let stat = null;
  try {
    stat = fs.statSync(absolute);
  } catch {
    throw new Error(`文件不存在或不可访问：${absolute}`);
  }
  if (!stat.isFile()) {
    throw new Error(`不是普通文件：${absolute}`);
  }

  const ready = await waitForSidecarReady();
  const sceneResponse = await postJson(ready.port, '/scene/open', { path: absolute });
  if (!sceneResponse.body?.ok) {
    throw new Error(sceneResponse.body?.message || '打开影像失败');
  }

  const resultsDir = createResultsDir();
  const previewResponse = await postJson(
    ready.port,
    '/preview',
    {
      source_path: absolute,
      results_dir: resultsDir,
      png: true,
    },
    { timeout: PREVIEW_TIMEOUT_MS },
  );
  if (!previewResponse.body?.ok) {
    throw new Error(previewResponse.body?.message || '生成预览失败');
  }

  const preview = previewResponse.body;
  const pngPath = preview.preview_png_path;
  if (!pngPath || !fs.existsSync(pngPath)) {
    throw new Error('本地计算服务未返回可显示的预览 PNG');
  }
  const dataUrl = `data:image/png;base64,${fs.readFileSync(pngPath).toString('base64')}`;
  return {
    ok: true,
    sourcePath: absolute,
    fileName: path.basename(absolute),
    resultsDir,
    scene: sceneResponse.body.scene ?? null,
    preview: {
      previewPath: preview.preview_path,
      previewPngPath: pngPath,
      sourceWidth: preview.source_width,
      sourceHeight: preview.source_height,
      width: preview.width,
      height: preview.height,
      bands: preview.bands,
      mode: preview.mode,
      percentiles: preview.percentiles,
      stretchLimits: preview.stretch_limits,
    },
    previewDataUrl: dataUrl,
  };
}

async function handleOpenRaster(inputPath) {
  const sourcePath = typeof inputPath === 'string' ? inputPath : '';
  try {
    const result = await openRasterPath(inputPath);
    broadcastSceneOpened(result);
    return result;
  } catch (error) {
    const failure = {
      ok: false,
      canceled: false,
      sourcePath,
      message: describeFailure(error),
    };
    broadcastSceneOpenFailed(failure);
    return failure;
  }
}

function registerIpc() {
  ipcMain.handle('window:minimize', () => {
    mainWindow?.minimize();
    return true;
  });
  ipcMain.handle('window:toggle-maximize', () => {
    if (!mainWindow) {
      return false;
    }
    if (mainWindow.isMaximized()) {
      mainWindow.unmaximize();
    } else {
      mainWindow.maximize();
    }
    return mainWindow.isMaximized();
  });
  ipcMain.handle('window:is-maximized', () => Boolean(mainWindow?.isMaximized()));
  ipcMain.handle('window:close', () => {
    mainWindow?.close();
    return true;
  });
  ipcMain.handle('app:quit', () => {
    app.quit();
    return true;
  });
  ipcMain.handle('app:info', () => ({
    name: 'rs-agent',
    product: 'rs-agent 桌面壳（实验）',
    electron: process.versions.electron,
    chrome: process.versions.chrome,
    node: process.versions.node,
    platform: process.platform,
    python: resolvePython(),
    sidecar: sidecar?.getStatus() ?? null,
    state: readInitialState(),
  }));
  ipcMain.handle('sidecar:status', () => sidecar?.getStatus() ?? null);
  // 测试钩子：跳过系统对话框，直接走与菜单相同的 /scene/open + /preview 路径。
  ipcMain.handle('scene:open-raster', (_event, absolutePath) => handleOpenRaster(absolutePath));
  ipcMain.handle('scene:open-dialog', async () => {
    const options = {
      title: '打开影像',
      properties: ['openFile'],
      filters: [
        { name: '栅格影像', extensions: ['tif', 'tiff', 'vrt', 'img'] },
        { name: '所有文件', extensions: ['*'] },
      ],
    };
    const result = mainWindow
      ? await dialog.showOpenDialog(mainWindow, options)
      : await dialog.showOpenDialog(options);
    if (result.canceled || !result.filePaths?.length) {
      return { ok: false, canceled: true };
    }
    return handleOpenRaster(result.filePaths[0]);
  });
}

/**
 * 隐藏窗口验收钩子：通过 preload 暴露的 rsAgent.openRaster() 打开指定路径，
 * 等画布更新后把结果与 DOM 状态打印成一行 OPEN_RESULT。不向 DISPLAY 发送键鼠。
 */
async function runOpenProbe() {
  if (probeRunning || !mainWindow || mainWindow.isDestroyed()) {
    return;
  }
  probeRunning = true;
  let result = null;
  try {
    result = await mainWindow.webContents.executeJavaScript(
      `(async () => {
        const value = await window.rsAgent.openRaster(${JSON.stringify(OPEN_PROBE_PATH)});
        return {
          ok: value?.ok === true,
          canceled: value?.canceled === true,
          sourcePath: value?.sourcePath,
          fileName: value?.fileName,
          resultsDir: value?.resultsDir,
          previewPath: value?.preview?.previewPath,
          previewPngPath: value?.preview?.previewPngPath,
          message: value?.message,
          error: value?.error,
          previewDataUrlPrefix: String(value?.previewDataUrl || '').slice(0, 30),
        };
      })()`,
    );
  } catch (error) {
    result = { ok: false, message: describeFailure(error) };
  }

  // 等一帧让 scene:opened / scene:open-failed 广播先被渲染进程消化。
  await new Promise((resolve) => setTimeout(resolve, 400));
  let dom = null;
  try {
    dom = await mainWindow.webContents.executeJavaScript(
      `(() => {
        const src = document.getElementById('scenePlan')?.getAttribute('src') || '';
        const layerName = document.getElementById('sourceLayerName');
        const failure = document.getElementById('openFailure');
        const isVisible = (node) => Boolean(node)
          && !node.hidden
          && !node.closest('[hidden]')
          && getComputedStyle(node).display !== 'none';
        return {
          bodyOpenState: document.body.dataset.openState || '',
          sceneSrcKind: src.startsWith('data:image/') ? 'data-url'
            : /assets\\/(scene-truecolor|scene-ndvi)\\.png/.test(src) ? 'sample' : 'other',
          sceneSrcLength: src.length,
          sourcePaneVisible: isVisible(document.getElementById('sourcePane')),
          failureVisible: isVisible(failure),
          failureText: document.getElementById('openFailureText')?.textContent || '',
          layerName: layerName?.textContent || '',
          layerThumbKind: (document.getElementById('sourceLayerThumb')?.getAttribute('src') || '')
            .startsWith('data:image/') ? 'data-url' : 'other',
          homeTitle: document.getElementById('homeTitle')?.textContent || '',
          composerPlaceholder: document.getElementById('composerInput')?.placeholder || '',
          resultPaneVisible: isVisible(document.getElementById('sceneResult')?.closest('.pane')),
          planCardVisible: isVisible(document.querySelector('[data-states~="planlike"][data-index="ndvi"]')),
        };
      })()`,
    );
  } catch (error) {
    dom = { error: describeFailure(error) };
  }

  console.log(`OPEN_RESULT ${JSON.stringify({ result, dom })}`);
  app.quit();
}

function createWindow() {
  const initialState = readInitialState();
  mainWindow = new BrowserWindow({
    width: 1480,
    height: 900,
    minWidth: 1180,
    minHeight: 700,
    show: false,
    frame: false,
    backgroundColor: '#E5DFD3',
    title: 'rs-agent',
    webPreferences: {
      preload: PRELOAD_JS,
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      spellcheck: false,
    },
  });

  mainWindow.loadFile(INDEX_HTML, { query: { state: initialState } });

  mainWindow.once('ready-to-show', () => {
    if (SMOKE_TEST) {
      console.log('[smoke] 窗口已创建，立即退出（--smoke-test）。');
      app.quit();
      return;
    }
    if (OPEN_PROBE_PATH) {
      // 验收钩子保持隐藏窗口，不向 DISPLAY 发送键鼠。
      return;
    }
    mainWindow?.show();
  });

  mainWindow.webContents.on('did-fail-load', () => {
    if (SMOKE_TEST) {
      console.error('[smoke] 页面加载失败，退出码 0 仅代表窗口进程已启动。');
      app.quit();
      return;
    }
    if (mainWindow && !mainWindow.isDestroyed()) {
      mainWindow.show();
    }
  });

  mainWindow.webContents.setWindowOpenHandler(() => ({ action: 'deny' }));

  mainWindow.webContents.on('did-finish-load', () => {
    broadcastSidecarStatus(
      sidecar?.getStatus() ?? {
        state: 'starting',
        ok: false,
        port: null,
        detail: '正在启动本地计算服务',
      },
    );
    sidecar?.start();
    if (OPEN_PROBE_PATH) {
      runOpenProbe();
    }
  });

  mainWindow.on('maximize', () => {
    mainWindow?.webContents.send('window:maximized', true);
  });
  mainWindow.on('unmaximize', () => {
    mainWindow?.webContents.send('window:maximized', false);
  });
  mainWindow.on('closed', () => {
    mainWindow = null;
  });
}

app.whenReady().then(() => {
  Menu.setApplicationMenu(null);
  if (!SMOKE_TEST) {
    sidecar = createSidecar({ pythonPath: resolvePython() });
    sidecar.onStatusChange((status) => {
      console.log(`[sidecar] ${status.state}: ${status.detail}`);
      broadcastSidecarStatus(status);
    });
  }
  registerIpc();
  createWindow();

  if (SMOKE_TEST) {
    // 正常情况下 ready-to-show 会立刻退出；这里只兜底，避免无显示环境挂住。
    smokeTimer = setTimeout(() => {
      console.error('[smoke] 等待窗口就绪超时，退出。');
      app.quit();
    }, 10000);
    smokeTimer.unref?.();
  }

  app.on('activate', () => {
    if (BrowserWindow.getAllWindows().length === 0) {
      createWindow();
    }
  });
});

app.on('before-quit', () => {
  if (smokeTimer) {
    clearTimeout(smokeTimer);
    smokeTimer = null;
  }
  sidecar?.stop();
});

app.on('window-all-closed', () => {
  if (process.platform !== 'darwin') {
    app.quit();
  }
});
