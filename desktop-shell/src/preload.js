'use strict';

const { contextBridge, ipcRenderer } = require('electron');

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
});
