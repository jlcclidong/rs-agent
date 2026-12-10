'use strict';

const fs = require('node:fs');
const path = require('node:path');
const { randomUUID } = require('node:crypto');
const { app, BrowserWindow, Menu, dialog, ipcMain, shell } = require('electron');
const { createSidecar } = require('./sidecar');
const { postJson } = require('./sidecar-client');
const { defaultWorkspaceRoot } = require('./workspace');
const {
  loadStartupEnvironment,
  modelSummary,
  proxyEnvironment,
  readModelConfigValues,
  modelConfigPath: modelConfigPathForUserData,
  safeConfigErrorMessage,
} = require('./model-config');
const { STATES, DEFAULT_STATE } = require('../renderer/states');
const { resultPreviewRamp, resultPreviewRampRange } = require('./result-preview-ramp');

const INDEX_HTML = path.join(__dirname, '..', 'renderer', 'index.html');
const PRELOAD_JS = path.join(__dirname, 'preload.js');
const SMOKE_TEST = process.argv.includes('--smoke-test');
const OPEN_PROBE_PATH = readArgValue('--open-probe');
const WORKSPACE_PROBE_PATH = readArgValue('--workspace-probe');
// 隐藏窗探针可临时给 inspect / chat / compute 加延迟，用于观察对话里的「工作中」。
const probeDelays = { inspect: 0, chat: 0, compute: 0, layers: 0 };
const SIDECAR_READY_TIMEOUT_MS = 8000;
const PREVIEW_TIMEOUT_MS = 30000;
// 放大核对画布时 1024 像素快视图会明显发糊；2048 只按目标尺寸读取，不整幅入内存。
const PREVIEW_MAX_SIZE = 2048;
const INDEX_TIMEOUT_MS = 120000;
// 高分耕地提取在 CPU 上跑 HRNet-OCR，1024 切片允许更长等待；不占常驻超时。
const HRCFR_TIMEOUT_MS = 900000;
const CHAT_TIMEOUT_MS = 180000;
const TASK_TIMEOUT_MS = 15000;
const MODEL_CONFIG_TIMEOUT_MS = 15000;
const INDEX_KEYS = new Set(['ndvi', 'ndwi', 'evi', 'savi']);
// 与 Qt 桌面端对齐：$XDG_DATA_HOME/rs-agent/rs-agent/workspace。
// 测试用 RS_AGENT_WORKSPACE_ROOT 指向临时目录；绝不使用 app.getPath('userData')。
const WORKSPACE_ROOT = defaultWorkspaceRoot();
// 每次应用启动使用一个新会话目录，打开文件时再在其下建唯一 results_dir。
const SESSION_ID = `${Date.now()}-${randomUUID().slice(0, 8)}`;

let mainWindow = null;
let sidecar = null;
let smokeTimer = null;
// 用户配置目录里的模型配置；测试可用 RS_AGENT_MODEL_CONFIG_PATH 指向临时目录。
let modelConfigPath = '';
let openCounter = 0;
let previewCounter = 0;
let probeRunning = false;
let workspaceProbeRunning = false;
// 只有成功打开真实影像后才记录；计算请求必须与这景影像匹配。
let openedRaster = null;
// 当前任务只保存 sidecar 返回的 DTO 路径和元数据，主进程不写 task.json。
let currentTask = null;
// 记录每个任务最近一次打开影像的源路径。开算请求可能因 --workspace-probe
// 的 setDelay 延迟到切换任务之后才进入 handleComputeIndex；此时 currentTask
// 与 openedRaster 都已经换成新任务，必须仍能确认源影像属于发起任务。
const openedRasterSourceByTask = new Map();
let pendingTaskForOpen = null;
let restoreTaskPromise = null;
// 验收钩子用：记录每次 /index/compute 请求的确认状态，便于断言。
const computeRequests = [];
// 验收钩子用：记录每次真正发往 sidecar /hrcfr/compute 的高分耕地提取请求。
const hrcfrRequests = [];
// 验收钩子用：记录每次真正发往 sidecar /agent/chat 的请求，便于断言方案卡没有先打模型。
const chatRequests = [];
// 验收钩子用：记录已交给系统文件管理器打开的任务目录。测试可用
// RS_AGENT_MOCK_OPEN_PATH=1 只记录路径，不真的弹出文件管理器。
const openedFolderPaths = [];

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
  // Windows 的虚拟环境解释器是 .venv\Scripts\python.exe；Linux 仍是 .venv/bin/python。
  const candidates = process.platform === 'win32'
    ? [
      path.resolve(__dirname, '..', '..', '.venv', 'Scripts', 'python.exe'),
      'python.exe',
      'python',
    ]
    : [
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
  return process.platform === 'win32' ? 'python' : 'python3';
}

function resolveModelConfigPath() {
  const override = String(process.env.RS_AGENT_MODEL_CONFIG_PATH || '').trim();
  if (override) {
    return path.resolve(override);
  }
  return modelConfigPathForUserData(app.getPath('userData'));
}

