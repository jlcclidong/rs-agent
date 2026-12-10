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
  // 模型配置：读取/保存都只经主进程，响应 DTO 不含密钥值。
  getModelConfig: () => ipcRenderer.invoke('model:get-config'),
  saveModelConfig: (payload) => ipcRenderer.invoke('model:save-config', payload || {}),
  getSidecarStatus: () => ipcRenderer.invoke('sidecar:status'),
  onSidecarStatus: (callback) => subscribe('sidecar:status', callback),
  onMaximized: (callback) => subscribe('window:maximized', callback),
  // 打开真实影像：菜单走系统对话框；openRaster 供拖放与隐藏窗测试跳过对话框。
  openRasterDialog: () => ipcRenderer.invoke('scene:open-dialog'),
  openRaster: (absolutePath) => ipcRenderer.invoke('scene:open-raster', absolutePath),
  // 文件夹点选只预览：走独立的 IPC，不改主进程的开算来源。
  previewRaster: (absolutePath) => ipcRenderer.invoke('scene:preview-raster', absolutePath),
  // 方案卡确认后由渲染进程调用；主进程会再次检查影像已打开和 confirmed 标记。
  computeIndex: (request) => ipcRenderer.invoke('index:compute', request),
  // 高分耕地提取：另一条确认入口，走仓库内 HRCFR 算法包，不伪装成指数。
  computeHrcfr: (request) => ipcRenderer.invoke('hrcfr:compute', request),
  // 工作区 / 任务 / 对话：主进程只转发 sidecar DTO，任务落盘由 Python 完成。
  getWorkspaceRoot: () => ipcRenderer.invoke('workspace:root'),
  listWorkspace: (options) => ipcRenderer.invoke('workspace:list', options || {}),
  getRecentTasks: () => ipcRenderer.invoke('workspace:recent'),
  createTask: (name, options) => ipcRenderer.invoke('task:create', { name, ...(options || {}) }),
  createTaskDialog: () => ipcRenderer.invoke('task:create-dialog'),
  createTaskInFolder: (folderPath, options) =>
    ipcRenderer.invoke('task:create-in-folder', { folderPath, ...(options || {}) }),
  openTask: (taskRoot) => ipcRenderer.invoke('task:open', taskRoot),
  // 删除任务：用户自选文件夹只取消登记，应用自建工作区目录才整目录删除，均由主进程/sidecar 校验。
  deleteTask: (taskRoot) => ipcRenderer.invoke('task:delete', taskRoot),
  // 用系统文件管理器打开真实任务目录；路径只由主进程校验后交给 shell.openPath。
  openTaskFolder: (taskRoot) => ipcRenderer.invoke('task:open-folder', taskRoot),
  openTaskDialog: () => ipcRenderer.invoke('task:open-dialog'),
  importFolder: (folderPath, options) =>
    ipcRenderer.invoke('task:import-folder', { folderPath, ...(options || {}) }),
  importFolderDialog: () => ipcRenderer.invoke('task:import-folder-dialog'),
  createConversation: (taskRoot, title) =>
    ipcRenderer.invoke('conversation:create', { taskRoot, title }),
  listConversations: (taskRoot) => ipcRenderer.invoke('conversation:list', taskRoot),
  getConversation: (taskRoot, conversationId) =>
    ipcRenderer.invoke('conversation:get', { taskRoot, conversationId }),
  deleteConversation: (taskRoot, conversationId) =>
    ipcRenderer.invoke('conversation:delete', { taskRoot, conversationId }),
  appendMessage: (taskRoot, conversationId, role, content) =>
    ipcRenderer.invoke('conversation:append', { taskRoot, conversationId, role, content }),
  // 方案卡 / 结果卡快照整体写回会话 JSON；只传路径与统计摘要。
  // writeGeneration 随直接落盘单调递增，sidecar 用它拒绝更晚到达的旧写。
  setConversationCards: (taskRoot, conversationId, cards, writeGeneration) =>
    ipcRenderer.invoke('conversation:set-cards', {
      taskRoot,
      conversationId,
      cards,
      writeGeneration,
    }),
  // 整窗重启后把已落盘的预览 PNG 读回 dataURL，恢复结果画布与来源快照。
  readPreviewImage: (imagePath) => ipcRenderer.invoke('preview:read-image', imagePath),
  // 对话真发：主进程只转发 sidecar /agent/chat，渲染进程不直接发模型 HTTP。
  sendChat: (request) => ipcRenderer.invoke('chat:send', request || {}),
  // @ 选中任务文件后，只读读取文件头，用于方案卡展示来源与波段。
  inspectRaster: (absolutePath) => ipcRenderer.invoke('scene:inspect', absolutePath),
  listTaskLayers: (taskRoot) => ipcRenderer.invoke('layer:list', { taskRoot }),
  registerLayer: (taskRoot, path, options) =>
    ipcRenderer.invoke('layer:register', { taskRoot, path, ...(options || {}) }),
  getPathForFile: (file) => webUtils.getPathForFile(file),
  onSceneOpened: (callback) => subscribe('scene:opened', callback),
  onSceneOpenFailed: (callback) => subscribe('scene:open-failed', callback),
  onSceneCleared: (callback) => subscribe('scene:cleared', callback),
});
