'use strict';

const { contextBridge, ipcRenderer, webUtils } = require('electron');

function subscribe(channel, callback) {
  const listener = (_event, payload) => callback(payload);
  ipcRenderer.on(channel, listener);
  return () => ipcRenderer.removeListener(channel, listener);
}

contextBridge.exposeInMainWorld('rsAgent', {
  minimize: () => ipcRenderer.invoke('window:minimize'),
  toggleMaximize: () => ipcRenderer.invoke('window:toggle-maximize'),
  isMaximized: () => ipcRenderer.invoke('window:is-maximized'),
  close: () => ipcRenderer.invoke('window:close'),
  quit: () => ipcRenderer.invoke('app:quit'),
  getInfo: () => ipcRenderer.invoke('app:info'),
  getSidecarStatus: () => ipcRenderer.invoke('sidecar:status'),
  onSidecarStatus: (callback) => subscribe('sidecar:status', callback),
  onMaximized: (callback) => subscribe('window:maximized', callback),
  // 打开真实影像：菜单走系统对话框；openRaster 供拖放与隐藏窗测试跳过对话框。
  openRasterDialog: () => ipcRenderer.invoke('scene:open-dialog'),
  openRaster: (absolutePath) => ipcRenderer.invoke('scene:open-raster', absolutePath),
  // 方案卡确认后由渲染进程调用；主进程会再次检查影像已打开和 confirmed 标记。
  computeIndex: (request) => ipcRenderer.invoke('index:compute', request),
  getPathForFile: (file) => webUtils.getPathForFile(file),
  onSceneOpened: (callback) => subscribe('scene:opened', callback),
  onSceneOpenFailed: (callback) => subscribe('scene:open-failed', callback),
});