function resolveProjectEnvPath() {
  // 测试可指向临时假 .env；正常启动只读取仓库根的 .env，且只补缺失。
  const override = String(process.env.RS_AGENT_PROJECT_ENV_PATH || '').trim();
  if (override) {
    return path.resolve(override);
  }
  return path.resolve(__dirname, '..', '..', '.env');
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

function broadcastSceneCleared(payload) {
  if (mainWindow && !mainWindow.isDestroyed()) {
    mainWindow.webContents.send('scene:cleared', payload);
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

function recentTasksFile() {
  return path.join(app.getPath('userData'), 'recent-tasks.json');
}

/**
 * 最近任务只存路径偏好，不存任务正文；任务 JSON 始终由 Python sidecar 写。
 */
function readRecentTasks() {
  try {
    const raw = JSON.parse(fs.readFileSync(recentTasksFile(), 'utf8'));
    if (!Array.isArray(raw)) {
      return [];
    }
    return raw.filter((item) => typeof item === 'string' && path.isAbsolute(item));
  } catch {
    return [];
  }
}

function rememberRecentTask(taskRoot) {
  if (typeof taskRoot !== 'string' || !path.isAbsolute(taskRoot)) {
    return;
  }
  try {
    const root = path.resolve(taskRoot);
    const next = [root, ...readRecentTasks().filter((item) => item !== root)].slice(0, 12);
    const file = recentTasksFile();
    fs.mkdirSync(path.dirname(file), { recursive: true });
    const temporary = `${file}.tmp`;
    fs.writeFileSync(temporary, `${JSON.stringify(next, null, 2)}\n`, 'utf8');
    fs.renameSync(temporary, file);
  } catch {
    // 最近任务只是偏好；写不进去也不影响真实任务落盘。
  }
}

function forgetRecentTask(taskRoot) {
  if (typeof taskRoot !== 'string' || !path.isAbsolute(taskRoot)) {
    return;
  }
  try {
    const root = path.resolve(taskRoot);
    const next = readRecentTasks().filter((item) => path.resolve(item) !== root);
    const file = recentTasksFile();
    fs.mkdirSync(path.dirname(file), { recursive: true });
    const temporary = `${file}.tmp`;
    fs.writeFileSync(temporary, `${JSON.stringify(next, null, 2)}\n`, 'utf8');
    fs.renameSync(temporary, file);
  } catch {
    // 最近任务只是偏好；删不掉也不影响任务本身的删除结果。
  }
}

function taskRootWithinWorkspace(taskRoot) {
  if (typeof taskRoot !== 'string' || !path.isAbsolute(taskRoot)) {
    return false;
  }
  const relative = path.relative(WORKSPACE_ROOT, path.resolve(taskRoot));
  return Boolean(relative) && !relative.startsWith('..') && !path.isAbsolute(relative);
}

function readTaskMetadata(taskRoot) {
  try {
    const metadataPath = path.join(taskRoot, 'task.json');
    if (!fs.statSync(metadataPath).isFile()) {
      return null;
    }
    return JSON.parse(fs.readFileSync(metadataPath, 'utf8'));
  } catch {
    return null;
  }
}

function hasReadableTaskMetadata(taskRoot) {
  return readTaskMetadata(taskRoot) !== null;
}

/**
 * 启动恢复只接受当前工作区里的旧任务，或用户「新建任务」时直选文件夹、
 * 在 task.json 里带 write_in_place 的任务；避免把其它工作区的临时任务
 * 误恢复成当前任务。
 */
function isRestorableRecentTask(taskRoot) {
  if (!hasReadableTaskMetadata(taskRoot)) {
    return false;
  }
  if (taskRootWithinWorkspace(taskRoot)) {
    return true;
  }
  return readTaskMetadata(taskRoot)?.write_in_place === true;
}

/**
 * 切到另一个任务时，主进程不能再拿上一个任务的影像开算。
 * 同一任务重复打开保持已有 openedRaster，不无故清空。
 */
function applyCurrentTask(task) {
  if (!task?.task_id) {
    return;
  }
  const previousTaskId = currentTask?.task_id || '';
  currentTask = task;
  rememberRecentTask(task.root);
  if (openedRaster && previousTaskId !== task.task_id) {
    openedRaster = null;
    broadcastSceneCleared({ taskId: task.task_id, previousTaskId });
  }
}

async function postSidecar(pathname, payload = {}, options = {}) {
  const ready = await waitForSidecarReady();
  return postJson(ready.port, pathname, payload, {
    timeout: options.timeout ?? TASK_TIMEOUT_MS,
  });
}

function responseFailure(response, fallback) {
  return {
    ok: false,
    message: response?.body?.message || fallback,
    error: response?.body?.error || 'task_error',
  };
}

async function listWorkspaceOnDisk(workspaceRoot = WORKSPACE_ROOT) {
  const response = await postSidecar('/workspace/list', {
    workspace_root: workspaceRoot,
  });
  if (!response.body?.ok) {
    return responseFailure(response, '无法列出工作区任务');
  }
  return response.body;
}

async function createTaskOnDisk(name, options = {}) {
  const response = await postSidecar('/task/create', {
    workspace_root: options.workspaceRoot || WORKSPACE_ROOT,
    name,
    ...(options.taskId ? { task_id: options.taskId } : {}),
  });
  if (!response.body?.ok) {
    return responseFailure(response, '创建任务失败');
  }
  applyCurrentTask(response.body.task);
  return response.body;
}

/**
 * 「新建任务」直接使用用户选中的文件夹作为任务根。
 *
 * sidecar 在该文件夹里补齐 input/results/reports/conversations、写出 task.json，
 * 并扫描登记已有影像；不复制原件，也不在应用工作区另建镜像。文件夹已有
 * task.json 时按打开处理。
 */
async function createTaskInFolderOnDisk(folderPath, options = {}) {
  const response = await postSidecar('/task/create-in-folder', {
    workspace_root: options.workspaceRoot || WORKSPACE_ROOT,
    folder: folderPath,
    ...(options.name ? { name: options.name } : {}),
  });
  if (!response.body?.ok) {
    return responseFailure(response, '新建任务失败');
  }
  applyCurrentTask(response.body.task);
  return response.body;
}

async function openTaskOnDisk(taskRoot) {
  const response = await postSidecar('/workspace/open', {
    workspace_root: WORKSPACE_ROOT,
    task_dir: taskRoot,
  });
  if (!response.body?.ok) {
    return responseFailure(response, '打开任务失败');
  }
  applyCurrentTask(response.body.task);
  return response.body;
}

/**
 * 删除任务：sidecar 按 write_in_place / 是否位于工作区决定只取消登记还是
 * 递归删除应用自建目录；主进程只在成功后移除最近任务偏好。
 */
async function deleteTaskOnDisk(taskRoot) {
  const response = await postSidecar('/task/delete', {
    workspace_root: WORKSPACE_ROOT,
    task_root: taskRoot,
  });
  if (!response.body?.ok) {
    return responseFailure(response, '删除任务失败');
  }
  forgetRecentTask(taskRoot);
  const root = path.resolve(taskRoot);
  if (currentTask && path.resolve(currentTask.root) === root) {
    currentTask = null;
    openedRaster = null;
  }
  return response.body;
}

/**
 * 旧内部入口保留给探针/兼容调用：只接受已经有 task.json 的任务文件夹。
 *
 * 普通文件夹不再导入为任务；没有 task.json 时 sidecar 直接返回失败，主进程
 * 和 sidecar 都不往源文件夹写 task.json、不建子目录、不复制原件。
 */
async function importTaskFolderOnDisk(folderPath, options = {}) {
  const response = await postSidecar('/task/import-folder', {
    workspace_root: options.workspaceRoot || WORKSPACE_ROOT,
    source_dir: folderPath,
    ...(options.name ? { name: options.name } : {}),
  });
  if (!response.body?.ok) {
    return responseFailure(response, '打开任务失败');
  }
  applyCurrentTask(response.body.task);
  return response.body;
}

/**
 * 启动恢复当前任务：当前工作区内的任务，或用户「新建任务」时直选文件夹
 * 并带 write_in_place 的任务。其它工作区的临时任务不误恢复。
 *
 * 旧的外部导入任务仍由 sidecar 按需建立/复用工作区镜像。
 */
async function restoreCurrentTask() {
  if (currentTask) {
    return currentTask;
  }
  for (const candidate of readRecentTasks()) {
    if (!isRestorableRecentTask(candidate)) {
      continue;
    }
    try {
      const opened = await openTaskOnDisk(candidate);
      if (opened?.ok) {
        return currentTask;
      }
    } catch {
      // 单个旧偏好打不开时继续尝试下一条或退回工作区列表。
    }
  }
  const listing = await listWorkspaceOnDisk();
  if (listing?.ok && Array.isArray(listing.tasks) && listing.tasks.length) {
    applyCurrentTask(listing.tasks[0]);
    return currentTask;
  }
  return null;
}

function ensureCurrentTaskRestored() {
  if (currentTask) {
    return Promise.resolve(currentTask);
  }
  if (!restoreTaskPromise) {
    restoreTaskPromise = restoreCurrentTask()
      .catch(() => null)
      .finally(() => {
        // 工作区暂时为空或 sidecar 未就绪时允许下次重试。
        restoreTaskPromise = null;
      });
  }
  return restoreTaskPromise;
}

async function createConversationOnDisk(taskRoot, title) {
  const response = await postSidecar('/conversation/create', {
    task_root: taskRoot,
    ...(title === undefined ? {} : { title }),
  });
  if (!response.body?.ok) {
    return responseFailure(response, '新建对话失败');
  }
  return response.body;
}

async function listConversationsOnDisk(taskRoot) {
  const response = await postSidecar('/conversation/list', { task_root: taskRoot });
  if (!response.body?.ok) {
    return responseFailure(response, '读取对话失败');
  }
  return response.body;
}

async function getConversationOnDisk(taskRoot, conversationId) {
  const response = await postSidecar('/conversation/get', {
    task_root: taskRoot,
    conversation_id: conversationId,
  });
  if (!response.body?.ok) {
    return responseFailure(response, '读取对话失败');
  }
  return response.body;
}

async function appendConversationMessageOnDisk(taskRoot, conversationId, role, content) {
  const response = await postSidecar('/conversation/append', {
    task_root: taskRoot,
    conversation_id: conversationId,
    role,
    content,
  });
  if (!response.body?.ok) {
    return responseFailure(response, '写入对话历史失败');
  }
  return response.body;
}

/**
 * 整体替换会话里的方案卡 / 结果卡快照。
 *
 * 只传路径与统计摘要，不把 dataURL 写进 conversations/*.json；
 * 纯文本消息仍由 /conversation/append 维护。
 */
async function setConversationCardsOnDisk(taskRoot, conversationId, cards, writeGeneration) {
  const payload = {
    task_root: taskRoot,
    conversation_id: conversationId,
    cards: Array.isArray(cards) ? cards : [],
  };
  // 旧调用不带代数时保持原请求形状；带整数时交给 sidecar 做进程内硬门禁。
  if (Number.isInteger(writeGeneration)) {
    payload.write_generation = writeGeneration;
  }
  const response = await postSidecar('/conversation/cards', payload);
  if (!response.body?.ok) {
    if (response.body?.stale === true) {
      // 旧 IPC 晚到：把 stale 原样带回渲染进程，不能伪装成普通失败弹错。
      return {
        ok: false,
        stale: true,
        message: response.body?.message || '卡片写盘已过期（有更新的写）',
      };
    }
    return responseFailure(response, '写入对话卡片失败');
  }
  return response.body;
}

async function deleteConversationOnDisk(taskRoot, conversationId) {
  const response = await postSidecar('/conversation/delete', {
    task_root: taskRoot,
    conversation_id: conversationId,
  });
  if (!response.body?.ok) {
    return responseFailure(response, '删除对话失败');
  }
  return response.body;
}

/**
 * 把任务里已落盘的预览图片读成 dataURL，供整窗重启后恢复结果卡 / 来源快照。
 *
 * 只在主进程读文件；渲染进程拿不到任意文件系统。限制为普通 PNG / JPEG 文件，
 * 避免把其它二进制或目录当成图片返回。高分耕地提取沿用原脚本的
 * ``*_result.jpg`` 三色预览图，因此这里必须同时接受 JPEG。
 */
function readPreviewImageAsDataUrl(inputPath) {
  const raw = typeof inputPath === 'string' ? inputPath.trim() : '';
  if (!raw) {
    return { ok: false, message: '缺少预览图片路径' };
  }
  const absolute = path.resolve(raw);
  const match = /\.(png|jpe?g)$/i.exec(absolute);
  if (!match) {
    return { ok: false, message: '预览图必须是 PNG 或 JPEG 文件' };
  }
  const mime = match[1].toLowerCase() === 'png' ? 'image/png' : 'image/jpeg';
  try {
    const stat = fs.statSync(absolute);
    if (!stat.isFile()) {
      return { ok: false, message: `不是普通文件：${absolute}` };
    }
    const dataUrl = `data:${mime};base64,${fs.readFileSync(absolute).toString('base64')}`;
    return { ok: true, path: absolute, dataUrl };
  } catch (error) {
    return { ok: false, message: describeFailure(error) };
  }
}

/**
 * 对话真发只走 sidecar：主进程不构造模型请求，也不接触密钥。
 * selectedPaths 是用户本轮 @ 选入的任务内文件；sidecar 会再次校验归属。
 */
async function chatOnDisk(taskRoot, conversationId, message, selectedPaths = []) {
  chatRequests.push({
    taskRoot,
    conversationId,
    message,
    selectedPaths: Array.isArray(selectedPaths) ? selectedPaths : [],
    at: new Date().toISOString(),
  });
  const response = await postSidecar('/agent/chat', {
    task_root: taskRoot,
    conversation_id: conversationId,
    message,
    selected_paths: Array.isArray(selectedPaths) ? selectedPaths : [],
  }, { timeout: CHAT_TIMEOUT_MS });
  if (!response.body?.ok) {
    return responseFailure(response, '对话请求失败');
  }
  return response.body;
}

/** @ 方案卡需要只读检查任务内文件；仍由 sidecar 读取真实文件头。 */
async function inspectRasterOnDisk(inputPath) {
  const absolute = resolveRasterPath(inputPath);
  const ready = await waitForSidecarReady();
  const response = await postJson(ready.port, '/scene/open', { path: absolute });
  if (!response.body?.ok) {
    throw new Error(response.body?.message || '读取影像元数据失败');
  }
  return {
    ok: true,
    sourcePath: absolute,
    fileName: path.basename(absolute),
    scene: response.body.scene ?? null,
  };
}

async function listTaskLayersOnDisk(taskRoot) {
  const response = await postSidecar('/layer/list', {
    workspace_root: WORKSPACE_ROOT,
    task_root: taskRoot,
  });
  if (!response.body?.ok) {
    return responseFailure(response, '读取任务文件夹失败');
  }
  return response.body;
}

async function registerLayerOnDisk(taskRoot, layerPath, options = {}) {
  const response = await postSidecar('/layer/register', {
    task_root: taskRoot,
    path: layerPath,
    ...(options.displayName ? { display_name: options.displayName } : {}),
    ...(options.role ? { role: options.role } : {}),
  });
  if (!response.body?.ok) {
    return responseFailure(response, '登记图层失败');
  }
  return response.body;
}

/**
 * 无当前任务时打开影像才建「未命名任务」；工作区已有任务时先恢复最近任务。
 * 并发打开共用同一个恢复/创建请求。
 */
async function ensureTaskForRaster() {
  if (currentTask) {
    return currentTask;
  }
  await ensureCurrentTaskRestored();
  if (currentTask) {
    return currentTask;
  }
  const listing = await listWorkspaceOnDisk();
  if (!listing?.ok) {
    throw new Error(listing?.message || '无法列出工作区任务');
  }
  if (Array.isArray(listing.tasks) && listing.tasks.length) {
    applyCurrentTask(listing.tasks[0]);
    return currentTask;
  }
  if (!pendingTaskForOpen) {
    pendingTaskForOpen = createTaskOnDisk('未命名任务')
      .then((result) => {
        if (!result.ok) {
          throw new Error(result.message || '创建未命名任务失败');
        }
        return result.task;
      })
      .finally(() => {
        pendingTaskForOpen = null;
      });
  }
  return pendingTaskForOpen;
}

/**
 * 显示预览只写当前任务自己的 previews/；没有任务时明确失败，不再回退到
 * userData 下的全局预览缓存。previews/ 只是显示缓存，不是算法结果目录。
 */
function createTaskPreviewDir(taskRoot, prefix) {
  const root = typeof taskRoot === 'string' && taskRoot
    ? path.resolve(taskRoot)
    : (currentTask?.root ? path.resolve(currentTask.root) : '');
  if (!root) {
    throw new Error('还没有当前任务；显示预览只写入任务自己的 previews/');
  }
  const directory = path.join(root, 'previews', SESSION_ID, prefix);
  fs.mkdirSync(directory, { recursive: true });
  return directory;
}

function createResultsDir(taskRoot) {
  openCounter += 1;
  return createTaskPreviewDir(
    taskRoot,
    `open-${openCounter}-${Date.now()}`,
  );
}

/**
 * 开算结果的快视图仍只是预览缓存，不能写进任务 results/。
 * 目录改到当前任务 previews/，只给 /preview 的 GeoTIFF/PNG 使用。
 */
function createPreviewCacheDir(taskRoot) {
  previewCounter += 1;
  return createTaskPreviewDir(
    taskRoot,
    `preview-${previewCounter}-${Date.now()}`,
  );
}

/**
 * 指定任务的真实结果目录，与 tasks.Task.results_dir 一致（<task_root>/results）。
 * 主进程只选择落盘位置并登记路径，不复制、移动或覆盖原始影像。
 *
 * 外部任务必须先经 sidecar 打开/导入成工作区镜像；打开响应里的 task.root
 * 已经是镜像根，所以这里不会再拿到工作区外的源目录去 mkdir。
 */
function taskResultsDirFor(taskRoot) {
  if (typeof taskRoot !== 'string' || !taskRoot) {
    return '';
  }
  const directory = path.join(path.resolve(taskRoot), 'results');
  fs.mkdirSync(directory, { recursive: true });
  return directory;
}

function describeFailure(error) {
  const message = error instanceof Error ? error.message : String(error);
  return message || '打开影像失败';
}

function resolveRasterPath(inputPath) {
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
  return absolute;
}

/** 高分耕地算法写出的三色预览图；只认 `*_result.jpg` / `*_result.jpeg`。 */
function isCroplandResultImagePath(filePath) {
  return /_result\.jpe?g$/i.test(path.basename(String(filePath || '')));
}

/**
 * 是否为高分耕地分类 GeoTIFF：文件名 `*_cropland.tif(f)`，或波段描述
 * 明确写 `cropland_class`。普通指数结果和单波段影像不能走这条彩色路径。
 */
function isCroplandClassification(absolute, scene) {
  if (/_cropland\.tiff?$/i.test(path.basename(String(absolute || '')))) {
    return true;
  }
  const descriptions = [];
  for (const band of Array.isArray(scene?.bands) ? scene.bands : []) {
    if (band?.description) {
      descriptions.push(String(band.description));
    }
  }
  const metadataDescriptions = scene?.metadata?.band_descriptions;
  if (Array.isArray(metadataDescriptions)) {
    descriptions.push(...metadataDescriptions.filter(Boolean).map(String));
  }
  return descriptions.some((text) => text.trim().toLowerCase() === 'cropland_class');
}

/**
 * 找分类 GeoTIFF 同目录、同名对应的三色预览 JPG。
 *
 * `tile_cropland.tif` → `tile_result.jpg`；算法重名加的 `_2` 后缀也按同一
 * 后缀配对（`tile_cropland_2.tif` → `tile_result_2.jpg`）。扩展名大小写不敏感，
 * 同时接受 .jpg / .jpeg；配不上就返回空，由固定三色上色兜底。
 */
function croplandSiblingPreviewPath(absolute) {
  const directory = path.dirname(absolute);
  const match = /^(.*)_cropland((?:_\d+)*)\.tiff?$/i.exec(path.basename(absolute));
  if (!match) {
    return '';
  }
  const stem = `${match[1]}_result${match[2] || ''}`;
  const wanted = new Set([`${stem}.jpg`, `${stem}.jpeg`].map((name) => name.toLowerCase()));
  let entries = [];
  try {
    entries = fs.readdirSync(directory);
  } catch {
    return '';
  }
  const hit = entries.find((name) => wanted.has(name.toLowerCase()));
  return hit ? path.join(directory, hit) : '';
}

/** 把已落盘的三色预览 JPG 包装成与 /preview 相同的画布预览 DTO。 */
function classificationImagePreview(absolute, imagePath, scene) {
  const image = readPreviewImageAsDataUrl(imagePath);
  if (!image.ok) {
    return null;
  }
  const metadata = scene?.files?.[0]?.metadata || scene?.metadata || {};
  const width = Number(metadata.width) || null;
  const height = Number(metadata.height) || null;
  return {
    ok: true,
    sourcePath: absolute,
    fileName: path.basename(absolute),
    resultsDir: '',
    scene: scene || null,
    resultInfo: null,
    preview: {
      previewPath: image.path,
      previewPngPath: image.path,
      sourceWidth: width,
      sourceHeight: height,
      width,
      height,
      bands: [1],
      mode: 'classification',
      ramp: null,
      composition: '分类 · 背景色/水稻/玉米',
      sensor: null,
      vmin: null,
      vmax: null,
      fixedRange: false,
      percentiles: [2, 98],
      stretchLimits: [],
    },
    previewDataUrl: image.dataUrl,
  };
}

/**
 * 生成一景真实快视图：先 /scene/open 检查可读性，再 /preview 生成新预览。
 *
 * 这里显式传入本次预览专用的 results_dir，只请求预览、不调用
 * /index/compute，也不发送 roles_confirmed。
 */
async function buildRasterPreview(absolute) {
  // 显示预览必须落到确定的任务内 previews/；没有任务时在发起请求前就失败，
  // 避免又写回旧的全局缓存目录。
  const taskRoot = currentTask?.root ? path.resolve(currentTask.root) : '';
  if (!taskRoot) {
    throw new Error('还没有当前任务；显示预览只写入任务自己的 previews/');
  }
  const ready = await waitForSidecarReady();
  const sceneResponse = await postJson(ready.port, '/scene/open', { path: absolute });
  if (!sceneResponse.body?.ok) {
    throw new Error(sceneResponse.body?.message || '打开影像失败');
  }

  // 高分耕地分类图优先复用算法同目录写出的三色 JPG，避免单波段 0/1/2 被画成黑白。
  if (isCroplandClassification(absolute, sceneResponse.body?.scene)) {
    const jpegPath = croplandSiblingPreviewPath(absolute);
    if (jpegPath) {
      const bundle = classificationImagePreview(
        absolute,
        jpegPath,
        sceneResponse.body.scene ?? null,
      );
      if (bundle) {
        return bundle;
      }
    }
  }

  // 结果 tif（layers.json result / 波段描述 / 文件名）必须和刚算完时一样
  // 用指数色带与 2%–98% 分位拉伸显示；来源单波段仍保持灰度。
  const resultIndex = resultIndexForPath(currentTask?.root, absolute, sceneResponse.body?.scene);
  const previewRequest = {
    source_path: absolute,
    results_dir: createResultsDir(taskRoot),
    max_size: PREVIEW_MAX_SIZE,
    png: true,
  };
  if (isCroplandClassification(absolute, sceneResponse.body?.scene)) {
    // 没有配套三色 JPG 时，由 sidecar 按固定三色给 0/1/2 上色；
    // 不要在这里套指数色带，也不要做 2%–98% 灰度拉伸。
    previewRequest.classification = true;
  } else if (resultIndex) {
    previewRequest.ramp = resultPreviewRamp(resultIndex);
    previewRequest.index_key = resultIndex;
    const range = resultPreviewRampRange(resultIndex);
    if (range) {
      previewRequest.vmin = range.vmin;
      previewRequest.vmax = range.vmax;
    }
  }
  const resultsDir = previewRequest.results_dir;
  const previewResponse = await postJson(
    ready.port,
    '/preview',
    previewRequest,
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
    resultInfo: resultIndex
      ? buildResultInfo(currentTask?.root, absolute, resultIndex, sceneResponse.body?.scene)
      : null,
    preview: {
      previewPath: preview.preview_path,
      previewPngPath: pngPath,
      sourceWidth: preview.source_width,
      sourceHeight: preview.source_height,
      width: preview.width,
      height: preview.height,
      bands: preview.bands,
      mode: preview.mode,
      ramp: preview.ramp ?? null,
      composition: preview.composition ?? '',
      sensor: preview.sensor ?? null,
      vmin: preview.vmin ?? null,
      vmax: preview.vmax ?? null,
      fixedRange: preview.fixed_range === true,
      percentiles: preview.percentiles,
      stretchLimits: preview.stretch_limits,
    },
    previewDataUrl: dataUrl,
  };
}

/**
 * 文件菜单 / 拖放打开：登记到当前任务，并把这一景作为后续方案卡的开算来源。
 *
 * 追加第二景时只新增图层与预览，不清空该任务已有真结果或对话；清空与否由
 * 渲染进程按「是否首开」决定。
 */
async function openRasterPath(inputPath) {
  const absolute = resolveRasterPath(inputPath);

  // 有任务时直接沿用；没有任务才先经 sidecar 建「未命名任务」，再走 open/preview。
  const task = await ensureTaskForRaster();
  const bundle = await buildRasterPreview(absolute);

  let layer = null;
  let layerWarning = '';
  try {
    const registered = await registerLayerOnDisk(task.root, absolute);
    if (registered.ok) {
      layer = registered.layer || null;
    } else {
      layerWarning = registered.message || '登记图层失败';
    }
  } catch (error) {
    // 登记失败不阻断预览；明确记录原因，不假装已登记。
    layerWarning = describeFailure(error);
  }

  return {
    ...bundle,
    task,
    layer,
    layerWarning,
    workspaceRoot: WORKSPACE_ROOT,
  };
}

/** 文件夹点选只生成预览，不修改主进程 openedRaster，也不登记为计算来源。 */
async function previewRasterPath(inputPath) {
  const absolute = resolveRasterPath(inputPath);
  // 高分耕地三色预览 JPG 直接读图，不能让 sidecar 把 JPG 当栅格处理。
  if (isCroplandResultImagePath(absolute)) {
    const bundle = classificationImagePreview(absolute, absolute, null);
    if (!bundle) {
      throw new Error(`三色预览图无法读取：${absolute}`);
    }
    return bundle;
  }
  return buildRasterPreview(absolute);
}

async function handleOpenRaster(inputPath) {
  const sourcePath = typeof inputPath === 'string' ? inputPath : '';
  try {
    const result = await openRasterPath(inputPath);
    openedRaster = result;
    if (result?.task?.task_id) {
      openedRasterSourceByTask.set(result.task.task_id, result.sourcePath);
    }
    broadcastSceneOpened(result);
    return result;
  } catch (error) {
    openedRaster = null;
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

async function handlePreviewRaster(inputPath) {
  const sourcePath = typeof inputPath === 'string' ? inputPath : '';
  try {
    return await previewRasterPath(inputPath);
  } catch (error) {
    return {
      ok: false,
      canceled: false,
      previewOnly: true,
      sourcePath,
      message: describeFailure(error),
    };
  }
}

function needsInput(reason, message, extra = {}) {
  return {
    ok: false,
    needs_input: true,
    reason,
    message,
    ...extra,
  };
}

function normalizeBands(rawBands) {
  if (!rawBands || typeof rawBands !== 'object' || Array.isArray(rawBands)) {
    return { error: '计算请求缺少波段角色' };
  }
  const bands = {};
  for (const [role, raw] of Object.entries(rawBands)) {
    const band = Number(raw && typeof raw === 'object' ? raw.band : raw);
    if (!Number.isInteger(band) || band < 1) {
      return { error: `波段 ${role} 的波段号无效` };
    }
    const entry = { band };
    // 角色可带独立路径；没有路径时才回落到本次 sourcePath。
    if (raw && typeof raw === 'object' && raw.path !== undefined) {
      if (typeof raw.path !== 'string' || !raw.path.trim()) {
        return { error: `波段 ${role} 的路径无效` };
      }
      entry.path = path.resolve(raw.path);
    }
    // 整型 DN 在方案卡上确认后的 scale/offset 原样透传给 IndexService；
    // 浮点「按当前数值」不传系数，仍走服务层 float_reflectance。
    const hasScale = raw && typeof raw === 'object'
      && raw.scale !== undefined && raw.scale !== null && raw.scale !== '';
    const hasOffset = raw && typeof raw === 'object'
      && raw.offset !== undefined && raw.offset !== null && raw.offset !== '';
    if (hasScale || hasOffset) {
      const scale = Number(raw.scale);
      const offset = Number(raw.offset);
      if (!hasScale || !hasOffset || !Number.isFinite(scale) || !Number.isFinite(offset)) {
        return { error: `波段 ${role} 的 scale/offset 必须同时给出有限数字` };
      }
      entry.scale = scale;
      entry.offset = offset;
    }
    bands[role] = entry;
  }
  if (!Object.keys(bands).length) {
    return { error: '计算请求缺少波段角色' };
  }
  return { bands };
}

function pathWithinTask(taskRoot, candidate) {
  if (!taskRoot || typeof candidate !== 'string' || !path.isAbsolute(candidate)) {
    return false;
  }
  const relative = path.relative(path.resolve(taskRoot), path.resolve(candidate));
  return Boolean(relative) && !relative.startsWith('..') && !path.isAbsolute(relative);
}

/**
 * 停问文案里展示结果路径：优先相对任务根（如 results/xxx.tif），
 * 不在任务内时退回文件名，避免把过长的绝对路径硬塞进对话。
 */
function taskResultDisplayPath(taskRoot, outputPath) {
  if (typeof outputPath !== 'string' || !outputPath) {
    return '';
  }
  const absolute = path.resolve(outputPath);
  if (taskRoot && pathWithinTask(taskRoot, absolute)) {
    return path.relative(path.resolve(taskRoot), absolute);
  }
  return path.basename(absolute) || absolute;
}

function readableTaskFile(taskRoot, candidate) {
  if (!pathWithinTask(taskRoot, candidate)) {
    return false;
  }
  try {
    return fs.statSync(path.resolve(candidate)).isFile();
  } catch {
    return false;
  }
}

/**
 * 判断候选路径是否已登记在发起任务的 layers.json。
 *
 * 菜单打开任务目录外的影像时会登记绝对路径但不复制进 input/；开算与逐角色
 * 波段校验必须按登记表放行这些路径。注册表缺失、损坏或条目路径无效都视为未登记。
 */
function isRegisteredTaskLayer(taskRoot, candidate) {
  if (!taskRoot || typeof candidate !== 'string' || !path.isAbsolute(candidate)) {
    return false;
  }
  let payload = null;
  try {
    payload = JSON.parse(fs.readFileSync(path.join(taskRoot, 'layers.json'), 'utf8'));
  } catch {
    return false;
  }
  // 与 tasks._load_layers 一致：既接受 {"layers": [...]} 也接受裸数组。
  const entries = Array.isArray(payload)
    ? payload
    : (payload && Array.isArray(payload.layers) ? payload.layers : null);
  if (!entries) {
    return false;
  }
  const target = path.resolve(candidate);
  for (const entry of entries) {
    if (!entry || typeof entry.path !== 'string' || !entry.path) {
      continue;
    }
    try {
      if (path.resolve(entry.path) === target) {
        return true;
      }
    } catch {
      // 单条坏路径只跳过，不影响其它已登记图层。
    }
  }
  return false;
}

const RESULT_INDEX_FORMULAS = Object.freeze({
  ndvi: 'NDVI = (NIR − Red) / (NIR + Red)',
  ndwi: 'NDWI = (Green − NIR) / (Green + NIR)',
  evi: 'EVI = G × (NIR − Red) / (NIR + C1 × Red − C2 × Blue + L)，G=2.5、C1=6、C2=7.5、L=1',
  savi: 'SAVI = ((NIR − Red) / (NIR + Red + L)) × (1 + L)，L=0.5',
});
const RESULT_ROLE_LABELS = Object.freeze({
  red: '红光',
  green: '绿光',
  blue: '蓝光',
  nir: '近红外',
});

function sameResolvedPath(left, right) {
  if (typeof left !== 'string' || typeof right !== 'string' || !left || !right) {
    return false;
  }
  try {
    return path.resolve(left) === path.resolve(right);
  } catch {
    return false;
  }
}

function detectIndexFromText(value) {
  const text = String(value || '').toLowerCase();
  if (!text) {
    return '';
  }
  for (const key of ['ndvi', 'ndwi', 'evi', 'savi']) {
    if (new RegExp(`(^|[^a-z0-9])${key}([^a-z0-9]|$)`).test(text)) {
      return key;
    }
  }
  return '';
}

function registeredLayerRole(taskRoot, absolute) {
  if (!taskRoot) {
    return '';
  }
  let payload = null;
  try {
    payload = JSON.parse(fs.readFileSync(path.join(taskRoot, 'layers.json'), 'utf8'));
  } catch {
    return '';
  }
  const entries = Array.isArray(payload)
    ? payload
    : (payload && Array.isArray(payload.layers) ? payload.layers : null);
  if (!entries) {
    return '';
  }
  const match = entries.find((entry) => sameResolvedPath(entry?.path, absolute));
  return match ? String(match.role || '').toLowerCase() : '';
}

/**
 * 结果文件识别：波段描述为 NDVI/NDWI/EVI/SAVI，或文件名以指数名开头，
 * 或者 layers.json 把它登记为 result。来源单波段仍按普通灰度预览。
 */
function resultIndexForPath(taskRoot, absolute, scene) {
  const bands = Array.isArray(scene?.bands) ? scene.bands : [];
  const descriptions = bands
    .map((band) => band?.description || '')
    .filter(Boolean)
    .join(' ');
  const fromDescription = detectIndexFromText(descriptions);
  if (fromDescription) {
    return fromDescription;
  }
  const fileName = path.basename(absolute);
  const fromName = detectIndexFromText(fileName);
  if (!fromName) {
    return '';
  }
  const role = registeredLayerRole(taskRoot, absolute);
  if (role === 'result') {
    return fromName;
  }
  // 结果文件由指数核写出，默认命名 `<index>_<纳秒>_<随机>.tif`。
  if (new RegExp(`^${fromName}[_-]`, 'i').test(fileName)) {
    return fromName;
  }
  return '';
}

function readTaskConversationCards(taskRoot) {
  if (!taskRoot) {
    return [];
  }
  const folder = path.join(taskRoot, 'conversations');
  let names = [];
  try {
    names = fs.readdirSync(folder).filter((name) => name.endsWith('.json') && name !== 'index.json');
  } catch {
    return [];
  }
  const cards = [];
  for (const name of names) {
    try {
      const payload = JSON.parse(fs.readFileSync(path.join(folder, name), 'utf8'));
      if (Array.isArray(payload?.cards)) {
        cards.push(...payload.cards.filter((card) => card && typeof card === 'object'));
      }
    } catch {
      // 单个会话损坏只跳过，不让结果说明整块失败。
    }
  }
  return cards;
}

/**
 * 结果怎么算的：优先读该对话保存的结果卡 / 方案卡，取不到再用结果文件
 * 自带的 GeoTIFF 标签。缺项如实写「无记录」，不编造。
 */
function buildResultInfo(taskRoot, absolute, indexKey, scene) {
  const cards = readTaskConversationCards(taskRoot);
  const resultCard = cards.find(
    (card) => card.type === 'result' && sameResolvedPath(card.outputPath, absolute),
  ) || null;
  const planCard = resultCard
    ? cards.find((card) => card.type === 'plan' && card.id === resultCard.planId) || null
    : null;
  const metadata = scene?.files?.[0]?.metadata || scene?.metadata || {};
  const tags = metadata.tags && typeof metadata.tags === 'object' ? metadata.tags : {};
  const indexName = resultCard?.indexName || tags.INDEX || String(indexKey || '').toUpperCase();
  const roles = [];
  const bands = planCard?.bands && typeof planCard.bands === 'object' ? planCard.bands : {};
  for (const [role, item] of Object.entries(bands)) {
    if (!item?.path) {
      continue;
    }
    roles.push({
      role,
      label: RESULT_ROLE_LABELS[role] || role,
      file: path.basename(item.path),
      path: item.path,
      band: Number(item.band) || 1,
    });
  }
  const bandText = resultCard?.bandText
    || (roles.length
      ? roles.map((item) => `${item.label} B${item.band}（${item.file}）`).join('，')
      : '无记录');
  const cloudRaw = resultCard?.cloudMask || tags.CLOUD_MASK || '';
  const cloudMask = cloudRaw
    ? (cloudRaw === 'not_applied' ? '未做云掩膜' : String(cloudRaw))
    : '无记录';
  const reflectanceText = resultCard?.reflectanceText
    || tags.REFLECTANCE_SOURCE
    || '无记录';
  const recordSource = resultCard
    ? '对话结果卡'
    : (Object.keys(tags).length ? '结果文件元数据' : '无记录');
  return {
    isResult: true,
    indexKey,
    indexName,
    formula: RESULT_INDEX_FORMULAS[indexKey] || '无记录',
    outputPath: resultCard?.outputPath || absolute,
    resultsDir: resultCard?.resultsDir || '',
    roles,
    bandText,
    reflectanceText,
    cloudMask,
    statistics: resultCard?.statistics || null,
    completedAt: resultCard?.completedAt || '',
    recordSource,
  };
}

/**
 * 高分耕地提取的唯一计算入口：调用 sidecar ``POST /hrcfr/compute``。
 *
 * 与指数计算分开：HRCFR 只需要一幅至少 4 波段的影像，没有波段角色和
 * scale/offset。结果写入发起任务的 results/，分类 GeoTIFF 登记为结果图层；
 * 三色预览图只作为画布/结果卡展示，不参与分类计算。
 */
async function handleComputeHrcfr(request = {}) {
  const sourcePath = typeof request.sourcePath === 'string' && request.sourcePath.trim()
    ? path.resolve(request.sourcePath)
    : '';
  const confirmed = request.confirmed === true;
  const requestedTaskRoot = typeof request.taskRoot === 'string' && request.taskRoot.trim()
    ? path.resolve(request.taskRoot)
    : '';
  const requestedTaskId = typeof request.taskId === 'string' ? request.taskId : '';
  const taskRoot = requestedTaskRoot || currentTask?.root || '';
  const taskId = requestedTaskId || (requestedTaskRoot ? '' : (currentTask?.task_id || ''));
  hrcfrRequests.push({
    source_path: sourcePath,
    task_id: taskId,
    task_root: taskRoot,
    confirmed,
  });

  if (!sourcePath) {
    return needsInput('raster_not_opened', '还没有选择高分耕地提取的输入影像。');
  }
  if (requestedTaskRoot && !hasReadableTaskMetadata(requestedTaskRoot)) {
    return needsInput('task_required', `发起计算的任务不可读：${requestedTaskRoot}`);
  }
  if (!taskRoot) {
    return needsInput(
      'task_required',
      '还没有当前任务；请先新建任务或打开影像，再按高分耕地提取开算。',
    );
  }
  const rememberedOpenedSource = taskId ? openedRasterSourceByTask.get(taskId) : '';
  const matchesOpened = Boolean(
    (openedRaster
      && openedRaster.sourcePath === sourcePath
      && (!taskId || openedRaster.task?.task_id === taskId))
    || (rememberedOpenedSource && rememberedOpenedSource === sourcePath),
  );
  const sourceUsable = matchesOpened
    || readableTaskFile(taskRoot, sourcePath)
    || isRegisteredTaskLayer(taskRoot, sourcePath);
  if (!sourceUsable) {
    return needsInput(
      'raster_not_opened',
      `输入影像不属于当前任务或尚未打开：${sourcePath}。请先打开该 GeoTIFF 再开算。`,
    );
  }
  if (!confirmed) {
    return needsInput(
      'hrcfr_unconfirmed',
      '高分耕地提取尚未确认；请在方案卡上点「按高分耕地提取开算」。',
    );
  }

  let resultsDir = null;
  try {
    resultsDir = taskResultsDirFor(taskRoot);
    const ready = await waitForSidecarReady();
    const response = await postJson(
      ready.port,
      '/hrcfr/compute',
      {
        input_path: sourcePath,
        results_dir: resultsDir,
        confirmed: true,
      },
      { timeout: HRCFR_TIMEOUT_MS },
    );
    const body = response.body || {};
    if (!body.ok) {
      return {
        ...body,
        ok: false,
        kind: 'hrcfr',
        index: '高分耕地提取',
        indexKey: 'hrcfr',
        results_dir: resultsDir,
      };
    }

    // 只登记分类 GeoTIFF；三色预览图留在 results/ 供画布和结果卡读取。
    let layer = null;
    let layerWarning = '';
    try {
      const registered = await registerLayerOnDisk(taskRoot, body.output_path, {
        displayName: path.basename(body.output_path),
        role: 'result',
      });
      if (registered.ok) {
        layer = registered.layer || null;
      } else {
        layerWarning = registered.message || '登记分类结果图层失败';
      }
    } catch (error) {
      layerWarning = describeFailure(error);
    }

    const previewImage = readPreviewImageAsDataUrl(body.preview_path);
    if (!previewImage.ok) {
      return {
        ...needsInput(
          'preview_failed',
          `分类结果已写到 ${taskResultDisplayPath(taskRoot, body.output_path)}，但读取三色预览图失败：${previewImage.message}`,
          {
            output_path: body.output_path,
            outputPath: body.output_path,
            results_dir: resultsDir,
          },
        ),
        kind: 'hrcfr',
        index: '高分耕地提取',
        indexKey: 'hrcfr',
      };
    }

    return {
      ok: true,
      kind: 'hrcfr',
      index: '高分耕地提取',
      indexKey: 'hrcfr',
      roles_confirmed: true,
      results_dir: resultsDir,
      completedAt: new Date().toISOString(),
      result: {
        ...body,
        width: body.width,
        height: body.height,
      },
      outputPath: body.output_path,
      previewPath: body.preview_path,
      classCounts: body.class_counts || [],
      uniqueClasses: body.unique_classes || [],
      totalPixels: body.total_pixels || 0,
      layer,
      layerWarning,
      preview: {
        previewPath: body.preview_path,
        previewPngPath: body.preview_path,
        sourceWidth: body.width,
        sourceHeight: body.height,
        width: body.width,
        height: body.height,
        bands: [1],
        mode: 'classification',
        ramp: '',
        composition: '',
        vmin: null,
        vmax: null,
        percentiles: [],
        stretchLimits: null,
      },
      previewDataUrl: previewImage.dataUrl,
    };
  } catch (error) {
    return needsInput(
      'compute_failed',
      describeFailure(error),
      { results_dir: resultsDir, kind: 'hrcfr', indexKey: 'hrcfr' },
    );
  }
}

/**
 * 用户确认方案后的唯一计算入口：薄封装 sidecar `POST /index/compute`。
 *
 * 未显式确认（confirmed !== true）或还没有打开真实影像时，只返回停问，
 * 不访问 sidecar，也不会把 roles_confirmed 提前设为 true。
 */
async function handleComputeIndex(request = {}) {
  const indexKey = typeof request.index === 'string' ? request.index.trim().toLowerCase() : '';
  const sourcePath = typeof request.sourcePath === 'string' ? path.resolve(request.sourcePath) : '';
  const confirmed = request.confirmed === true;
  const normalized = normalizeBands(request.bands);
  const params = request.params && typeof request.params === 'object' && !Array.isArray(request.params)
    ? { ...request.params }
    : null;
  // 渲染进程在 confirmPlan 发起时带上的任务才是本次计算的任务。IPC 可能被
  // 测试延迟到用户切到别的任务之后，绝不能再读事后的 currentTask。
  const requestedTaskRoot = typeof request.taskRoot === 'string' && request.taskRoot.trim()
    ? path.resolve(request.taskRoot)
    : '';
  const requestedTaskId = typeof request.taskId === 'string' ? request.taskId : '';
  const taskRoot = requestedTaskRoot || currentTask?.root || '';
  const taskId = requestedTaskId || (requestedTaskRoot ? '' : (currentTask?.task_id || ''));
  const requestRecord = {
    index: indexKey,
    sourcePath,
    task_id: taskId,
    task_root: taskRoot,
    confirmed,
    roles_confirmed: confirmed,
    calibration_confirmed: request.calibrationConfirmed === true,
    calibrationConfirmed: request.calibrationConfirmed === true,
    results_dir: null,
    bands: normalized.bands || null,
    params,
  };
  computeRequests.push(requestRecord);

  if (!INDEX_KEYS.has(indexKey)) {
    return needsInput('unknown_index', `不支持的指数：${request.index || '（空）'}`);
  }
  if (requestedTaskRoot && !hasReadableTaskMetadata(requestedTaskRoot)) {
    return needsInput(
      'task_required',
      `发起计算的任务不可读：${requestedTaskRoot}`,
    );
  }
  // 切换任务会清空 openedRaster；这里同时查“最近一次在该任务打开过的源路径”，
  // 让切走后才返回的开算仍按发起任务校验，而不是去读新任务的画布状态。
  const rememberedOpenedSource = taskId ? openedRasterSourceByTask.get(taskId) : '';
  const matchesOpened = Boolean(
    sourcePath && (
      (openedRaster
        && openedRaster.sourcePath === sourcePath
        && (!taskId || openedRaster.task?.task_id === taskId))
      || (rememberedOpenedSource && rememberedOpenedSource === sourcePath)
    ),
  );
  // 方案卡可以从 @ 选中的文件开算：任务目录内可读文件，或已登记在发起任务
  // layers.json 的外部绝对路径。此时每个角色都必须带路径；仅“文件夹里点选
  // 预览过”仍不能当开算来源。
  const bandsCarryPaths = Boolean(normalized.bands)
    && Object.values(normalized.bands).every((item) => Boolean(item.path));
  const sourceIsRegistered = Boolean(sourcePath)
    && isRegisteredTaskLayer(taskRoot, sourcePath);
  const sourceInTask = Boolean(sourcePath) && readableTaskFile(taskRoot, sourcePath);
  // sourcePath 只是主来源；多文件混用时真正要校验的是每个角色自己的 path。
  // 没有全局 sourcePath 时，只要每个角色都带 path，仍可按角色计算。
  const sourceUsable = Boolean(sourcePath)
    && (matchesOpened || (bandsCarryPaths && (sourceIsRegistered || sourceInTask)));
  if (sourcePath ? !sourceUsable : !bandsCarryPaths) {
    return needsInput(
      'raster_not_opened',
      '还没有打开这景真实影像；请先打开 GeoTIFF，确认方案后再开算。',
    );
  }
  if (!confirmed) {
    return needsInput(
      'band_roles_unconfirmed',
      '波段角色尚未确认；请先在方案卡上点「按指数开算」，再发起计算。',
      { missing: Object.keys(normalized.bands || {}) },
    );
  }
  if (normalized.error) {
    return needsInput('invalid_bands', normalized.error);
  }
  // 每个角色必须自带影像路径；缺路径时停问，禁止用全局 sourcePath 静默补齐。
  if (!bandsCarryPaths) {
    return needsInput(
      'invalid_bands',
      '每个波段角色都必须自带影像路径；请先在方案卡上为每个角色选择影像。',
    );
  }
  // 真算结果只能落进发起任务的 results/；没有任务时明确停问，不偷偷写 userData 或 cwd。
  if (!taskRoot) {
    return needsInput(
      'task_required',
      '还没有当前任务；请先新建任务或打开影像，再按确认的方案开算。',
    );
  }
  // 每个带路径的波段都必须属于发起任务：任务目录内可读文件，或已登记在
  // 发起任务 layers.json 的外部绝对路径。已打开影像沿用既有行为，允许它
  // 登记在任务外。
  for (const [role, item] of Object.entries(normalized.bands)) {
    if (matchesOpened && item.path === sourcePath) {
      continue;
    }
    if (!readableTaskFile(taskRoot, item.path)
      && !isRegisteredTaskLayer(taskRoot, item.path)) {
      return needsInput(
        'invalid_bands',
        `波段 ${role} 的文件不属于当前任务、未登记或不可读：${item.path}`,
      );
    }
  }

  let resultsDir = null;
  let previewDir = null;
  try {
    resultsDir = taskResultsDirFor(taskRoot);
    requestRecord.results_dir = resultsDir;
    const ready = await waitForSidecarReady();
    const bands = {};
    for (const [role, item] of Object.entries(normalized.bands)) {
      // 每个角色必须自带 path；这里不再用 sourcePath 补齐缺路径角色。
      bands[role] = { path: item.path, band: item.band };
      if (item.scale !== undefined) {
        bands[role].scale = item.scale;
      }
      if (item.offset !== undefined) {
        bands[role].offset = item.offset;
      }
    }
    const computeResponse = await postJson(
      ready.port,
      '/index/compute',
      {
        index: indexKey,
        bands,
        params: params || undefined,
        roles_confirmed: true,
        calibration_confirmed: request.calibrationConfirmed === true,
        results_dir: resultsDir,
      },
      { timeout: INDEX_TIMEOUT_MS },
    );
    const body = computeResponse.body || {};
    if (!body.ok) {
      return {
        ...body,
        ok: false,
        indexKey,
        roles_confirmed: true,
        results_dir: resultsDir,
        compute_requests: computeRequests.length,
      };
    }

    // 真算成功后把新写的 GeoTIFF 以 result 角色登记进发起任务；
    // 只登记路径，不复制或移动文件。
    let layer = null;
    let layerWarning = '';
    try {
      const registered = await registerLayerOnDisk(taskRoot, body.output_path, {
        displayName: path.basename(body.output_path),
        role: 'result',
      });
      if (registered.ok) {
        layer = registered.layer || null;
      } else {
        layerWarning = registered.message || '登记结果图层失败';
      }
    } catch (error) {
      layerWarning = describeFailure(error);
    }

    // 结果快视图只进当前任务的 previews/，不把 preview 的 .tif/.png 写进 results/。
    previewDir = createPreviewCacheDir(taskRoot);
    const previewRamp = resultPreviewRamp(indexKey);
    const previewRange = resultPreviewRampRange(indexKey);
    // 仅测试钩子：稳定复现「结果已写出、快视图失败」，正式路径不受影响。
    const forcePreviewFail = process.env.RS_AGENT_FORCE_PREVIEW_FAIL === '1';
    const previewResponse = forcePreviewFail
      ? { body: { ok: false, message: '（测试）结果快视图生成失败。' } }
      : await postJson(
        ready.port,
        '/preview',
        {
          source_path: body.output_path,
          results_dir: previewDir,
          max_size: PREVIEW_MAX_SIZE,
          png: true,
          // 结果快视图按指数上伪彩：NDVI/EVI/SAVI 用 Vegetation，NDWI 用 Water；
          // 颜色拉伸沿用快视图默认的 2%–98% 分位。
          ramp: previewRamp,
          index_key: indexKey,
          ...(previewRange || {}),
        },
        { timeout: PREVIEW_TIMEOUT_MS },
      );
    const preview = previewResponse.body || {};
    const outputPath = body.output_path;
    const outputDisplayPath = taskResultDisplayPath(taskRoot, outputPath);
    if (!preview.ok) {
      // 真算已经写出 GeoTIFF，这里只是快视图失败；文案不能否定落盘。
      return needsInput(
        'preview_failed',
        `指数结果已写到 ${outputDisplayPath}，但生成结果快视图/预览失败；计算结果文件已落盘，可直接使用。`,
        {
          output_path: outputPath,
          outputPath,
          outputDisplayPath,
          results_dir: resultsDir,
          preview_dir: previewDir,
        },
      );
    }
    const pngPath = preview.preview_png_path;
    if (!pngPath || !fs.existsSync(pngPath)) {
      return needsInput(
        'preview_failed',
        `指数结果已写到 ${outputDisplayPath}，但本地计算服务未返回可显示的结果预览 PNG；结果文件已落盘，可直接使用。`,
        {
          output_path: outputPath,
          outputPath,
          outputDisplayPath,
          results_dir: resultsDir,
          preview_dir: previewDir,
        },
      );
    }
    const previewDataUrl = `data:image/png;base64,${fs.readFileSync(pngPath).toString('base64')}`;
    return {
      ok: true,
      index: body.index,
      indexKey,
      roles_confirmed: true,
      results_dir: resultsDir,
      preview_dir: previewDir,
      completedAt: new Date().toISOString(),
      result: body,
      statistics: body.statistics ?? null,
      outputPath: body.output_path,
      layer,
      layerWarning,
      preview: {
        previewPath: preview.preview_path,
        previewPngPath: pngPath,
        sourceWidth: preview.source_width,
        sourceHeight: preview.source_height,
        width: preview.width,
        height: preview.height,
        bands: preview.bands,
        mode: preview.mode,
        ramp: preview.ramp ?? null,
        composition: preview.composition ?? '',
        sensor: preview.sensor ?? null,
        vmin: preview.vmin ?? null,
        vmax: preview.vmax ?? null,
        fixedRange: preview.fixed_range === true,
        percentiles: preview.percentiles,
        stretchLimits: preview.stretch_limits,
      },
      previewDataUrl,
    };
  } catch (error) {
    return needsInput(
      'compute_failed',
      describeFailure(error),
      { results_dir: resultsDir, preview_dir: previewDir },
    );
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
  ipcMain.handle('app:info', async () => {
    await ensureCurrentTaskRestored();
    return {
      name: 'rs-agent',
      product: 'rs-agent 桌面壳（实验）',
      electron: process.versions.electron,
      chrome: process.versions.chrome,
      node: process.versions.node,
      platform: process.platform,
      python: resolvePython(),
      // 只给非敏感布尔状态；不返回 MODEL / 接口地址，更不会返回密钥。
      model: modelSummary(process.env),
      sidecar: sidecar?.getStatus() ?? null,
      workspace: {
        root: WORKSPACE_ROOT,
        current_task: currentTask,
        overridden: Boolean(String(process.env.RS_AGENT_WORKSPACE_ROOT || '').trim()),
      },
      state: readInitialState(),
    };
  });
  // ---------- 模型配置：只经 sidecar 读写显式用户路径，DTO 不含密钥 ----------
  ipcMain.handle('model:get-config', async () => {
    try {
      const ready = await waitForSidecarReady();
      const response = await postJson(
        ready.port,
        '/config/model/get',
        { env_path: modelConfigPath },
        { timeout: MODEL_CONFIG_TIMEOUT_MS },
      );
      const body = response.body || {};
      if (!body.ok) {
        return { ok: false, message: body.message || '读取模型配置失败' };
      }
      return {
        ok: true,
        configPath: body.env_path || modelConfigPath,
        config: body.config || modelSummary(process.env),
      };
    } catch (error) {
      // sidecar 未就绪时只展示当前进程环境的非敏感摘要，不读取仓库 .env 内容。
      return {
        ok: true,
        configPath: modelConfigPath,
        config: readModelConfigValues(modelConfigPath, process.env),
        warning: safeConfigErrorMessage(error),
      };
    }
  });
  ipcMain.handle('model:save-config', async (_event, rawPayload) => {
    const payload = rawPayload && typeof rawPayload === 'object' ? rawPayload : {};
    const model = typeof payload.model === 'string' ? payload.model : '';
    const baseUrl = typeof payload.baseUrl === 'string'
      ? payload.baseUrl
      : (typeof payload.base_url === 'string' ? payload.base_url : '');
    const apiKey = typeof payload.apiKey === 'string'
      ? payload.apiKey
      : (typeof payload.api_key === 'string' ? payload.api_key : '');
    const useSystemProxy = payload.useSystemProxy === true
      || payload.use_system_proxy === true;
    try {
      const ready = await waitForSidecarReady();
      const response = await postJson(
        ready.port,
        '/config/model/save',
        {
          env_path: modelConfigPath,
          model,
          base_url: baseUrl,
          api_key: apiKey,
          use_system_proxy: useSystemProxy,
        },
        { timeout: MODEL_CONFIG_TIMEOUT_MS },
      );
      const body = response.body || {};
      if (!body.ok) {
        return { ok: false, message: body.message || '保存模型配置失败' };
      }
      // 同步当前主进程环境；空密钥不覆盖已保存的密钥，也不进入响应 DTO。
      process.env.MODEL = model.trim();
      process.env.OPENAI_BASE_URL = baseUrl.trim();
      process.env.RSAGENT_USE_SYSTEM_PROXY = useSystemProxy ? '1' : '0';
      if (apiKey.trim()) {
        process.env.OPENAI_API_KEY = apiKey.trim();
      }
      return {
        ok: true,
        configPath: body.env_path || modelConfigPath,
        config: body.config || modelSummary(process.env),
        // sidecar 只在真实检测到代理变量时给 proxy_active；warning 用于诚实提示。
        proxyActive: body.proxy_active === true,
        warning: typeof body.warning === 'string' ? body.warning : '',
      };
    } catch (error) {
      return { ok: false, message: safeConfigErrorMessage(error) };
    }
  });
  ipcMain.handle('sidecar:status', () => sidecar?.getStatus() ?? null);
  // 测试钩子：跳过系统对话框，直接走与菜单相同的 /scene/open + /preview 路径。
  ipcMain.handle('scene:open-raster', (_event, absolutePath) => handleOpenRaster(absolutePath));
  // 文件夹点选只预览：不改主进程 openedRaster，也不写计算来源。
  ipcMain.handle('scene:preview-raster', (_event, absolutePath) => handlePreviewRaster(absolutePath));
  // 只有渲染进程在用户确认方案卡后才会带 confirmed: true 调到这里。
  ipcMain.handle('index:compute', async (_event, request) => {
    await probeDelay('compute');
    return handleComputeIndex(request || {});
  });
  // 高分耕地提取：只有用户点「按高分耕地提取开算」后才带 confirmed: true 调到这里。
  ipcMain.handle('hrcfr:compute', async (_event, request) => {
    await probeDelay('compute');
    return handleComputeHrcfr(request || {});
  });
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

  // ---------- 工作区 / 任务 / 对话：主进程只转发 DTO，不写任务 JSON ----------
  ipcMain.handle('workspace:root', async () => {
    await ensureCurrentTaskRestored();
    return {
      ok: true,
      workspace_root: WORKSPACE_ROOT,
      current_task: currentTask,
    };
  });
  ipcMain.handle('workspace:list', async (_event, options = {}) => {
    try {
      return await listWorkspaceOnDisk(options?.workspaceRoot || WORKSPACE_ROOT);
    } catch (error) {
      return {
        ok: false,
        workspace_root: WORKSPACE_ROOT,
        tasks: [],
        message: describeFailure(error),
      };
    }
  });
  ipcMain.handle('workspace:recent', () => ({ ok: true, tasks: readRecentTasks() }));
  ipcMain.handle('task:create', async (_event, request = {}) => {
    const name = typeof request.name === 'string' ? request.name.trim() : '';
    try {
      return await createTaskOnDisk(name || '未命名任务', { taskId: request.taskId });
    } catch (error) {
      return { ok: false, message: describeFailure(error) };
    }
  });
  // 新建任务：系统文件夹选择框选中的文件夹就是任务目录。取消时不建任务。
  ipcMain.handle('task:create-dialog', async () => {
    const options = {
      title: '选择新建任务的文件夹',
      buttonLabel: '在此新建任务',
      properties: ['openDirectory', 'createDirectory'],
    };
    const result = mainWindow
      ? await dialog.showOpenDialog(mainWindow, options)
      : await dialog.showOpenDialog(options);
    if (result.canceled || !result.filePaths?.length) {
      return { ok: false, canceled: true };
    }
    try {
      return await createTaskInFolderOnDisk(result.filePaths[0]);
    } catch (error) {
      return { ok: false, message: describeFailure(error) };
    }
  });
  ipcMain.handle('task:create-in-folder', async (_event, request = {}) => {
    const payload = request && typeof request === 'object' ? request : {};
    const folderPath = typeof request === 'string'
      ? request
      : (typeof payload.folderPath === 'string' ? payload.folderPath : '');
    if (!folderPath.trim()) {
      return { ok: false, message: '新建任务需要选择文件夹' };
    }
    try {
      return await createTaskInFolderOnDisk(folderPath, {
        name: typeof payload.name === 'string' ? payload.name : '',
      });
    } catch (error) {
      return { ok: false, message: describeFailure(error) };
    }
  });
  ipcMain.handle('task:open-folder', async (_event, taskRoot) => {
    try {
      if (typeof taskRoot !== 'string' || !taskRoot.trim()) {
        return { ok: false, message: '还没有当前任务文件夹' };
      }
      const root = path.resolve(taskRoot);
      const stat = fs.statSync(root);
      if (!stat.isDirectory()) {
        return { ok: false, path: root, message: '当前任务路径不是文件夹' };
      }
      openedFolderPaths.push(root);
      if (process.env.RS_AGENT_MOCK_OPEN_PATH === '1') {
        return { ok: true, path: root, mocked: true };
      }
      const error = await shell.openPath(root);
      if (error) {
        return { ok: false, path: root, message: error };
      }
      return { ok: true, path: root };
    } catch (error) {
      return { ok: false, message: describeFailure(error) };
    }
  });
  ipcMain.handle('task:open', async (_event, taskRoot) => {
    try {
      return await openTaskOnDisk(taskRoot);
    } catch (error) {
      return { ok: false, message: describeFailure(error) };
    }
  });
  ipcMain.handle('task:delete', async (_event, taskRoot) => {
    try {
      if (typeof taskRoot !== 'string' || !taskRoot.trim()) {
        return { ok: false, message: '删除任务需要任务路径' };
      }
      return await deleteTaskOnDisk(taskRoot);
    } catch (error) {
      return { ok: false, message: describeFailure(error) };
    }
  });
  // 兼容探针入口：只把已有 task.json 的任务交给 sidecar 打开，普通文件夹直接失败。
  ipcMain.handle('task:import-folder', async (_event, request = {}) => {
    const payload = request && typeof request === 'object' ? request : {};
    const folderPath = typeof request === 'string'
      ? request
      : (typeof payload.folderPath === 'string' ? payload.folderPath : '');
    if (!folderPath.trim()) {
      return { ok: false, message: '导入任务需要选择文件夹' };
    }
    try {
      return await importTaskFolderOnDisk(folderPath, {
        name: typeof payload.name === 'string' ? payload.name : '',
      });
    } catch (error) {
      return { ok: false, message: describeFailure(error) };
    }
  });
  ipcMain.handle('task:open-dialog', async () => {
    // 只打开已经有 task.json 的任务；普通文件夹不再从「打开任务」导入。
    const options = {
      title: '打开任务文件夹',
      properties: ['openDirectory'],
    };
    const result = mainWindow
      ? await dialog.showOpenDialog(mainWindow, options)
      : await dialog.showOpenDialog(options);
    if (result.canceled || !result.filePaths?.length) {
      return { ok: false, canceled: true };
    }
    const folderPath = result.filePaths[0];
    try {
      const metadataPath = path.join(path.resolve(folderPath), 'task.json');
      if (!fs.existsSync(metadataPath)) {
        return {
          ok: false,
          path: path.resolve(folderPath),
          message: `选择的文件夹不是任务（缺少 task.json）：${path.resolve(folderPath)}`,
        };
      }
      return await openTaskOnDisk(folderPath);
    } catch (error) {
      return { ok: false, message: describeFailure(error) };
    }
  });
  ipcMain.handle('conversation:create', async (_event, request = {}) => {
    try {
      const taskRoot = typeof request.taskRoot === 'string' ? request.taskRoot : currentTask?.root;
      if (!taskRoot) {
        return { ok: false, message: '当前没有任务；请先新建任务或打开影像。' };
      }
      return await createConversationOnDisk(taskRoot, request.title);
    } catch (error) {
      return { ok: false, message: describeFailure(error) };
    }
  });
  ipcMain.handle('conversation:list', async (_event, taskRoot) => {
    try {
      return await listConversationsOnDisk(taskRoot);
    } catch (error) {
      return { ok: false, conversations: [], message: describeFailure(error) };
    }
  });
  ipcMain.handle('conversation:get', async (_event, request = {}) => {
    try {
      return await getConversationOnDisk(request.taskRoot, request.conversationId);
    } catch (error) {
      return { ok: false, message: describeFailure(error) };
    }
  });
  ipcMain.handle('conversation:append', async (_event, request = {}) => {
    const taskRoot = typeof request.taskRoot === 'string' && request.taskRoot
      ? request.taskRoot
      : currentTask?.root;
    const conversationId = typeof request.conversationId === 'string'
      ? request.conversationId
      : '';
    if (!taskRoot || !conversationId) {
      return { ok: false, message: '当前没有可写入的对话' };
    }
    try {
      return await appendConversationMessageOnDisk(
        taskRoot,
        conversationId,
        request.role,
        request.content,
      );
    } catch (error) {
      return { ok: false, message: describeFailure(error) };
    }
  });
  ipcMain.handle('conversation:set-cards', async (_event, request = {}) => {
    const taskRoot = typeof request.taskRoot === 'string' && request.taskRoot
      ? request.taskRoot
      : currentTask?.root;
    const conversationId = typeof request.conversationId === 'string'
      ? request.conversationId
      : '';
    if (!taskRoot || !conversationId) {
      return { ok: false, message: '当前没有可写入的对话' };
    }
    try {
      return await setConversationCardsOnDisk(
        taskRoot,
        conversationId,
        request.cards,
        request.writeGeneration,
      );
    } catch (error) {
      return { ok: false, message: describeFailure(error) };
    }
  });
  ipcMain.handle('conversation:delete', async (_event, request = {}) => {
    const taskRoot = typeof request.taskRoot === 'string' && request.taskRoot
      ? request.taskRoot
      : currentTask?.root;
    const conversationId = typeof request.conversationId === 'string'
      ? request.conversationId
      : '';
    if (!taskRoot || !conversationId) {
      return { ok: false, message: '当前没有可删除的对话' };
    }
    try {
      return await deleteConversationOnDisk(taskRoot, conversationId);
    } catch (error) {
      return { ok: false, message: describeFailure(error) };
    }
  });
  ipcMain.handle('preview:read-image', async (_event, imagePath) => (
    readPreviewImageAsDataUrl(imagePath)
  ));
  // 对话真发：渲染进程只给文本与 @ 路径，主进程只转发 sidecar。
  ipcMain.handle('chat:send', async (_event, request = {}) => {
    await probeDelay('chat');
    const taskRoot = typeof request.taskRoot === 'string' && request.taskRoot
      ? request.taskRoot
      : currentTask?.root;
    const conversationId = typeof request.conversationId === 'string'
      ? request.conversationId
      : '';
    const message = typeof request.message === 'string' ? request.message : '';
    if (!taskRoot || !conversationId) {
      return { ok: false, message: '当前没有可发送的对话' };
    }
    try {
      return await chatOnDisk(
        taskRoot,
        conversationId,
        message,
        Array.isArray(request.selectedPaths) ? request.selectedPaths : [],
      );
    } catch (error) {
      return { ok: false, message: describeFailure(error) };
    }
  });
  ipcMain.handle('scene:inspect', async (_event, absolutePath) => {
    await probeDelay('inspect');
    try {
      return await inspectRasterOnDisk(absolutePath);
    } catch (error) {
      return { ok: false, message: describeFailure(error) };
    }
  });
  ipcMain.handle('layer:list', async (_event, request = {}) => {
    // 隐藏窗验收钩子可延迟图层列表，用来复现切任务时 @ 候选的竞态。
    await probeDelay('layers');
    const taskRoot = typeof request.taskRoot === 'string' && request.taskRoot
      ? request.taskRoot
      : currentTask?.root;
    if (!taskRoot) {
      return { ok: false, message: '当前没有任务', files_by_kind: { input: [], results: [], reports: [] } };
    }
    try {
      return await listTaskLayersOnDisk(taskRoot);
    } catch (error) {
      return {
        ok: false,
        task_root: taskRoot,
        files_by_kind: { input: [], results: [], reports: [] },
        message: describeFailure(error),
      };
    }
  });
  ipcMain.handle('layer:register', async (_event, request = {}) => {
    const taskRoot = typeof request.taskRoot === 'string' && request.taskRoot
      ? request.taskRoot
      : currentTask?.root;
    if (!taskRoot) {
      return { ok: false, message: '当前没有任务' };
    }
    try {
      return await registerLayerOnDisk(taskRoot, request.path, {
        displayName: request.displayName,
        role: request.role,
      });
    } catch (error) {
      return { ok: false, message: describeFailure(error) };
    }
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
          task: value?.task,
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

const PROBE_SNAPSHOT_JS = `(() => {
  const visible = (node) => Boolean(node)
    && node.getClientRects().length > 0
    && !node.closest('[hidden]');
  const srcKind = (src) => {
    if (!src) return 'none';
    if (src.startsWith('data:image/')) return 'data-url';
    if (/assets\\/(scene-truecolor|scene-ndvi|overview-truecolor|overview-ndvi)\\.png/.test(src)) return 'sample';
    return 'other';
  };
  const plans = [...document.querySelectorAll('[data-live-plan]')].filter(visible);
  const results = [...document.querySelectorAll('[data-live-result]')].filter(visible);
  const needs = [...document.querySelectorAll('[data-live-needs]')].filter(visible);
  const plan = plans[plans.length - 1] || null;
  const result = results[results.length - 1] || null;
  const need = needs[needs.length - 1] || null;
  const reviewFlag = document.querySelector('.review-flag');
  const resultSrc = document.getElementById('sceneResult')?.getAttribute('src') || '';
  const sceneSrc = document.getElementById('scenePlan')?.getAttribute('src') || '';
  return {
    currentState: document.body.className,
    openState: document.body.dataset.openState || '',
    hasLiveResult: document.body.classList.contains('has-live-result'),
    sceneSrcKind: srcKind(sceneSrc),
    sceneSrcIsSample: srcKind(sceneSrc) === 'sample',
    resultSrcKind: srcKind(resultSrc),
    resultSrcIsSample: srcKind(resultSrc) === 'sample',
    sourcePaneVisible: visible(document.getElementById('sourcePane')),
    resultPaneVisible: visible(document.getElementById('sceneResult')?.closest('.pane')),
    emptyVisible: visible(document.querySelector('.well-empty')),
    failureVisible: visible(document.getElementById('openFailure')),
    failureText: document.getElementById('openFailureText')?.textContent || '',
    planVisible: Boolean(plan),
    planIndex: plan?.dataset.index || '',
    planText: plan?.textContent || '',
    planButton: plan?.querySelector('[data-live-confirm]')?.textContent || '',
    planBands: plan?.querySelector('[data-live-bands]')?.textContent || '',
    planData: plan?.querySelector('[data-live-data]')?.textContent || '',
    resultVisible: Boolean(result),
    resultIndex: result?.dataset.index || '',
    resultText: result?.textContent || '',
    resultStatsText: result?.querySelector('[data-live-stats]')?.textContent || '',
    resultOutputPath: result?.dataset.outputPath || '',
    resultCount: results.length,
    resultCards: results.map((node, index) => ({
      index,
      indexKey: node.dataset.index || '',
      outputPath: node.dataset.outputPath || '',
      text: (node.textContent || '').slice(0, 120),
    })),
    needsVisible: Boolean(need),
    needsReason: need?.dataset.reason || '',
    needsText: need?.textContent || '',
    liveText: document.getElementById('liveTranscript')?.textContent || '',
    reviewFlagVisible: visible(reviewFlag),
    reviewFlagText: reviewFlag?.textContent || '',
    statusText: document.getElementById('statusModel')?.textContent || '',
    modelConfigured: document.body.dataset.modelConfigured === 'true',
    sendDisabled: Boolean(document.getElementById('sendBtn')?.disabled),
    modelDialogVisible: visible(document.getElementById('modelModal')),
    modelFormError: document.getElementById('modelFormError')?.textContent || '',
    modelKeyState: document.getElementById('modelKeyState')?.textContent || '',
    modelApiKeyEmpty: !(document.getElementById('modelApiKeyInput')?.value || ''),
    modelKeyPlaceholder: document.getElementById('modelApiKeyInput')?.placeholder || '',
    modelConfigPath: document.getElementById('modelConfigPath')?.textContent || '',
    liveLayerLabel: document.getElementById('liveLayerLabel')?.textContent || '',
    liveLayerVisible: visible(document.getElementById('liveLayerLabel')),
    liveShelfVisible: visible(document.getElementById('liveResultShelf')),
    liveShelfName: document.getElementById('liveResultName')?.textContent || '',
    liveOverviewVisible: visible(document.getElementById('liveOverviewResult')),
    split: document.getElementById('viewport')?.classList.contains('is-split') || false,
    swipe: document.getElementById('viewport')?.classList.contains('is-swipe') || false,
    compareActive: document.getElementById('viewport')?.classList.contains('is-comparing') || false,
    compareBtnDisabled: Boolean(document.getElementById('compareBtn')?.disabled),
    splitBtnDisabled: Boolean(document.getElementById('splitBtn')?.disabled),
    compareBtnText: document.getElementById('compareBtn')?.textContent || '',
    splitBtnText: document.getElementById('splitBtn')?.textContent || '',
    toastText: document.getElementById('toast')?.textContent || '',
    canvas: window.rsAgentProbe?.canvasState?.() || null,
    zoomLabel: document.getElementById('zoomLabel')?.textContent || '',
    scaleText: document.getElementById('scaleText')?.textContent || '',
    scaleBarWidth: (() => {
      const node = document.getElementById('scaleBar');
      return node ? Math.round(node.getBoundingClientRect().width * 100) / 100 : 0;
    })(),
    overviewBox: (() => {
      const node = document.getElementById('overviewBox');
      if (!node) return null;
      return {
        hidden: Boolean(node.hidden),
        left: node.style.left || '',
        top: node.style.top || '',
        width: node.style.width || '',
        height: node.style.height || '',
      };
    })(),
    compareBtnVisible: visible(document.getElementById('compareBtn')),
    instrLayerSourceVisible: visible(document.getElementById('instrLayerSource')),
    instrLayerSourceText: document.getElementById('instrLayerSource')?.textContent || '',
    previewNoticeVisible: Boolean(document.getElementById('previewFlag')
      && !document.getElementById('previewFlag').hidden),
    previewNoticeText: document.getElementById('previewFlag')?.textContent || '',
    previewNoticeTitle: document.getElementById('previewFlag')?.getAttribute('title') || '',
    sourceLayerNameText: document.getElementById('sourceLayerName')?.textContent || '',
    sourceLayerDescText: document.getElementById('sourceLayerDesc')?.textContent || '',
    canvasFootVisible: visible(document.getElementById('canvasFoot')),
    canvasFootText: document.getElementById('canvasFoot')?.textContent || '',
    workspaceRoot: document.body.dataset.workspaceRoot || '',
    currentTaskId: document.body.dataset.taskId || '',
    currentTaskRoot: document.body.dataset.taskRoot || '',
    currentTaskResultsDir: document.body.dataset.taskResultsDir || '',
    currentConversationId: document.body.dataset.conversationId || '',
    openSourcePath: document.body.dataset.openSourcePath || '',
    openedRasterPath: document.body.dataset.openSourcePath || '',
    viewingRasterPath: document.body.dataset.viewingSourcePath || '',
    previewOnly: document.body.dataset.previewOnly === 'true',
    liveResultRetained: document.body.dataset.liveResultRetained === 'true',
    rightPaneMode: document.body.dataset.rightPaneMode || '',
    folderPaneVisible: visible(document.getElementById('folderPane')),
    canvasPaneVisible: visible(document.getElementById('canvasPane')),
    folderEmptyVisible: visible(document.getElementById('folderEmpty')),
    folderItemCount: document.querySelectorAll('#folderGroups [data-folder-file]').length,
    taskRowCount: document.querySelectorAll('#taskList .task-item').length,
    taskNames: [...document.querySelectorAll('#taskList .task-name')].map((node) => node.textContent || ''),
    currentTaskName: document.querySelector('#taskList .task-row.is-current .task-name')?.textContent || '',
    conversationItems: [...document.querySelectorAll('#taskList [data-conversation-id]')].map((node) => ({
      id: node.dataset.conversationId || '',
      title: node.querySelector('.conversation-name')?.textContent || '',
    })),
    taskListText: document.getElementById('taskList')?.textContent || '',
    taskRailEmptyVisible: visible(document.getElementById('railTasksEmpty')),
    newChatDisabled: Boolean(document.getElementById('newChatBtn')?.disabled),
  };
})()`;

function probeDelay(kind) {
  if (!WORKSPACE_PROBE_PATH) {
    return Promise.resolve();
  }
  const ms = Number(probeDelays[kind]) || 0;
  if (ms <= 0) {
    return Promise.resolve();
  }
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function probeStep(step) {
  if (!mainWindow || mainWindow.isDestroyed()) {
    return { error: '窗口已关闭' };
  }
  const js = mainWindow.webContents;
  if (step.type === 'open') {
    return js.executeJavaScript(
      `(async () => {
        const value = await window.rsAgent.openRaster(${JSON.stringify(step.path)});
        await new Promise((resolve) => setTimeout(resolve, 450));
        return {
          openResult: {
            ok: value?.ok === true,
            fileName: value?.fileName,
            sourcePath: value?.sourcePath,
            resultsDir: value?.resultsDir,
            message: value?.message,
          },
          snapshot: ${PROBE_SNAPSHOT_JS},
        };
      })()`,
    );
  }
  if (step.type === 'intent' || step.type === 'submitIntent') {
    return {
      snapshot: await js.executeJavaScript(
        `window.rsAgentProbe.submitIntent(${JSON.stringify(step.text || '')})`,
      ),
    };
  }
  if (step.type === 'submitComposer') {
    return {
      snapshot: await js.executeJavaScript(
        `window.rsAgentProbe.submitComposer(${JSON.stringify(step.text || '')})`,
      ),
    };
  }
  if (step.type === 'setDelay') {
    for (const kind of ['inspect', 'chat', 'compute', 'layers']) {
      if (step[kind] !== undefined) {
        probeDelays[kind] = Math.max(0, Number(step[kind]) || 0);
      }
    }
    return { delays: { ...probeDelays } };
  }
  if (step.type === 'composerStart') {
    return {
      snapshot: await js.executeJavaScript(
        `window.rsAgentProbe.startComposer(${JSON.stringify(step.text || '')}, ${JSON.stringify(step.options || {})})`,
      ),
    };
  }
  if (step.type === 'confirmStart') {
    return {
      snapshot: await js.executeJavaScript(
        `window.rsAgentProbe.startConfirm(${JSON.stringify(step.options || {})})`,
      ),
    };
  }
  if (step.type === 'actionFinish') {
    return {
      snapshot: await js.executeJavaScript('window.rsAgentProbe.finishAction()'),
    };
  }
  if (step.type === 'wait') {
    // 等待竞态里的延迟 IPC 返回（例如旧任务的 layer:list），不派发任何键鼠。
    // 延迟结束后带回快照，测试无需再调 listMentions（那会重新打开菜单）即可断言可见性。
    const ms = Math.max(0, Number(step.ms) || 0);
    await new Promise((resolve) => setTimeout(resolve, ms));
    return {
      snapshot: await js.executeJavaScript('window.rsAgentProbe.snapshot()'),
    };
  }
  if (step.type === 'listMentions') {
    return {
      snapshot: await js.executeJavaScript(
        `window.rsAgentProbe.listMentions(${JSON.stringify(step.query || '')})`,
      ),
    };
  }
  if (step.type === 'addMention') {
    return {
      snapshot: await js.executeJavaScript(
        `window.rsAgentProbe.addMention(${JSON.stringify(step.path || '')})`,
      ),
    };
  }
  if (step.type === 'removeMention') {
    return {
      snapshot: await js.executeJavaScript(
        `window.rsAgentProbe.removeMention(${JSON.stringify(step.path || '')})`,
      ),
    };
  }
  if (step.type === 'appendMessage') {
    return {
      snapshot: await js.executeJavaScript(
        `window.rsAgentProbe.appendMessage(${JSON.stringify(step.role || 'user')}, ${JSON.stringify(step.content || '')})`,
      ),
    };
  }
  if (step.type === 'inspectRaster') {
    return js.executeJavaScript(
      `window.rsAgentProbe.inspectRaster(${JSON.stringify(step.path || '')})`,
    );
  }
  if (step.type === 'confirm') {
    return {
      snapshot: await js.executeJavaScript('window.rsAgentProbe.confirmPlan()'),
    };
  }
  if (step.type === 'planRole') {
    return {
      snapshot: await js.executeJavaScript(
        `window.rsAgentProbe.setPlanRole(${JSON.stringify(step.options || step)})`,
      ),
    };
  }
  if (step.type === 'hrcfrImage') {
    return {
      snapshot: await js.executeJavaScript(
        `window.rsAgentProbe.setHrcfrImage(${JSON.stringify(step.options || step)})`,
      ),
    };
  }
  if (step.type === 'planIndex') {
    return {
      snapshot: await js.executeJavaScript(
        `window.rsAgentProbe.setPlanIndex(${JSON.stringify(step.options || step)})`,
      ),
    };
  }
  if (step.type === 'planSoilL') {
    return {
      snapshot: await js.executeJavaScript(
        `window.rsAgentProbe.setPlanSoilL(${JSON.stringify(step.options || step)})`,
      ),
    };
  }
  if (step.type === 'planGridConfirm') {
    return {
      snapshot: await js.executeJavaScript(
        `window.rsAgentProbe.setPlanGridConfirm(${JSON.stringify(step.options || step)})`,
      ),
    };
  }
  if (step.type === 'planCalibrationConfirm') {
    return {
      snapshot: await js.executeJavaScript(
        `window.rsAgentProbe.setPlanCalibration(${JSON.stringify(step.options || step)})`,
      ),
    };
  }
  if (step.type === 'computeDirect') {
    return js.executeJavaScript(
      `window.rsAgentProbe.computeDirect(${JSON.stringify(step.request || {})})`,
    );
  }
  if (step.type === 'review') {
    return {
      snapshot: await js.executeJavaScript(
        `window.rsAgentProbe.showReview(${JSON.stringify(step.state || 'result')}, ${JSON.stringify(step.index || 'ndvi')})`,
      ),
    };
  }
  if (step.type === 'command') {
    return {
      snapshot: await js.executeJavaScript(
        `window.rsAgentProbe.runCommand(${JSON.stringify(step.command || '')})`,
      ),
    };
  }
  if (step.type === 'keydown') {
    // 只向页面 document 派发一次 keydown，不经过真实 DISPLAY 键鼠。
    const source = step.options && typeof step.options === 'object' ? step.options : step;
    const keyboard = {
      key: String(source.key || ''),
      ctrlKey: Boolean(source.ctrlKey),
      metaKey: Boolean(source.metaKey),
      altKey: Boolean(source.altKey),
      shiftKey: Boolean(source.shiftKey),
    };
    return js.executeJavaScript(
      `(() => {
        const event = new KeyboardEvent('keydown', {
          ...${JSON.stringify(keyboard)},
          bubbles: true,
          cancelable: true,
        });
        const dispatched = document.dispatchEvent(event);
        return {
          defaultPrevented: event.defaultPrevented,
          dispatched,
          snapshot: ${PROBE_SNAPSHOT_JS},
        };
      })()`,
    );
  }
  if (step.type === 'canvasWheel') {
    return {
      snapshot: await js.executeJavaScript(
        `window.rsAgentProbe.canvasWheel(${JSON.stringify(step.options || {})})`,
      ),
    };
  }
  if (step.type === 'canvasDrag') {
    return {
      snapshot: await js.executeJavaScript(
        `window.rsAgentProbe.canvasDrag(${JSON.stringify(step.options || {})})`,
      ),
    };
  }
  if (step.type === 'swipeDrag') {
    return {
      snapshot: await js.executeJavaScript(
        `window.rsAgentProbe.swipeDrag(${JSON.stringify(step.options || {})})`,
      ),
    };
  }
  if (step.type === 'canvasClick') {
    return {
      snapshot: await js.executeJavaScript(
        `window.rsAgentProbe.canvasClick(${JSON.stringify(step.button || '')})`,
      ),
    };
  }
  if (step.type === 'canvasFit') {
    return {
      snapshot: await js.executeJavaScript('window.rsAgentProbe.canvasFit()'),
    };
  }
  if (step.type === 'taskCreate') {
    return js.executeJavaScript(
      `window.rsAgentProbe.createTask(${JSON.stringify(step.name || '未命名任务')})`,
    );
  }
  if (step.type === 'taskCreateInFolder') {
    return js.executeJavaScript(
      `window.rsAgentProbe.createTaskInFolder(${JSON.stringify(step.path || '')})`,
    );
  }
  if (step.type === 'taskOpen') {
    return js.executeJavaScript(
      `window.rsAgentProbe.openTask(${JSON.stringify(step.taskRoot || '')})`,
    );
  }
  if (step.type === 'taskImportFolder' || step.type === 'taskImport') {
    return js.executeJavaScript(
      `window.rsAgentProbe.importFolder(${JSON.stringify(step.path || '')})`,
    );
  }
  if (step.type === 'taskSelect') {
    return js.executeJavaScript(
      `window.rsAgentProbe.selectTask(${JSON.stringify(step.taskId || '')})`,
    );
  }
  if (step.type === 'taskDelete') {
    return js.executeJavaScript(
      `window.rsAgentProbe.deleteTask(`
        + `${JSON.stringify(step.taskId || '')}, `
        + `${JSON.stringify(step.options || {})})`,
    );
  }
  if (step.type === 'taskList') {
    return js.executeJavaScript('window.rsAgentProbe.listWorkspace()');
  }
  if (step.type === 'conversationCreate') {
    return js.executeJavaScript(
      `window.rsAgentProbe.newChat(${JSON.stringify(step.title || '')})`,
    );
  }
  if (step.type === 'conversationOpen') {
    if (step.title) {
      return js.executeJavaScript(
        `window.rsAgentProbe.openConversationByTitle(${JSON.stringify(step.title)})`,
      );
    }
    return js.executeJavaScript(
      step.conversationId
        ? `window.rsAgentProbe.openConversation(${JSON.stringify(step.conversationId)})`
        : 'window.rsAgentProbe.openFirstConversation()',
    );
  }
  if (step.type === 'conversationList') {
    return js.executeJavaScript('window.rsAgentProbe.listConversations()');
  }
  if (step.type === 'conversationDelete') {
    return js.executeJavaScript(
      `window.rsAgentProbe.deleteConversation(`
        + `${JSON.stringify(step.conversationId || '')}, `
        + `${JSON.stringify(step.title || '')}, `
        + `${JSON.stringify(step.options || {})})`,
    );
  }
  if (step.type === 'chatInfo') {
    return { chatRequests: chatRequests.map((item) => ({ ...item })) };
  }
  if (step.type === 'computeInfo') {
    return {
      computeRequests: computeRequests.map((item) => ({ ...item })),
      hrcfrRequests: hrcfrRequests.map((item) => ({ ...item })),
    };
  }
  if (step.type === 'folderList') {
    return js.executeJavaScript('window.rsAgentProbe.listFolder()');
  }
  if (step.type === 'folderSelect') {
    return js.executeJavaScript(
      `window.rsAgentProbe.selectFolderFile(${JSON.stringify(step.path || '')})`,
    );
  }
  if (step.type === 'folderClick') {
    return js.executeJavaScript(
      `window.rsAgentProbe.folderClick(${JSON.stringify(step.path || '')})`,
    );
  }
  if (step.type === 'folderClickPending') {
    return js.executeJavaScript(
      `window.rsAgentProbe.folderClickPending(${JSON.stringify(step.path || '')})`,
    );
  }
  if (step.type === 'folderWait') {
    return {
      snapshot: await js.executeJavaScript('window.rsAgentProbe.waitFolderIdle()'),
    };
  }
  if (step.type === 'folderCompareToggle' || step.type === 'folderSelectToggle') {
    return {
      snapshot: await js.executeJavaScript(
        `window.rsAgentProbe.toggleFolderCompare(${JSON.stringify(step.path || '')})`,
      ),
    };
  }
  if (step.type === 'folderCompareEnter') {
    return js.executeJavaScript('window.rsAgentProbe.enterFolderCompare()');
  }
  if (step.type === 'folderCompareConfirm') {
    return js.executeJavaScript('window.rsAgentProbe.confirmFolderCompareGrid()');
  }
  if (step.type === 'folderCompareExit') {
    return js.executeJavaScript('window.rsAgentProbe.exitFolderCompare()');
  }
  if (step.type === 'folderCompareMode') {
    return js.executeJavaScript('window.rsAgentProbe.toggleFolderCompareMode()');
  }
  if (step.type === 'folderCompareClear') {
    return {
      snapshot: await js.executeJavaScript('window.rsAgentProbe.clearFolderCompareSelection()'),
    };
  }
  if (step.type === 'rightPane') {
    return {
      snapshot: await js.executeJavaScript(
        `window.rsAgentProbe.setRightPane(${JSON.stringify(step.mode || 'folder')})`,
      ),
    };
  }
  if (step.type === 'viewFolder') {
    await js.executeJavaScript(
      `(() => {
        document.getElementById('viewFolderBtn')?.click();
        return true;
      })()`,
    );
    await new Promise((resolve) => setTimeout(resolve, 150));
    return {
      snapshot: await js.executeJavaScript('window.rsAgentProbe.snapshot()'),
      openedFolderPaths: openedFolderPaths.slice(),
    };
  }
  if (step.type === 'screenshot') {
    const image = await mainWindow.webContents.capturePage();
    const target = path.resolve(String(step.path || ''));
    fs.mkdirSync(path.dirname(target), { recursive: true });
    fs.writeFileSync(target, image.toPNG());
    return { path: target, bytes: fs.statSync(target).size };
  }
  if (step.type === 'preview') {
    return js.executeJavaScript(
      `window.rsAgentProbe.previewRaster(${JSON.stringify(step.path || '')})`,
    );
  }
  if (step.type === 'workspace') {
    return js.executeJavaScript('window.rsAgentProbe.workspaceInfo()');
  }
  if (step.type === 'modelInfo') {
    return js.executeJavaScript('window.rsAgentProbe.modelInfo()');
  }
  if (step.type === 'modelGet') {
    return js.executeJavaScript('window.rsAgentProbe.getModelConfig()');
  }
  if (step.type === 'modelSave') {
    return js.executeJavaScript(
      `window.rsAgentProbe.saveModelConfig(${JSON.stringify(step.config || {})})`,
    );
  }
  if (step.type === 'modelDialogOpen') {
    return js.executeJavaScript('window.rsAgentProbe.openModelDialog()');
  }
  if (step.type === 'modelDialogSave') {
    return js.executeJavaScript(
      `window.rsAgentProbe.saveModelDialog(${JSON.stringify(step.config || {})})`,
    );
  }
  return { error: `未知步骤：${step.type}` };
}

/**
 * 隐藏窗口验收钩子：按 JSON 脚本打开真实夹具、提交意图、确认计算并读取
 * 方案卡/结果卡/画布状态。窗口 show:false，不向 DISPLAY 发送键鼠。
 */
async function runWorkspaceProbe() {
  if (workspaceProbeRunning || !mainWindow || mainWindow.isDestroyed()) {
    return;
  }
  workspaceProbeRunning = true;
  let output = { steps: [], computeRequests };
  try {
    const spec = JSON.parse(fs.readFileSync(WORKSPACE_PROBE_PATH, 'utf8'));
    const steps = Array.isArray(spec.steps) ? spec.steps : [];
    // 等渲染进程完成首次工作区枚举，避免探针刚建的任务被启动时的空列表覆盖。
    try {
      await mainWindow.webContents.executeJavaScript(
        'window.rsAgentWorkspaceReady || Promise.resolve(false)',
      );
    } catch {
      // 初始工作区读取失败不阻塞后续探针步骤。
    }
    const results = [];
    for (const step of steps) {
      let value = null;
      try {
        value = await probeStep(step);
      } catch (error) {
        value = { error: describeFailure(error) };
      }
      results.push({ step, ...value });
    }
    output = {
      steps: results,
      computeRequests,
      hrcfrRequests,
      chatRequests,
      openedFolderPaths: openedFolderPaths.slice(),
      currentTaskId: currentTask?.task_id || '',
      currentTaskName: currentTask?.name || '',
      openedRasterPath: openedRaster?.sourcePath || '',
    };
  } catch (error) {
    output = {
      error: describeFailure(error),
      computeRequests,
      hrcfrRequests,
      chatRequests,
      openedFolderPaths: openedFolderPaths.slice(),
      currentTaskId: currentTask?.task_id || '',
      currentTaskName: currentTask?.name || '',
      openedRasterPath: openedRaster?.sourcePath || '',
    };
  }
  // 探针输出可能很大；先等 stdout 把整行写完再退出，避免 JSON 被截断。
  await new Promise((resolve) => {
    process.stdout.write(`WORKSPACE_RESULT ${JSON.stringify(output)}\n`, resolve);
  });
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
    if (OPEN_PROBE_PATH || WORKSPACE_PROBE_PATH) {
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
    ensureCurrentTaskRestored().catch(() => {});
    if (OPEN_PROBE_PATH) {
      runOpenProbe();
    } else if (WORKSPACE_PROBE_PATH) {
      runWorkspaceProbe();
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
  // 启动时补环境：进程环境 > 用户配置 > 仓库 .env（后两者都只补缺失）。
  modelConfigPath = resolveModelConfigPath();
  loadStartupEnvironment({
    environ: process.env,
    projectEnvPath: resolveProjectEnvPath(),
    userEnvPath: modelConfigPath,
  });

  Menu.setApplicationMenu(null);
  if (!SMOKE_TEST) {
    // 只注入本进程真实存在的代理变量；没有代理时不伪造任何值。
    sidecar = createSidecar({
      pythonPath: resolvePython(),
      env: { ...process.env, ...proxyEnvironment(process.env) },
    });
    sidecar.onStatusChange((status) => {
      console.log(`[sidecar] ${status.state}: ${status.detail}`);
      broadcastSidecarStatus(status);
      if (status.state === 'ready' && status.port) {
        ensureCurrentTaskRestored().catch(() => {});
      }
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
