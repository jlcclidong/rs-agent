'use strict';

const fs = require('node:fs');
const path = require('node:path');
const { app, BrowserWindow, Menu, ipcMain } = require('electron');
const { createSidecar } = require('./sidecar');

const INDEX_HTML = path.join(__dirname, '..', 'renderer', 'index.html');
const PRELOAD_JS = path.join(__dirname, 'preload.js');

let mainWindow = null;
let sidecar = null;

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
  if (envState === 'plan' || envState === 'result') {
    return envState;
  }
  const inline = process.argv.find((arg) => arg.startsWith('--state='));
  if (inline) {
    const value = inline.slice('--state='.length);
    if (value === 'plan' || value === 'result') {
      return value;
    }
  }
  const index = process.argv.indexOf('--state');
  if (index >= 0) {
    const value = process.argv[index + 1];
    if (value === 'plan' || value === 'result') {
      return value;
    }
  }
  return 'plan';
}

function broadcastSidecarStatus(status) {
  if (mainWindow && !mainWindow.isDestroyed()) {
    mainWindow.webContents.send('sidecar:status', status);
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
    backgroundColor: '#E4DED2',
    title: 'rs-agent  长春 · Sentinel-2 L2A',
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
    mainWindow?.show();
  });

  mainWindow.webContents.on('did-fail-load', () => {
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
  sidecar = createSidecar({ pythonPath: resolvePython() });
  sidecar.onStatusChange((status) => {
    console.log(`[sidecar] ${status.state}: ${status.detail}`);
    broadcastSidecarStatus(status);
  });
  registerIpc();
  createWindow();

  app.on('activate', () => {
    if (BrowserWindow.getAllWindows().length === 0) {
      createWindow();
    }
  });
});

app.on('before-quit', () => {
  sidecar?.stop();
});

app.on('window-all-closed', () => {
  if (process.platform !== 'darwin') {
    app.quit();
  }
});
