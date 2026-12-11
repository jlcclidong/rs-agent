'use strict';

(() => {
  const bridge = window.rsAgent || null;
  const stateApi = window.rsAgentStates;
  const intentApi = window.rsAgentIntent;
  const STATES = stateApi.STATES;
  const LABELS = stateApi.LABELS;
  // 结果快视图的色带名转成用户能看懂的中文；新 ramp 回退显示原始名。
  const RAMP_LABELS = {
    vegetation: '植被',
    water: '水体',
    heat: '热力',
    rdylgn: 'RdYlGn',
  };

  function formatRangeValue(value) {
    const number = Number(value);
    if (!Number.isFinite(number)) {
      return '';
    }
    return Number.isInteger(number) ? String(number) : String(Number(number.toFixed(3)));
  }

  function resultRampChipText(name, ramp, vmin, vmax) {
    const label = RAMP_LABELS[ramp] || ramp || '';
    const low = formatRangeValue(vmin);
    const high = formatRangeValue(vmax);
    const range = low && high ? ` · [${low},${high}]` : '';
    return `伪彩色 · ${name}${label ? ` · ${label}` : ''}${range}`;
  }

  function rampColorbarSrc(ramp) {
    if (ramp === 'water') {
      return 'assets/water-colorbar.png';
    }
    if (ramp === 'heat') {
      return 'assets/heat-colorbar.png';
    }
    return 'assets/ndvi-colorbar.png';
  }

  /** 从快视图的 stretch_limits 取实际拉伸区间；旧的单层数组也兼容。 */
  function resolveStretchRange(stretchLimits) {
    if (!Array.isArray(stretchLimits) || !stretchLimits.length) {
      return null;
    }
    const first = stretchLimits[0];
    const pair = Array.isArray(first) ? first : stretchLimits;
    if (!Array.isArray(pair) || pair.length < 2) {
      return null;
    }
    const low = Number(pair[0]);
    const high = Number(pair[1]);
    if (!Number.isFinite(low) || !Number.isFinite(high) || high <= low) {
      return null;
    }
    return { low, high };
  }

  function rampTickValues(stats, vmin, vmax, stretchLimits) {
    const stretch = resolveStretchRange(stretchLimits);
    const hasFixed = Number.isFinite(Number(vmin)) && Number.isFinite(Number(vmax));
    const low = stretch
      ? stretch.low
      : (hasFixed ? Number(vmin) : Number(stats?.min));
    const high = stretch
      ? stretch.high
      : (hasFixed ? Number(vmax) : Number(stats?.max));
    if (!Number.isFinite(low) || !Number.isFinite(high)) {
      return [];
    }
    return [low, low + (high - low) / 3, low + ((high - low) * 2) / 3, high];
  }

  const body = document.body;
  const inspect = document.getElementById('inspect');
  const resizer = document.getElementById('resizer');
  const viewport = document.getElementById('viewport');
  const toastEl = document.getElementById('toast');
  const composerInput = document.getElementById('composerInput');
  const homeTitle = document.getElementById('homeTitle');
  const statusbar = document.getElementById('statusbar');
  const statusModel = document.getElementById('statusModel');
  const sendBtn = document.getElementById('sendBtn');
  const modelModal = document.getElementById('modelModal');
  const modelForm = document.getElementById('modelForm');
  const modelInput = document.getElementById('modelInput');
  const modelBaseUrlInput = document.getElementById('modelBaseUrlInput');
  const modelApiKeyInput = document.getElementById('modelApiKeyInput');
  const modelProxyCheck = document.getElementById('modelProxyCheck');
  const modelKeyState = document.getElementById('modelKeyState');
  const modelConfigPath = document.getElementById('modelConfigPath');
  const modelFormError = document.getElementById('modelFormError');
  const modelSubmit = document.getElementById('modelSubmit');
  const zoomLabel = document.getElementById('zoomLabel');
  const hudResolution = document.getElementById('hudResolution');
  const previewFlag = document.getElementById('previewFlag');
  const scaleReadout = document.getElementById('scaleReadout');
  const scaleBar = document.getElementById('scaleBar');
  const scaleText = document.getElementById('scaleText');
  const overview = document.getElementById('overview');
  const overviewBox = document.getElementById('overviewBox');
  const instrLayerSource = document.getElementById('instrLayerSource');
  const scenePlan = document.getElementById('scenePlan');
  const sceneResult = document.getElementById('sceneResult');
  const splitBtn = document.getElementById('splitBtn');
  const compareBtn = document.getElementById('compareBtn');
  const aboutModal = document.getElementById('aboutModal');
  const aboutSidecar = document.getElementById('aboutSidecar');
  const aboutState = document.getElementById('aboutState');
  const aboutEnv = document.getElementById('aboutEnv');
  const liveTranscript = document.getElementById('liveTranscript');
  const sourcePane = document.getElementById('sourcePane');
  const sourcePaneName = document.getElementById('sourcePaneName');
  const resultPane = document.getElementById('resultPane');
  const swipeDivider = document.getElementById('swipeDivider');
  const swipeHandle = document.getElementById('swipeHandle');
  const swipeLabels = document.getElementById('swipeLabels');
  const liveLayerLabel = document.getElementById('liveLayerLabel');
  const liveResultPaneName = document.getElementById('liveResultPaneName');
  const liveRamp = document.getElementById('liveRamp');
  const liveRampImg = document.getElementById('liveRampImg');
  const liveRampTicks = document.getElementById('liveRampTicks');
  const liveOverviewResult = document.getElementById('liveOverviewResult');
  const liveOverviewResultImg = document.getElementById('liveOverviewResultImg');
  const overviewSourceBox = document.getElementById('overviewSourceBox');
  const liveResultShelf = document.getElementById('liveResultShelf');
  const liveResultThumb = document.getElementById('liveResultThumb');
  const liveResultName = document.getElementById('liveResultName');
  const liveResultDesc = document.getElementById('liveResultDesc');
  const canvasResultInfo = document.getElementById('canvasResultInfo');
  const canvasResultInfoTable = document.getElementById('canvasResultInfoTable');
  const canvasFoot = document.getElementById('canvasFoot');
  const folderPane = document.getElementById('folderPane');
  const canvasPane = document.getElementById('canvasPane');
  const folderTab = document.getElementById('folderTab');
  const canvasTab = document.getElementById('canvasTab');
  const folderGroups = document.getElementById('folderGroups');
  const folderEmpty = document.getElementById('folderEmpty');
  const folderResultHeadEmpty = document.getElementById('folderResultHeadEmpty');
  const folderResultCountEmpty = document.getElementById('folderResultCountEmpty');
  const folderTaskLabel = document.getElementById('folderTaskLabel');
  const folderRefreshBtn = document.getElementById('folderRefreshBtn');
  const canvasLoading = document.getElementById('canvasLoading');
  const canvasLoadingText = document.getElementById('canvasLoadingText');
  const folderCompareDock = document.getElementById('folderCompareDock');
  const folderCompareCount = document.getElementById('folderCompareCount');
  const folderCompareHint = document.getElementById('folderCompareHint');
  const folderCompareSelectionText = document.getElementById('folderCompareSelectionText');
  const folderCompareGridNotice = document.getElementById('folderCompareGridNotice');
  const folderCompareBtn = document.getElementById('folderCompareBtn');
  const folderCompareConfirmBtn = document.getElementById('folderCompareConfirmBtn');
  const folderCompareClearBtn = document.getElementById('folderCompareClearBtn');
  const folderCompareDockExitBtn = document.getElementById('folderCompareDockExitBtn');
  const folderCompareModeBtn = document.getElementById('folderCompareModeBtn');
  const folderCompareExitBtn = document.getElementById('folderCompareExitBtn');
  const swipeLabelLeft = document.getElementById('swipeLabelLeft');
  const swipeLabelRight = document.getElementById('swipeLabelRight');
  const viewFolderBtn = document.getElementById('viewFolderBtn');
  const taskListEl = document.getElementById('taskList');
  const railTasksEmpty = document.getElementById('railTasksEmpty');
  const newChatBtn = document.getElementById('newChatBtn');
  const mentionChips = document.getElementById('mentionChips');
  const mentionMenu = document.getElementById('mentionMenu');
  const taskModal = document.getElementById('taskModal');
  const taskForm = document.getElementById('taskForm');
  const taskNameInput = document.getElementById('taskNameInput');
  const taskWorkspaceHint = document.getElementById('taskWorkspaceHint');
  const taskModalClose = document.getElementById('taskModalClose');
  const taskCancel = document.getElementById('taskCancel');
  const taskSubmit = document.getElementById('taskSubmit');

  let currentState = stateApi.DEFAULT_STATE;
  // NDVI / NDWI 共用 plan / plan-bands 状态，用指数模式决定展示哪张方案卡。
  let indexMode = 'ndvi';
  let toastTimer = null;
  let sidecarStatus = null;
  // 模型只记录主进程给的已配置/未配置摘要，不在渲染进程读取密钥，也不碰 .env。
  let modelConfigured = false;
  let modelApiKeyConfigured = false;
  let modelConfigSaving = false;
  let dragStart = null;
  // 刚打开的真实栅格；为空表示仍是评审示意态。打开失败时单独记录原因。
  // openedRaster 只是「文件 → 打开影像」确认过的开算来源；文件夹点选不能写这里。
  let openedRaster = null;
  // 画布当前展示的预览对象，可能来自文件夹点选，不等同于开算来源。
  let viewingRaster = null;
  let previewOnly = false;
  let openFailure = null;
  // 只有用户确认方案并计算成功后，才记录这次真实结果。
  let liveResult = null;
  let liveCompare = false;
  // 对比模式与滑动分割线比例；比例限制对齐旧桌面 SwipeComparisonView 的 0.05–0.95。
  let compareMode = 'split';
  let swipeRatio = 0.5;
  let swipeDragging = false;
  let swipePointerId = null;
  const SWIPE_MIN = 0.05;
  const SWIPE_MAX = 0.95;
  // 右栏是「文件夹 / 核对画布」两个全高视图之一，默认停在文件夹页。
  let rightPaneMode = 'folder';
  let folderListing = null;
  let folderLoading = false;
  let folderLoadPromise = null;
  let folderLoadTaskId = '';
  let folderLoadTaskRoot = '';
  // 文件夹点选预览：点击后立刻切画布并显示加载动画，只允许最后一次点击落地。
  let folderPreviewSeq = 0;
  let folderPreviewLoading = false;
  let folderPreviewLoadingPath = '';
  // 文件夹两景对比是独立入口：勾选最多两幅，退出后保留勾选；
  // 与「与来源对比」共用分屏/滑动外观，但不读写 liveResult 和 openedRaster。
  let folderCompareSelection = [];
  let folderComparePending = null;
  let folderCompare = null;
  const folderPreviewCache = new Map();
  let planCounter = 0;
  const pendingPlans = new Map();
  // 同一任务内按 conversation_id 缓存对话流 DOM 与待确认方案。
  // 切走时把整段对话（含方案卡 / 结果卡）移入 DocumentFragment，切回时原样挂回；
  // 这样不依赖 conversations.py 的磁盘纯文本，也不会丢按钮与 plan 的绑定。
  const conversationLiveCache = new Map();
  // 工作区 / 任务 / 对话只保存 sidecar 返回的 DTO；渲染进程不写任务 JSON。
  let workspaceRoot = '';
  let tasks = [];
  let currentTask = null;
  let currentConversation = null;
  let workspaceLoaded = false;
  let workspaceLoading = false;
  let workspaceReadyPromise = null;
  const expandedTaskIds = new Set();
  const taskConversations = new Map();
  // @ 引用只保存当前任务内真实文件；芯片命中的路径在发送时注入对话/方案卡。
  let mentionPaths = [];
  let mentionCandidates = [];
  let mentionTaskId = '';
  let mentionLoading = false;
  // 每次失效递增；异步 listTaskLayers 返回时用它判断结果是否已过期。
  let mentionGeneration = 0;
  let mentionLoadPromise = null;
  let mentionLoadScope = null;
  // 菜单是否仍应打开：切任务 / Esc / 发送等会把它置假。
  // 异步加载晚返回时据此拒绝把已关掉的菜单重新打开、画成空列表。
  let mentionMenuWanted = false;
  let chatSending = false;
  // 最近一次由回车、发送按钮或方案卡按钮触发的异步动作；隐藏窗探针用它等待完成。
  let liveActionPromise = Promise.resolve();
  // 对话流里的「工作中」只有这三个阶段，文案固定，结束后必须被替换。
  const WORKING_LABELS = {
    plan: '准备方案',
    model: '等待模型',
    compute: '计算中',
  };
  const SAMPLE_SCENE_SRC = 'assets/scene-truecolor.png';
  const SAMPLE_RESULT_SRC = 'assets/scene-ndvi.png';
  const SAMPLE_OVERVIEW_SRC = 'assets/overview-truecolor.png';
  const canvasViewApi = window.rsAgentCanvasView;
  // 落盘代数与活结果缓存快照的纯逻辑放在可 require 的小模块里，便于 node:test 覆盖。
  const persistCardsApi = window.rsAgentPersistCards;
  // 预览尺寸信息只用来诚实标注「预览 / 非原始分辨率」，不参与缩放计算。
  let previewNotice = null;

  function clamp(value, min, max) {
    return Math.min(max, Math.max(min, value));
  }

  // 缩放 / 平移 / 适应基准都集中在 canvas-view.js；左右 pane 与结果图共用。
  const canvasView = canvasViewApi.createCanvasView({
    viewport,
    images: () => [scenePlan, sceneResult],
    label: zoomLabel,
    // 分割线命中区优先给滑动对比；对齐 Qt 的 _hit_split / HANDLE 语义。
    ignorePan: (event) => Boolean(event.target?.closest?.('[data-swipe-handle]')),
    // 比例尺和鹰眼框都跟着当前画布缩放/平移实时更新。
    onChange: (state) => updateCanvasOverlays(state),
  });
  const ZOOM_STEP = canvasViewApi.ZOOM_STEP;
  scenePlan?.addEventListener('load', () => updateCanvasOverlays(canvasView.getState()));
  sceneResult?.addEventListener('load', () => updateCanvasOverlays(canvasView.getState()));
  window.addEventListener('resize', () => updateCanvasOverlays(canvasView.getState()));

  function readInitialState() {
    const query = new URLSearchParams(window.location.search);
    const queryState = query.get('state');
    if (STATES.includes(queryState)) {
      return queryState;
    }
    const rawHash = window.location.hash.replace(/^#/, '');
    if (rawHash.startsWith('state=')) {
      const hashState = new URLSearchParams(rawHash).get('state');
      if (STATES.includes(hashState)) {
        return hashState;
      }
    } else if (STATES.includes(rawHash)) {
      return rawHash;
    }
    return stateApi.DEFAULT_STATE;
  }

  function readInitialIndex() {
    const query = new URLSearchParams(window.location.search);
    const value = query.get('index');
    return value === 'ndwi' ? 'ndwi' : 'ndvi';
  }

  function matchesIndex(node) {
    return !node.dataset.index || node.dataset.index === indexMode;
  }

  function hasCanvasRaster() {
    return Boolean(openedRaster || viewingRaster);
  }

  function isOpenedView() {
    // 文件夹点选只更新 viewingRaster；画布可以显示它，但它不是开算来源。
    return hasCanvasRaster() && currentState === 'empty';
  }

  function nodeMatchesState(node, state) {
    const spec = node.dataset.states;
    if (!spec) {
      return true;
    }
    // opened 不是六个评审状态之一，不能被 normalizeState 归到 empty。
    if (state === 'opened') {
      return String(spec).split(/\s+/).includes('opened');
    }
    return stateApi.stateMatches(spec, state);
  }

  function applyStateVisibility() {
    // 已打开真实文件、文件夹预览或两景对比时复用 empty 状态外壳，但用 opened 令牌显示画布，
    // 避免把真实影像塞进 plan/result 等评审示意态。
    const comparingFolder = folderCompareActive();
    const effectiveState = (comparingFolder || isOpenedView()) ? 'opened' : currentState;
    document.querySelectorAll('[data-states], [data-index]').forEach((node) => {
      const stateOk = nodeMatchesState(node, effectiveState);
      // 活方案卡和结果卡都是对话流里的历史记录：换指数、第二景开算或打开别的影像时
      // 都要保留可回看，不能再按当前 indexMode 把它们隐藏。评审示意的静态 data-index
      // 轮次没有 data-live-plan，仍按指数切换。
      const isLiveCard = node.hasAttribute('data-live-result')
        || node.hasAttribute('data-live-plan');
      node.hidden = !stateOk || (!isLiveCard && !matchesIndex(node));
    });

    // 显示芯片不再挂在 data-states 上：真实打开时由画布决定真彩/结果，
    // 评审态按原来的 nomodel / plan 显示，其余状态隐藏。
    const displayChipNode = document.getElementById('displayChip');
    if (displayChipNode && !isOpenedView()) {
      displayChipNode.hidden = !(
        currentState === 'nomodel'
        || currentState === 'plan'
        || currentState === 'plan-bands'
      );
    }
    const failureNode = document.getElementById('openFailure');
    const showFailure = Boolean(openFailure)
      && !openedRaster
      && currentState === 'empty'
      && !comparingFolder;
    if (failureNode) {
      failureNode.hidden = !showFailure;
    }
    // 空态提示只应出现在真正的空态；打开影像、预览或两景对比时不能重新叠在画布上。
    const emptyNode = document.querySelector('.well-empty');
    if (emptyNode) {
      emptyNode.hidden = comparingFolder || showFailure || isOpenedView() || currentState !== 'empty';
    }
    // 底部图层条只在真实影像或评审示意态显示；产品空态不保留打包的长春图层。
    if (canvasFoot) {
      canvasFoot.hidden = currentState === 'empty' && !hasCanvasRaster() && !comparingFolder;
    }
    updateLiveResultChrome();
    // 两景对比时结果侧在 opened 外壳下默认隐藏，必须显式恢复左右两栏与名称。
    if (comparingFolder) {
      if (sourcePane) {
        sourcePane.hidden = false;
      }
      if (resultPane) {
        resultPane.hidden = false;
      }
      if (sourcePaneName) {
        sourcePaneName.hidden = false;
      }
      if (resultPaneName) {
        resultPaneName.hidden = false;
      }
    }
    canvasView.refresh();
  }

  /**
   * 对比只认「本次结果写入时」的来源快照；当前打开/预览的图层不能改写来源侧。
   */
  function liveCompareAvailable() {
    return Boolean(liveResult) && isOpenedView() && !previewOnly;
  }

  function reviewCompareAvailable() {
    return !liveResult && (currentState === 'result' || currentState === 'compare');
  }

  function compareIsActive() {
    if (folderCompareActive()) {
      return true;
    }
    return liveCompareAvailable() ? liveCompare : currentState === 'compare';
  }

  function applySwipeRatio(value) {
    const next = Number(value);
    swipeRatio = clamp(Number.isFinite(next) ? next : 0.5, SWIPE_MIN, SWIPE_MAX);
    viewport?.style.setProperty('--swipe-ratio', `${(swipeRatio * 100).toFixed(2)}%`);
    if (swipeDivider) {
      swipeDivider.setAttribute('aria-valuenow', String(Math.round(swipeRatio * 100)));
    }
    return swipeRatio;
  }

  function resetSwipeRatio() {
    swipeDragging = false;
    swipePointerId = null;
    applySwipeRatio(0.5);
  }

  function applyCompareSourceSnapshot() {
    if (!liveResult) {
      return false;
    }
    const snapshot = liveResult.sourcePreviewDataUrl || '';
    if (!snapshot) {
      scenePlan.dataset.compareSource = 'missing';
      return false;
    }
    if (scenePlan.getAttribute('src') !== snapshot) {
      scenePlan.src = snapshot;
    }
    scenePlan.alt = `${liveResult.sourceName || '来源影像'} 的来源快照`;
    scenePlan.dataset.compareSource = 'snapshot';
    if (sourcePaneName) {
      sourcePaneName.hidden = false;
      sourcePaneName.textContent = `来源快照 · ${liveResult.sourceName || '原影像'}`;
    }
    return true;
  }

  function restoreCanvasSource() {
    if (!liveResult) {
      return;
    }
    const current = viewingRaster || openedRaster;
    const source = current?.previewDataUrl || '';
    if (!source) {
      return;
    }
    if (scenePlan.getAttribute('src') !== source) {
      scenePlan.src = source;
    }
    scenePlan.alt = `${current.fileName || '当前影像'} 的快视图`;
    scenePlan.dataset.compareSource = 'current';
    if (sourcePaneName && !liveCompare) {
      sourcePaneName.textContent = '真彩';
    }
  }

  /**
   * 结果卡上的「与来源对比」从文件夹预览回到本次结果：
   * 清掉 previewOnly，把来源侧恢复成开算时冻结的那份快照，不用刚点开的另一景。
   */
  function resumeLiveResultCanvas() {
    if (!liveResult) {
      return false;
    }
    previewOnly = false;
    body.dataset.previewOnly = '';
    clearPreviewResultInfo();
    const sourcePath = liveResult.sourceLayerId || '';
    if (sourcePath
      && openedRaster
      && mentionPathKey(openedRaster.sourcePath) === mentionPathKey(sourcePath)) {
      viewingRaster = openedRaster;
    } else if (sourcePath) {
      viewingRaster = {
        sourcePath,
        fileName: liveResult.sourceName || baseName(sourcePath),
        previewDataUrl: liveResult.sourcePreviewDataUrl || '',
        scene: planSceneFor(liveResult.plan, sourcePath) || liveResult.plan?.scene || null,
      };
    } else if (openedRaster) {
      viewingRaster = openedRaster;
    }
    if (viewingRaster) {
      body.classList.add('has-opened-raster');
      body.dataset.openState = 'opened';
      body.dataset.viewingSourcePath = viewingRaster.sourcePath || '';
    }
    if (viewingRaster?.previewDataUrl) {
      applyCanvasRaster(viewingRaster);
    }
    updateLiveResultChrome();
    applyStateVisibility();
    updateStatusLine();
    setRightPaneMode('canvas', { refresh: false });
    return true;
  }

  function updateCompareButtons() {
    // 两景对比期间专用按钮接管画布；沿用「与来源对比」的两个按钮会混淆语义，
    // 先禁用，退出影像对比后按 liveResult / 评审态自动恢复。
    if (folderCompareActive()) {
      if (compareBtn) {
        compareBtn.disabled = true;
        compareBtn.textContent = '对比';
        compareBtn.setAttribute('aria-pressed', 'false');
        compareBtn.title = '正在对比两幅勾选影像；请用「退出影像对比」结束';
      }
      if (splitBtn) {
        splitBtn.disabled = true;
        splitBtn.textContent = '分屏';
        splitBtn.setAttribute('aria-pressed', 'false');
        splitBtn.title = '正在对比两幅勾选影像';
      }
      return;
    }
    const live = liveCompareAvailable();
    const review = reviewCompareAvailable();
    const canCompare = live || review;
    const active = live ? liveCompare : currentState === 'compare';
    if (compareBtn) {
      compareBtn.disabled = !canCompare;
      compareBtn.textContent = active ? '退出对比' : '对比';
      compareBtn.setAttribute('aria-pressed', active ? 'true' : 'false');
      compareBtn.title = canCompare
        ? (active ? '退出对比' : (live ? '与本次结果的来源快照对比' : '查看评审分屏示意'))
        : '开算后才能与来源快照对比';
    }
    if (splitBtn) {
      splitBtn.disabled = !canCompare;
      if (!live) {
        // 评审示意仍是原来的分屏入口，保留「退出分屏」文案。
        splitBtn.textContent = currentState === 'compare' ? '退出分屏' : '分屏';
        splitBtn.title = canCompare ? '切换评审分屏示意' : '开算后才能对比';
      } else {
        splitBtn.textContent = active
          ? (compareMode === 'swipe' ? '滑动' : '分屏')
          : '分屏';
        splitBtn.title = active
          ? `当前${compareMode === 'swipe' ? '滑动' : '分屏'}，点击切换为${compareMode === 'swipe' ? '分屏' : '滑动'}`
          : '进入分屏对比';
      }
      splitBtn.setAttribute('aria-pressed', active ? 'true' : 'false');
    }
  }

  function syncCompareChrome() {
    // 文件夹两景对比与「与来源对比」共用 is-split / is-swipe 外观，
    // 但图片、名称、滑动标签由独立的 folderCompare 快照驱动。
    if (folderCompareActive()) {
      applyFolderCompareChrome();
      updateCompareButtons();
      return;
    }
    if (swipeLabelLeft) {
      swipeLabelLeft.textContent = '结果';
    }
    if (swipeLabelRight) {
      swipeLabelRight.textContent = '来源快照';
    }
    const live = liveCompareAvailable();
    const active = live ? liveCompare : currentState === 'compare';
    const mode = active ? compareMode : 'split';
    const split = active && mode === 'split';
    const swipe = active && mode === 'swipe';
    viewport?.classList.toggle('is-comparing', active);
    viewport?.classList.toggle('is-split', split);
    viewport?.classList.toggle('is-swipe', swipe);
    if (swipeDivider) {
      swipeDivider.hidden = !swipe;
    }
    if (swipeLabels) {
      swipeLabels.hidden = !swipe;
    }
    if (swipe) {
      applySwipeRatio(swipeRatio);
    }
    if (live && active) {
      applyCompareSourceSnapshot();
    } else if (liveResult && !previewOnly) {
      restoreCanvasSource();
    }
    updateCompareButtons();
  }

  function enterCompare(mode = 'split') {
    // 两个入口语义独立：进入来源对比前先退出两景对比，但不删除勾选或 liveResult。
    if (folderCompareActive()) {
      exitFolderCompare({ silent: true });
    }
    compareMode = mode === 'swipe' ? 'swipe' : 'split';
    // 文件夹点选预览把 previewOnly 置真时，结果卡入口先回到本次结果再对比。
    if (liveResult && previewOnly) {
      resumeLiveResultCanvas();
    }
    if (liveCompareAvailable()) {
      if (!liveResult.sourcePreviewDataUrl) {
        showToast('本次结果没有可用的来源快视图，暂时不能对比');
        return false;
      }
      liveCompare = true;
      updateLiveResultChrome();
      fitCanvas();
      showToast(compareMode === 'swipe' ? '已进入滑动对比' : '已进入分屏核对');
      return true;
    }
    if (reviewCompareAvailable()) {
      setState('compare', { updateUrl: false });
      showToast(compareMode === 'swipe' ? '已进入滑动对比（评审示意）' : '已进入分屏核对（评审示意）');
      return true;
    }
    showToast('开算之后才能与来源快照对比');
    return false;
  }

  function exitCompare() {
    if (folderCompareActive()) {
      return exitFolderCompare();
    }
    if (liveCompareAvailable()) {
      liveCompare = false;
      compareMode = 'split';
      updateLiveResultChrome();
      showToast('已退出分屏');
      return true;
    }
    if (currentState === 'compare') {
      compareMode = 'split';
      setState('result', { updateUrl: false });
      showToast('已退出分屏');
      return true;
    }
    return false;
  }

  function toggleCompare(mode = compareMode) {
    // 两景对比中点「与来源对比」应一次进入来源对比，不要停在只退出。
    if (folderCompareActive()) {
      return enterCompare(mode);
    }
    return compareIsActive() ? exitCompare() : enterCompare(mode);
  }

  function toggleCompareMode() {
    if (folderCompareActive()) {
      return toggleFolderCompareMode();
    }
    if (!compareIsActive()) {
      return enterCompare('split');
    }
    compareMode = compareMode === 'swipe' ? 'split' : 'swipe';
    applyStateVisibility();
    showToast(compareMode === 'swipe' ? '已切换到滑动对比' : '已切换到分屏对比');
    return true;
  }

  // ---------- 文件夹两景多选对比（与「与来源对比」独立） ----------
  function folderCompareActive() {
    return folderCompare?.active === true;
  }

  /** 只从已合并的文件夹列表里找栅格；已登记图层同样可以参与对比。 */
  function folderRasterEntries() {
    if (!currentTask) {
      return [];
    }
    const merged = mergedFolderEntries();
    return ['input', 'results', 'reports']
      .flatMap((kind) => merged[kind])
      .filter((file) => Boolean(file?.path) && file.is_raster === true);
  }

  function folderCompareSelectionHas(filePath) {
    const key = mentionPathKey(filePath);
    return Boolean(key) && folderCompareSelection.some(
      (item) => mentionPathKey(item.path) === key,
    );
  }

  function findFolderRasterEntry(filePath) {
    const key = mentionPathKey(filePath);
    if (!key) {
      return null;
    }
    return folderRasterEntries().find(
      (file) => mentionPathKey(file.path) === key,
    ) || null;
  }

  function folderCompareEntry(file) {
    return {
      path: file.path,
      name: file.name || baseName(file.path),
      is_raster: true,
      registered: file.registered === true,
    };
  }

  /** 勾选列表随目录刷新自动清理已不存在的文件，避免拿旧路径进入对比。 */
  function pruneFolderCompareSelection() {
    const available = new Set(
      folderRasterEntries().map((file) => mentionPathKey(file.path)),
    );
    const next = folderCompareSelection.filter(
      (item) => available.has(mentionPathKey(item.path)),
    );
    if (next.length !== folderCompareSelection.length) {
      folderCompareSelection = next;
      folderComparePending = null;
    }
  }

  function resetFolderCompareSelection() {
    folderCompareSelection = [];
    folderComparePending = null;
    folderCompare = null;
    folderPreviewCache.clear();
    body.classList.remove('folder-compare-active');
    renderFolderCompareDock();
  }

  function toggleFolderCompareSelection(filePath, selected) {
    const entry = findFolderRasterEntry(filePath);
    if (!entry) {
      return false;
    }
    const key = mentionPathKey(entry.path);
    const currently = folderCompareSelectionHas(key);
    const wanted = selected === undefined ? !currently : selected === true;
    if (wanted === currently) {
      renderFolderCompareDock();
      return true;
    }
    if (wanted) {
      if (folderCompareSelection.length >= 2) {
        renderFolderCompareDock();
        showToast('最多勾选两幅影像；先取消一幅再勾选');
        return false;
      }
      folderCompareSelection = [...folderCompareSelection, folderCompareEntry(entry)];
    } else {
      folderCompareSelection = folderCompareSelection.filter(
        (item) => mentionPathKey(item.path) !== key,
      );
    }
    // 换勾选后旧的网格确认不再代表当前组合。
    folderComparePending = null;
    renderFolderCompareDock();
    return true;
  }

  function clearFolderCompareSelection() {
    if (folderCompareActive()) {
      exitFolderCompare({ silent: true });
    }
    folderCompareSelection = [];
    folderComparePending = null;
    folderPreviewCache.clear();
    renderFolderListing();
    renderFolderCompareDock();
    showToast('已清空影像对比勾选');
  }

  /** 从预览/打开结果里取只读文件头；不读取像元。 */
  function previewResultMetadata(result) {
    const files = Array.isArray(result?.scene?.files) ? result.scene.files : [];
    const file = files.find((item) => item?.metadata) || files[0];
    return file?.metadata || result?.scene?.metadata || null;
  }

  /** 画布当前一景可作为两景对比的另一侧；不改变 openedRaster。 */
  function currentCanvasCompareEntry() {
    const current = viewingRaster || openedRaster;
    if (!current?.sourcePath || !current.previewDataUrl) {
      return null;
    }
    return {
      path: current.sourcePath,
      name: current.fileName || baseName(current.sourcePath),
      previewDataUrl: current.previewDataUrl,
      metadata: previewResultMetadata(current),
      fromCanvas: true,
      is_raster: true,
    };
  }

  /**
   * 两景候选：勾满两幅时直接用勾选顺序；只勾一幅时允许叠加当前画布影像。
   * 两幅勾选优先，避免画布恰好是其中一幅时误把同一景用两次。
   */
  function folderCompareCandidates() {
    const selected = folderCompareSelection.slice(0, 2).map(folderCompareEntry);
    if (selected.length >= 2) {
      return selected;
    }
    if (selected.length === 1) {
      const canvas = currentCanvasCompareEntry();
      if (canvas && mentionPathKey(canvas.path) !== mentionPathKey(selected[0].path)) {
        return [canvas, selected[0]];
      }
    }
    return selected;
  }

  /**
   * 与方案卡网格门禁同语义：CRS 不同不偷偷重投影，直接拒绝；
   * 同 CRS 但行列/仿射不同，或元数据缺失时，先说明再要求确认。
   */
  function folderCompareGrid(leftMeta, rightMeta) {
    if (!leftMeta || !rightMeta) {
      return {
        state: 'unknown',
        notice: '至少一景读不到网格元数据，无法核对行列与 CRS。进入对比只按快视图并排/滑动显示，不做任何重采样。',
      };
    }
    const leftCrs = planCrsKey(leftMeta);
    const rightCrs = planCrsKey(rightMeta);
    if (!leftCrs || !rightCrs) {
      return {
        state: 'needs_confirm',
        notice: `至少一景没有可用 CRS（左：${planCrsLabel(leftMeta)}，右：${planCrsLabel(rightMeta)}），无法核对坐标系。进入对比只按快视图并排/滑动显示，不做重采样。`,
      };
    }
    if (leftCrs !== rightCrs) {
      return {
        state: 'crs_mismatch',
        notice: `两景 CRS 不一致：左 ${planCrsLabel(leftMeta)}，右 ${planCrsLabel(rightMeta)}。本工具不会偷偷重投影，无法并排对比；请先换成同一 CRS 的影像。`,
      };
    }
    if (!planSameGrid(leftMeta, rightMeta)) {
      const leftText = `${leftMeta.width} × ${leftMeta.height} 像元，${planGridResolutionText(leftMeta)}`;
      const rightText = `${rightMeta.width} × ${rightMeta.height} 像元，${planGridResolutionText(rightMeta)}`;
      return {
        state: 'needs_confirm',
        notice: `两景 CRS 相同，但网格不同：左 ${leftText}，右 ${rightText}。进入对比只按快视图并排/滑动显示，不做重采样对齐；请确认后再进入。`,
      };
    }
    return { state: 'consistent', notice: '' };
  }

  /** 按路径取快视图；画布当前景和本轮已预览过的结果直接复用。 */
  async function ensureFolderCompareSide(entry, scope) {
    const key = mentionPathKey(entry.path);
    if (!key) {
      return null;
    }
    if (entry.previewDataUrl && entry.metadata) {
      return { ...entry };
    }
    const cached = folderPreviewCache.get(key);
    if (cached?.previewDataUrl) {
      return {
        ...folderCompareEntry(entry),
        previewDataUrl: cached.previewDataUrl,
        metadata: previewResultMetadata(cached),
        fromCanvas: entry.fromCanvas === true,
      };
    }
    const current = viewingRaster || openedRaster;
    if (current?.previewDataUrl && mentionPathKey(current.sourcePath) === key) {
      const side = {
        ...folderCompareEntry(entry),
        previewDataUrl: current.previewDataUrl,
        metadata: previewResultMetadata(current),
        fromCanvas: true,
      };
      folderPreviewCache.set(key, current);
      return side;
    }
    if (!bridge?.previewRaster) {
      return null;
    }
    try {
      const response = await bridge.previewRaster(entry.path);
      if (scopeIsStale(scope)) {
        return null;
      }
      if (!response?.ok || !response.previewDataUrl) {
        return null;
      }
      folderPreviewCache.set(key, response);
      return {
        ...folderCompareEntry(entry),
        previewDataUrl: response.previewDataUrl,
        metadata: previewResultMetadata(response),
        fromCanvas: entry.fromCanvas === true,
      };
    } catch {
      return null;
    }
  }

  async function enterFolderCompare(options = {}) {
    if (!requireBridge('对比两景影像')) {
      return false;
    }
    const candidates = folderCompareCandidates();
    if (candidates.length < 2) {
      folderComparePending = null;
      renderFolderCompareDock();
      showToast('先勾选两幅影像，或勾选一幅并让画布显示另一景');
      return false;
    }
    if (mentionPathKey(candidates[0].path) === mentionPathKey(candidates[1].path)) {
      showToast('两幅影像不能是同一路径');
      return false;
    }
    const scope = taskScope();
    let sides = [];
    try {
      sides = await Promise.all(
        candidates.slice(0, 2).map((entry) => ensureFolderCompareSide(entry, scope)),
      );
    } catch {
      sides = [];
    }
    if (scopeIsStale(scope)) {
      notifyScopeStale('影像对比', scope);
      return false;
    }
    if (!sides[0] || !sides[1]
      || !sides[0].previewDataUrl || !sides[1].previewDataUrl) {
      showToast('至少一景的快视图生成失败，暂时不能对比');
      return false;
    }
    const grid = folderCompareGrid(sides[0].metadata, sides[1].metadata);
    if (grid.state === 'crs_mismatch') {
      folderComparePending = {
        left: sides[0],
        right: sides[1],
        grid,
        requiresConfirm: false,
        mode: options.mode === 'swipe' ? 'swipe' : 'split',
      };
      renderFolderCompareDock();
      showToast('两景 CRS 不一致，无法并排对比；本工具不会偷偷重投影');
      return false;
    }
    if (grid.state !== 'consistent' && options.gridConfirmed !== true) {
      folderComparePending = {
        left: sides[0],
        right: sides[1],
        grid,
        requiresConfirm: true,
        mode: options.mode === 'swipe' ? 'swipe' : 'split',
      };
      renderFolderCompareDock();
      showToast('两景网格不能直接对齐；请先确认说明再进入对比');
      return false;
    }

    folderComparePending = null;
    // 进入影像对比时让出「与来源对比」的活动态，但保留 liveResult 供退出后恢复。
    liveCompare = false;
    compareMode = 'split';
    folderCompare = {
      active: true,
      mode: options.mode === 'swipe' ? 'swipe' : 'split',
      left: sides[0],
      right: sides[1],
      grid,
    };
    body.classList.add('folder-compare-active');
    resetSwipeRatio();
    applyStateVisibility();
    updateStatusLine();
    renderFolderCompareDock();
    setRightPaneMode('canvas', { refresh: false });
    fitCanvas();
    canvasView.refresh();
    showToast(folderCompare.mode === 'swipe' ? '已进入影像滑动对比' : '已进入影像分屏对比');
    return true;
  }

  async function confirmFolderCompareGrid() {
    if (!folderComparePending?.requiresConfirm) {
      return false;
    }
    return enterFolderCompare({
      gridConfirmed: true,
      mode: folderComparePending.mode || 'split',
    });
  }

  /**
   * 退出影像对比：保留勾选，方便再次进入；清空按钮或切换任务才丢弃勾选。
   * 画布恢复为进入前可展示的预览/结果，不删除 liveResult。
   */
  function exitFolderCompare(options = {}) {
    if (!folderCompareActive()) {
      return false;
    }
    folderCompare = null;
    folderComparePending = null;
    body.classList.remove('folder-compare-active');
    if (options.clearSelection) {
      folderCompareSelection = [];
    }
    if (options.restore === false) {
      syncCompareChrome();
      applyStateVisibility();
      updateStatusLine();
    } else {
      restoreAfterFolderCompare();
    }
    renderFolderCompareDock();
    if (!options.silent) {
      showToast(options.clearSelection
        ? '已退出影像对比，勾选已清空'
        : '已退出影像对比，勾选保留');
    }
    return true;
  }

  function restoreAfterFolderCompare() {
    if (liveResult?.previewDataUrl) {
      if (sceneResult.getAttribute('src') !== liveResult.previewDataUrl) {
        sceneResult.src = liveResult.previewDataUrl;
      }
      sceneResult.alt = `${liveResult.sourceName || '来源影像'} 的 ${liveResult.indexName} 计算结果`;
      if (liveResultThumb) {
        liveResultThumb.src = liveResult.previewDataUrl;
      }
      if (liveOverviewResultImg) {
        liveOverviewResultImg.src = liveResult.previewDataUrl;
        liveOverviewResultImg.alt = `${liveResult.sourceName || '来源影像'} 的 ${liveResult.indexName} 结果总览`;
      }
    }
    const current = viewingRaster || openedRaster;
    if (current?.previewDataUrl) {
      applyCanvasRaster(current);
    } else if (currentState === 'empty') {
      clearCanvasForEmpty();
    } else {
      restoreSampleAssets();
    }
    updateLiveResultChrome();
    applyStateVisibility();
    updateStatusLine();
  }

  function toggleFolderCompareMode() {
    if (!folderCompareActive()) {
      return false;
    }
    folderCompare.mode = folderCompare.mode === 'swipe' ? 'split' : 'swipe';
    syncCompareChrome();
    applyStateVisibility();
    showToast(folderCompare.mode === 'swipe'
      ? '已切换到影像滑动对比'
      : '已切换到影像分屏对比');
    return true;
  }

  function updateFolderCompareToolbar() {
    const active = folderCompareActive();
    if (folderCompareModeBtn) {
      folderCompareModeBtn.hidden = !active;
      folderCompareModeBtn.textContent = active
        ? (folderCompare.mode === 'swipe' ? '滑动' : '分屏')
        : '分屏';
      folderCompareModeBtn.title = active
        ? `当前${folderCompare.mode === 'swipe' ? '滑动' : '分屏'}，点击切换`
        : '';
      folderCompareModeBtn.setAttribute('aria-pressed', active ? 'true' : 'false');
    }
    if (folderCompareExitBtn) {
      folderCompareExitBtn.hidden = !active;
    }
  }

  function applyFolderCompareImages() {
    if (!folderCompare) {
      return;
    }
    const left = folderCompare.left || {};
    const right = folderCompare.right || {};
    if (left.previewDataUrl) {
      if (scenePlan.getAttribute('src') !== left.previewDataUrl) {
        scenePlan.src = left.previewDataUrl;
      }
      scenePlan.alt = `${left.name || '左景'} 的快视图（影像对比左）`;
      scenePlan.dataset.compareSource = 'folder-left';
    }
    if (right.previewDataUrl) {
      if (sceneResult.getAttribute('src') !== right.previewDataUrl) {
        sceneResult.src = right.previewDataUrl;
      }
      sceneResult.alt = `${right.name || '右景'} 的快视图（影像对比右）`;
    }
    if (sourcePaneName) {
      sourcePaneName.hidden = false;
      sourcePaneName.textContent = `左 · ${left.name || '影像'}`;
    }
    if (resultPaneName) {
      resultPaneName.hidden = false;
      resultPaneName.textContent = `右 · ${right.name || '影像'}`;
    }
    if (liveResultPaneName) {
      liveResultPaneName.hidden = true;
    }
    // 滑动时结果侧（右景）在分割线左边，来源侧（左景）在右边。
    if (swipeLabelLeft) {
      swipeLabelLeft.textContent = right.name || '右景';
    }
    if (swipeLabelRight) {
      swipeLabelRight.textContent = left.name || '左景';
    }
  }

  function applyFolderCompareChrome() {
    if (!folderCompareActive()) {
      return;
    }
    const split = folderCompare.mode === 'split';
    const swipe = folderCompare.mode === 'swipe';
    viewport?.classList.toggle('is-comparing', true);
    viewport?.classList.toggle('is-split', split);
    viewport?.classList.toggle('is-swipe', swipe);
    if (swipeDivider) {
      swipeDivider.hidden = !swipe;
    }
    if (swipeLabels) {
      swipeLabels.hidden = !swipe;
    }
    if (swipe) {
      applySwipeRatio(swipeRatio);
    }
    if (sourcePane) {
      sourcePane.hidden = false;
    }
    if (resultPane) {
      resultPane.hidden = false;
    }
    applyFolderCompareImages();
    const leftName = folderCompare.left?.name || '左景';
    const rightName = folderCompare.right?.name || '右景';
    if (liveLayerLabel) {
      liveLayerLabel.hidden = false;
      liveLayerLabel.textContent = `影像对比 · ${leftName} ↔ ${rightName}`;
    }
    if (liveRamp) {
      liveRamp.hidden = true;
    }
    if (liveOverviewResult) {
      liveOverviewResult.hidden = true;
    }
    if (liveResultShelf) {
      liveResultShelf.hidden = true;
    }
    if (overviewSourceBox) {
      overviewSourceBox.hidden = false;
    }
    if (instrLayerSource) {
      instrLayerSource.hidden = true;
    }
    const instr = document.getElementById('instrLayerSource');
    if (instr) {
      instr.textContent = '影像对比 · 两景快视图';
    }
    updateFolderCompareToolbar();
  }

  /** 勾选与网格门禁都显示在文件夹页顶部；确认按钮只在需要确认时出现。 */
  function renderFolderCompareDock() {
    if (!folderCompareDock) {
      return;
    }
    const rasters = folderRasterEntries();
    const active = folderCompareActive();
    const pending = folderComparePending;
    const shouldShow = rasters.length >= 2
      || folderCompareSelection.length > 0
      || active
      || Boolean(pending);
    folderCompareDock.hidden = !shouldShow;
    if (!shouldShow) {
      return;
    }
    const selectedCount = folderCompareSelection.length;
    const candidates = folderCompareCandidates();
    if (folderCompareCount) {
      folderCompareCount.textContent = selectedCount >= 2
        ? '已选 2/2'
        : `已选 ${selectedCount}/2`;
    }
    if (folderCompareSelectionText) {
      const names = folderCompareSelection
        .map((item) => item.name || baseName(item.path))
        .filter(Boolean);
      folderCompareSelectionText.hidden = names.length === 0;
      folderCompareSelectionText.textContent = names.length
        ? `勾选：${names.join(' ↔ ')}`
        : '';
    }

    let hint = '勾选两幅影像后对比；也可勾选一幅与当前画布影像对比。';
    if (active) {
      hint = `正在对比：${folderCompare.left?.name || '左景'} ↔ ${folderCompare.right?.name || '右景'}。`;
    } else if (pending?.grid.state === 'crs_mismatch') {
      hint = '两景 CRS 不一致，无法并排对比；本工具不会偷偷重投影。';
    } else if (pending?.grid.state === 'needs_confirm' || pending?.grid.state === 'unknown') {
      hint = '先确认下面的网格说明，再进入对比。';
    } else if (selectedCount === 1 && candidates.length === 2) {
      hint = '勾选一幅 + 当前画布影像，可组成两景对比。';
    } else if (selectedCount >= 2) {
      hint = '两幅影像已就绪，可进入分屏/滑动对比。';
    }
    if (folderCompareHint) {
      folderCompareHint.textContent = hint;
    }

    if (folderCompareBtn) {
      folderCompareBtn.disabled = active || candidates.length < 2;
      folderCompareBtn.textContent = active
        ? '对比进行中'
        : (selectedCount >= 2 ? '对比所选两景' : '对比画布与所选');
    }
    if (folderCompareClearBtn) {
      folderCompareClearBtn.hidden = selectedCount === 0;
    }
    if (folderCompareDockExitBtn) {
      folderCompareDockExitBtn.hidden = !active;
    }

    const gridNotice = active ? folderCompare?.grid : pending?.grid;
    const showNotice = Boolean(gridNotice?.notice)
      && (active ? gridNotice.state !== 'consistent' : true);
    if (folderCompareGridNotice) {
      folderCompareGridNotice.hidden = !showNotice;
      folderCompareGridNotice.dataset.state = gridNotice?.state || '';
      folderCompareGridNotice.textContent = showNotice ? gridNotice.notice : '';
    }
    if (folderCompareConfirmBtn) {
      folderCompareConfirmBtn.hidden = pending?.requiresConfirm !== true;
      folderCompareConfirmBtn.disabled = pending?.requiresConfirm !== true;
    }
    updateFolderCompareToolbar();
  }

  function swipeRatioAt(clientX) {
    if (!viewport) {
      return swipeRatio;
    }
    const rect = viewport.getBoundingClientRect();
    if (!rect.width) {
      return swipeRatio;
    }
    return clamp((clientX - rect.left) / rect.width, SWIPE_MIN, SWIPE_MAX);
  }

  function startSwipeDrag(event) {
    if (!viewport?.classList.contains('is-swipe')) {
      return;
    }
    // 分割线命中区完全接管本次手势，不让 canvas-view 把它当成平移。
    event.preventDefault();
    event.stopPropagation();
    swipeDragging = true;
    swipePointerId = event.pointerId;
    applySwipeRatio(swipeRatioAt(event.clientX));
    try {
      swipeDivider?.setPointerCapture(event.pointerId);
    } catch {
      // 合成 PointerEvent 可能没有可捕获指针；仍按普通拖动处理。
    }
  }

  function moveSwipeDrag(event) {
    if (!swipeDragging) {
      return;
    }
    if (swipePointerId !== null && event.pointerId !== swipePointerId) {
      return;
    }
    event.preventDefault();
    event.stopPropagation();
    applySwipeRatio(swipeRatioAt(event.clientX));
  }

  function endSwipeDrag(event) {
    if (!swipeDragging) {
      return;
    }
    if (swipePointerId !== null && event.pointerId !== swipePointerId) {
      return;
    }
    event.preventDefault();
    event.stopPropagation();
    try {
      swipeDivider?.releasePointerCapture(event.pointerId);
    } catch {
      // 没有捕获时忽略。
    }
    swipeDragging = false;
    swipePointerId = null;
  }

  function nudgeSwipe(delta) {
    if (!viewport?.classList.contains('is-swipe')) {
      return;
    }
    applySwipeRatio(swipeRatio + delta);
  }

  function clearLiveResult() {
    clearPreviewResultInfo();
    liveResult = null;
    liveCompare = false;
    compareMode = 'split';
    resetSwipeRatio();
    body.dataset.liveResultRetained = '';
    document.body.classList.remove('has-live-result');
    if (liveLayerLabel) {
      liveLayerLabel.hidden = true;
      liveLayerLabel.textContent = '';
    }
    if (liveResultPaneName) {
      liveResultPaneName.hidden = true;
      liveResultPaneName.textContent = '';
    }
    if (liveRamp) {
      liveRamp.hidden = true;
    }
    if (liveOverviewResult) {
      liveOverviewResult.hidden = true;
    }
    if (liveOverviewResultImg) {
      liveOverviewResultImg.removeAttribute('src');
    }
    if (overviewSourceBox) {
      overviewSourceBox.hidden = false;
    }
    if (liveResultShelf) {
      liveResultShelf.hidden = true;
    }
    if (resultPane) {
      resultPane.hidden = true;
    }
    sceneResult.removeAttribute('src');
    sceneResult.alt = '尚未计算结果';
    if (liveResultThumb) {
      liveResultThumb.removeAttribute('src');
    }
    if (sourcePaneName) {
      sourcePaneName.textContent = '真彩';
    }
    scenePlan.dataset.compareSource = '';
    viewport?.classList.remove('is-split', 'is-swipe', 'is-comparing');
    if (swipeDivider) {
      swipeDivider.hidden = true;
    }
    if (swipeLabels) {
      swipeLabels.hidden = true;
    }
    updateCanvasOverlays(canvasView.getState());
  }

  function updateLiveResultChrome() {
    // 两景对比期间隐藏结果图层货架与色带，改用左右两栏快视图；
    // liveResult 本身保留，退出对比后由 restoreAfterFolderCompare 恢复。
    if (folderCompareActive()) {
      document.body.classList.remove('has-live-result');
      const compareDisplayChip = document.getElementById('displayChip');
      if (compareDisplayChip) {
        compareDisplayChip.hidden = Boolean(liveResult);
      }
      if (liveRamp) {
        liveRamp.hidden = true;
      }
      if (liveOverviewResult) {
        liveOverviewResult.hidden = true;
      }
      if (liveResultShelf) {
        liveResultShelf.hidden = true;
      }
      if (liveResultPaneName) {
        liveResultPaneName.hidden = true;
      }
      if (overviewSourceBox) {
        overviewSourceBox.hidden = false;
      }
      if (instrLayerSource) {
        instrLayerSource.hidden = true;
      }
      syncCompareChrome();
      canvasView.refresh();
      return;
    }
    // 文件夹点选只预览时，画布先展示这一景；liveResult 仍保留在对话里，不删除。
    const hasLiveResult = Boolean(liveResult) && isOpenedView() && !previewOnly;
    document.body.classList.toggle('has-live-result', hasLiveResult);
    const displayChipNode = document.getElementById('displayChip');
    if (displayChipNode && hasLiveResult) {
      // 计算结果不在工具栏重复「伪彩色」芯片；来源视图由画布自行恢复。
      displayChipNode.hidden = true;
    }
    if (!hasLiveResult) {
      if (liveLayerLabel) {
        liveLayerLabel.hidden = true;
      }
      if (liveResultShelf) {
        liveResultShelf.hidden = true;
      }
      if (liveRamp) {
        liveRamp.hidden = true;
      }
      if (liveOverviewResult) {
        liveOverviewResult.hidden = true;
      }
      if (liveResultPaneName) {
        liveResultPaneName.hidden = true;
      }
      // 评审态仍由 data-states 决定结果画布和总览，不能被实况清理逻辑覆盖。
      if (isOpenedView()) {
        if (resultPane) {
          resultPane.hidden = true;
        }
        if (overviewSourceBox) {
          overviewSourceBox.hidden = false;
        }
        if (instrLayerSource) {
          instrLayerSource.hidden = false;
        }
      }
      syncCompareChrome();
      canvasView.refresh();
      return;
    }

    const name = liveResult.indexName;
    // 结果图层有独立的标题时，不再把「快视图 · 源影像」叠在旁边。
    if (instrLayerSource) {
      instrLayerSource.hidden = true;
    }
    if (sourcePane) {
      sourcePane.hidden = !liveCompare;
    }
    if (sourcePaneName) {
      sourcePaneName.hidden = !liveCompare;
    }
    if (resultPane) {
      resultPane.hidden = false;
    }
    if (liveLayerLabel) {
      liveLayerLabel.hidden = false;
      liveLayerLabel.textContent = liveCompare
        ? `结果 / 来源快照 · ${name}`
        : `${name} · 结果图层`;
    }
    if (liveResultPaneName) {
      liveResultPaneName.hidden = !liveCompare;
      liveResultPaneName.textContent = name;
    }
    if (liveRamp) {
      // 高分耕地提取输出固定三色分类图，不显示指数色带。
      liveRamp.hidden = liveResult?.previewMode === 'classification'
        || liveResult?.indexKey === 'hrcfr';
    }
    if (liveOverviewResult) {
      liveOverviewResult.hidden = false;
    }
    if (overviewSourceBox) {
      overviewSourceBox.hidden = true;
    }
    if (liveResultShelf) {
      liveResultShelf.hidden = false;
    }
    syncCompareChrome();
    canvasView.refresh();
  }

  function syncCurrentThreadName() {
    // 左栏不再展示与磁盘任务无关的示意历史；当前标题只由中栏 homeTitle 表示。
  }

  /**
   * 模型只有“已配置/未配置”，没有“已就绪”。未配置 MODEL 时发送按钮禁用，
   * 但离线指令按钮、任务、文件夹、画布和本地指数计算不受影响。
   */
  function applyModelSummary(summary) {
    const next = summary || {};
    modelConfigured = Boolean(next.configured);
    modelApiKeyConfigured = Boolean(next.apiKeyConfigured);
    body.dataset.modelConfigured = modelConfigured ? 'true' : 'false';
    syncSendAvailability();
    updateStatusLine();
  }

  function composerHasIndexIntent() {
    return Boolean(composerInput && intentApi.parseIntent(composerInput.value));
  }

  /**
   * 未配置模型时普通聊天保持禁用；但输入框里已经是指数意图时允许点击发送，
   * 因为指数方案卡走本地关键词规则，不经过模型。回车始终会进 sendComposer，
   * 由它再按意图分流。
   */
  function syncSendAvailability() {
    if (!sendBtn) {
      return;
    }
    const indexIntent = composerHasIndexIntent();
    const disabled = chatSending || (!modelConfigured && !indexIntent);
    sendBtn.disabled = disabled;
    sendBtn.setAttribute('aria-disabled', disabled ? 'true' : 'false');
    sendBtn.title = chatSending
      ? '正在等待模型回复'
      : (modelConfigured
        ? '发送'
        : (indexIntent ? '发送本地方案（不使用模型）' : '未配置模型，发送不可用'));
  }

  function fillModelForm(config, configPath, warning) {
    const next = config || {};
    modelInput.value = next.model || '';
    modelBaseUrlInput.value = next.baseUrl || '';
    modelApiKeyInput.value = '';
    modelProxyCheck.checked = Boolean(next.useSystemProxy);
    modelApiKeyConfigured = Boolean(next.apiKeyConfigured);
    modelKeyState.textContent = modelApiKeyConfigured ? '已配置' : '未配置';
    modelApiKeyInput.placeholder = modelApiKeyConfigured
      ? '已保存，留空则保持不变'
      : '未配置，请输入接口密钥';
    modelConfigPath.textContent = configPath ? `配置文件：${configPath}` : '';
    if (warning) {
      showModelFormError(warning, true);
    }
  }

  function showModelFormError(message, keep = false) {
    if (!modelFormError) {
      return;
    }
    modelFormError.textContent = message || '';
    modelFormError.hidden = !message;
    modelFormError.dataset.keep = keep ? 'true' : '';
  }

  async function openModelConfig() {
    if (!modelModal) {
      return;
    }
    if (!bridge) {
      modelModal.hidden = false;
      showModelFormError('请在 Electron 窗口中运行以编辑模型配置。');
      return;
    }
    showModelFormError('');
    modelModal.hidden = false;
    modelConfigPath.textContent = '';
    try {
      const response = await bridge.getModelConfig();
      if (!modelModal || modelModal.hidden) {
        return;
      }
      if (!response?.ok) {
        showModelFormError(response?.message || '读取模型配置失败。');
        return;
      }
      fillModelForm(response.config, response.configPath, response.warning);
    } catch (error) {
      showModelFormError(error?.message || '读取模型配置失败。');
    }
  }

  function closeModelConfig() {
    if (modelModal) {
      modelModal.hidden = true;
    }
    showModelFormError('');
    if (modelApiKeyInput) {
      modelApiKeyInput.value = '';
    }
  }

  async function saveModelConfigFromForm() {
    if (!bridge || !modelForm || modelConfigSaving) {
      return false;
    }
    modelConfigSaving = true;
    if (modelSubmit) {
      modelSubmit.disabled = true;
    }
    showModelFormError('');
    try {
      const response = await bridge.saveModelConfig({
        model: modelInput.value,
        baseUrl: modelBaseUrlInput.value,
        apiKey: modelApiKeyInput.value,
        useSystemProxy: modelProxyCheck.checked,
      });
      if (!response?.ok) {
        showModelFormError(response?.message || '保存模型配置失败。');
        return false;
      }
      applyModelSummary(response.config);
      fillModelForm(response.config, response.configPath, '');
      closeModelConfig();
      const warning = typeof response.warning === 'string' ? response.warning.trim() : '';
      if (warning) {
        // 开关已落盘但缺少真实代理变量时，必须把“未生效”说清楚。
        showToast(warning);
      } else {
        showToast(modelConfigured
          ? '模型配置已保存；离线本地计算仍可用'
          : '模型标识已清空，发送已禁用；本地计算仍可用');
      }
      return true;
    } catch (error) {
      showModelFormError(error?.message || '保存模型配置失败。');
      return false;
    } finally {
      modelConfigSaving = false;
      if (modelSubmit) {
        modelSubmit.disabled = false;
      }
    }
  }

  function updateStatusLine() {
    if (!statusModel) {
      return;
    }
    const serviceReady = Boolean(sidecarStatus?.ok);
    const serviceStarting = sidecarStatus?.state === 'starting' || sidecarStatus?.state === 'idle';
    const serviceText = serviceReady
      ? '本地计算服务已连接'
      : serviceStarting ? '本地计算服务启动中' : '本地计算服务未就绪';
    const base = modelConfigured
      ? `模型已配置 · ${serviceText}`
      : serviceReady
        ? `未配置模型，可用离线指数指令 · ${serviceText}`
        : `未配置模型 · ${serviceText}`;

    if (folderCompareActive()) {
      statusModel.textContent = `${base} · 正在对比两景影像（左 ${folderCompare.left?.name || '影像'} / 右 ${folderCompare.right?.name || '影像'}）`;
      return;
    }
    if (!openedRaster && currentState !== 'empty') {
      statusModel.textContent = `评审示意 · 不是真实结果 · ${base}`;
      return;
    }
    if (previewOnly && viewingRaster) {
      statusModel.textContent = `${base} · 正在预览 ${viewingRaster.fileName}（未设为开算来源）`;
      return;
    }
    if (liveResult) {
      statusModel.textContent = `${base} · 已完成本地 ${liveResult.indexName} 计算`;
      return;
    }
    if (openedRaster) {
      statusModel.textContent = `${base} · 已打开影像`;
      return;
    }
    if (viewingRaster) {
      statusModel.textContent = `${base} · 正在预览 ${viewingRaster.fileName}`;
      return;
    }
    statusModel.textContent = base;
  }

  function setIndexMode(next, options = {}) {
    indexMode = next === 'ndwi' ? 'ndwi' : 'ndvi';
    applyStateVisibility();
    syncCurrentThreadName();
    homeTitle.textContent = currentState === 'empty'
      ? '新对话'
      : indexMode === 'ndwi' ? '长春水体情况' : '长春植被情况';
    if (options.updateUrl !== false) {
      try {
        const url = new URL(window.location.href);
        if (indexMode === 'ndwi') {
          url.searchParams.set('index', 'ndwi');
        } else {
          url.searchParams.delete('index');
        }
        url.searchParams.set('state', currentState);
        url.hash = '';
        window.history.replaceState({ state: currentState, index: indexMode }, '', url);
      } catch {
        // file:// 下个别环境不允许 replaceState，忽略即可。
      }
    }
  }

  function setState(next, options = {}) {
    // 任何会重写画布的状态切换都先退出两景对比；勾选保留，下一次进入可直接复用。
    if (folderCompareActive()) {
      folderCompare = null;
      folderComparePending = null;
      body.classList.remove('folder-compare-active');
    }
    const normalizedState = stateApi.normalizeState(next);
    if (!options.keepOpened) {
      openedRaster = null;
      viewingRaster = null;
      previewOnly = false;
      body.dataset.previewOnly = '';
      openFailure = null;
      clearLiveResult();
      clearLiveConversation();
      document.body.classList.remove('has-opened-raster', 'has-open-failure');
      body.dataset.openState = '';
      body.dataset.openSourcePath = '';
      body.dataset.viewingSourcePath = '';
      // 产品空态不再用打包的长春示意填充画布；评审示意态仍保留效果图对照。
      if (normalizedState === 'empty') {
        clearCanvasForEmpty();
      } else {
        restoreSampleAssets();
      }
    }
    currentState = normalizedState;
    for (const state of STATES) {
      body.classList.toggle(`state-${state}`, state === currentState);
    }
    // 评审态继续显示画布；产品空态默认停在文件夹页，有真实预览时才回到画布。
    if (currentState === 'empty' && !hasCanvasRaster()) {
      setRightPaneMode('folder', { refresh: false });
    } else {
      setRightPaneMode('canvas', { refresh: false });
    }

    applyStateVisibility();
    syncCurrentThreadName();
    updateStatusLine();

    const isScene = currentState !== 'empty';
    homeTitle.textContent = isScene
      ? indexMode === 'ndwi' ? '长春水体情况' : '长春植被情况'
      : '新对话';
    composerInput.placeholder = isScene
      ? composerInput.dataset.scenePlaceholder
      : '也可以先问我能做什么';
    aboutState.textContent = LABELS[currentState];
    // 分屏 / 滑动、来源快照与按钮禁用状态统一由一个入口同步。
    syncCompareChrome();
    renderFolderCompareDock();

    if (options.updateUrl !== false) {
      try {
        const url = new URL(window.location.href);
        if (indexMode === 'ndwi') {
          url.searchParams.set('index', 'ndwi');
        } else {
          url.searchParams.delete('index');
        }
        url.searchParams.set('state', currentState);
        url.hash = '';
        window.history.replaceState({ state: currentState, index: indexMode }, '', url);
      } catch {
        // file:// 下个别环境不允许 replaceState，忽略即可。
      }
    }
    if (options.announce) {
      showToast(`已切换到${LABELS[currentState]}（评审用状态，不是产品入口）`);
    }
  }

  function showToast(message) {
    if (!message) {
      return;
    }
    toastEl.textContent = message;
    toastEl.classList.add('show');
    if (toastTimer) {
      clearTimeout(toastTimer);
    }
    toastTimer = setTimeout(() => {
      toastEl.classList.remove('show');
    }, 2600);
  }

  function requireBridge(action) {
    if (bridge) {
      return true;
    }
    showToast(`请在 Electron 窗口中运行以${action}`);
    return false;
  }

  // ---------- 工作区、任务与对话（只消费 sidecar DTO） ----------
  function taskIdOf(task) {
    return task?.task_id || '';
  }

  /**
   * 异步操作发起时的任务作用域。
   *
   * 结果只属于发起任务；返回后若 currentTask 已换成别的任务，就不能把
   * 结果卡、对话、画布或文件夹列表写到新任务上。
   */
  function taskScope() {
    return {
      taskId: taskIdOf(currentTask),
      taskRoot: currentTask?.root || '',
      taskName: currentTask?.name || '',
    };
  }

  function scopeIsCurrent(scope) {
    if (!scope?.taskId || !scope.taskRoot) {
      return false;
    }
    return taskIdOf(currentTask) === scope.taskId
      && (currentTask?.root || '') === scope.taskRoot;
  }

  function scopeIsStale(scope) {
    // 空态没有任务：只要期间没有突然切到某个任务，就不算过期。
    if (!scope?.taskId || !scope.taskRoot) {
      return Boolean(taskIdOf(currentTask));
    }
    return !scopeIsCurrent(scope);
  }

  function notifyScopeStale(label, scope) {
    const name = scope?.taskName || '原任务';
    showToast(`${label}仍在原任务「${name}」；已切到其他任务，未写入当前任务。`);
  }

  function upsertTask(task) {
    if (!task || !task.task_id) {
      return;
    }
    const index = tasks.findIndex((item) => item.task_id === task.task_id);
    if (index >= 0) {
      tasks[index] = { ...tasks[index], ...task };
    } else {
      tasks = [task, ...tasks];
    }
  }

  function setBodyTaskState() {
    body.dataset.workspaceRoot = workspaceRoot || '';
    body.dataset.taskId = taskIdOf(currentTask);
    body.dataset.taskRoot = currentTask?.root || '';
    body.dataset.taskResultsDir = currentTask?.results_dir
      || (currentTask?.root ? `${currentTask.root}/results` : '');
    body.dataset.conversationId = currentConversation?.conversation_id || '';
  }

  function updateTaskChrome() {
    if (newChatBtn) {
      newChatBtn.disabled = !currentTask;
    }
    if (railTasksEmpty) {
      railTasksEmpty.hidden = tasks.length > 0;
    }
    setBodyTaskState();
  }

  function updateTaskTitle() {
    if (currentConversation?.title) {
      homeTitle.textContent = currentConversation.title;
      return;
    }
    if (currentTask?.name) {
      homeTitle.textContent = currentTask.name;
    }
  }

  // ---------- 右栏分段：文件夹 / 核对画布 ----------
  function setRightPaneMode(mode, options = {}) {
    rightPaneMode = mode === 'canvas' ? 'canvas' : 'folder';
    body.dataset.rightPaneMode = rightPaneMode;
    if (folderPane) {
      folderPane.hidden = rightPaneMode !== 'folder';
    }
    if (canvasPane) {
      canvasPane.hidden = rightPaneMode !== 'canvas';
    }
    folderTab?.classList.toggle('is-active', rightPaneMode === 'folder');
    canvasTab?.classList.toggle('is-active', rightPaneMode === 'canvas');
    folderTab?.setAttribute('aria-selected', String(rightPaneMode === 'folder'));
    canvasTab?.setAttribute('aria-selected', String(rightPaneMode === 'canvas'));
    if (rightPaneMode === 'folder' && options.refresh !== false) {
      refreshFolderListing();
    }
    canvasView.refresh();
  }

  function formatFileSize(value) {
    if (!Number.isFinite(Number(value))) {
      return '—';
    }
    const size = Number(value);
    if (size < 1024) {
      return `${size} B`;
    }
    if (size < 1024 * 1024) {
      return `${(size / 1024).toFixed(1)} KB`;
    }
    return `${(size / (1024 * 1024)).toFixed(1)} MB`;
  }

  /**
   * 高分耕地三色预览 JPG：只放开文件名点击预览，不进入两景对比勾选。
   */
  function isCroplandResultPreviewPath(filePath) {
    return /_result\.jpe?g$/i.test(baseName(filePath));
  }

  /**
   * 已登记图层的 role 归入文件夹三组；未知角色按 input 展示。
   * results/reports 兼容单复数写法，避免旧 layers.json 漏列。
   */
  function layerFolderKind(role) {
    const value = String(role || '').toLowerCase();
    if (value === 'result' || value === 'results') {
      return 'results';
    }
    if (value === 'report' || value === 'reports') {
      return 'reports';
    }
    return 'input';
  }

  /**
   * 合并目录实体文件（files_by_kind）与已登记图层（layers）。
   *
   * 打开影像只把源路径写进任务 layers.json，不复制原件；因此文件夹页不能只扫
   * input/results/reports 目录。两处指向同一路径时按 path 去重，只显示一次。
   * 已登记图层条目额外标记 registered，文案提示点选仍只是预览、不设开算来源。
   */
  function mergedFolderEntries() {
    const filesByKind = folderListing?.files_by_kind || {};
    const layers = Array.isArray(folderListing?.layers) ? folderListing.layers : [];
    const merged = { input: [], results: [], reports: [] };
    const seen = new Set();
    for (const kind of ['input', 'results', 'reports']) {
      for (const file of filesByKind[kind] || []) {
        const filePath = file.path || '';
        if (filePath) {
          seen.add(filePath);
        }
        merged[kind].push({ ...file, kind, registered: false });
      }
    }
    for (const layer of layers) {
      const layerPath = layer.path || '';
      if (!layerPath || seen.has(layerPath)) {
        continue;
      }
      seen.add(layerPath);
      const kind = layerFolderKind(layer.role);
      const dot = layerPath.lastIndexOf('.');
      const slash = Math.max(layerPath.lastIndexOf('/'), layerPath.lastIndexOf('\\'));
      const suffix = dot > slash ? layerPath.slice(dot) : '';
      merged[kind].push({
        path: layerPath,
        name: layer.display_name || baseName(layerPath),
        kind,
        suffix,
        is_raster: /\.(tif|tiff)$/i.test(layerPath),
        is_preview_image: isCroplandResultPreviewPath(layerPath),
        size: null,
        role: layer.role || '',
        registered: true,
        source: 'layer',
      });
    }
    return merged;
  }

  function folderFileEntry(file) {
    const entry = makeNode('li', 'folder-file-item');
    const previewImage = file.is_preview_image === true
      || isCroplandResultPreviewPath(file.path);
    if (file.is_raster) {
      // 复选框只负责多选对比，不拦文件名按钮的预览点击。
      const select = document.createElement('input');
      select.type = 'checkbox';
      select.className = 'folder-file-select';
      select.dataset.folderSelect = file.path || '';
      select.checked = folderCompareSelectionHas(file.path);
      select.title = '勾选用于两景对比（最多两幅）';
      select.setAttribute(
        'aria-label',
        `勾选 ${file.name || baseName(file.path)} 用于影像对比`,
      );
      entry.appendChild(select);
    }
    const button = makeNode('button', 'folder-file');
    button.type = 'button';
    button.dataset.folderFile = file.path || '';
    button.dataset.folderKind = file.kind || '';
    button.dataset.folderRaster = file.is_raster ? 'true' : 'false';
    button.dataset.folderPreviewImage = previewImage ? 'true' : 'false';
    button.dataset.folderRegistered = file.registered ? 'true' : 'false';
    button.title = file.relative_path || file.path || file.name || '';
    const suffix = String(file.suffix || '').replace(/^\./, '').toUpperCase();
    button.appendChild(makeNode('span', 'folder-badge', suffix || 'FILE'));
    const copy = makeNode('span', 'folder-file-copy');
    const nameRow = makeNode('span', 'folder-file-name-row');
    nameRow.appendChild(makeNode('span', 'folder-file-name', file.name || baseName(file.path)));
    if (file.registered) {
      nameRow.appendChild(makeNode('span', 'folder-source-tag', '已打开/可预览'));
    }
    copy.appendChild(nameRow);
    const location = file.relative_path || file.path || '';
    const meta = file.registered
      ? `${location} · 已登记图层，点选只预览，不设开算来源`
      : `${location} · ${formatFileSize(file.size)}`;
    copy.appendChild(makeNode('span', 'folder-file-meta', meta));
    button.appendChild(copy);
    button.appendChild(makeNode(
      'span',
      'folder-file-action',
      file.is_raster || previewImage ? '预览' : '文件',
    ));
    entry.appendChild(button);
    return entry;
  }

  function showEmptyFolderResultHead() {
    if (!folderResultHeadEmpty) {
      return;
    }
    folderResultHeadEmpty.hidden = false;
    if (folderResultCountEmpty) {
      folderResultCountEmpty.textContent = '0 项';
    }
  }

  function hideEmptyFolderResultHead() {
    if (folderResultHeadEmpty) {
      folderResultHeadEmpty.hidden = true;
    }
  }

  function renderFolderListing() {
    if (!folderGroups || !folderEmpty) {
      return;
    }
    const entriesByKind = mergedFolderEntries();
    // 目录刷新后丢掉已不存在的勾选，再按最新列表重画复选框。
    pruneFolderCompareSelection();
    const kinds = [
      ['input', '输入'],
      ['results', '结果'],
      ['reports', '报告'],
    ];
    const total = kinds.reduce(
      (sum, [kind]) => sum + entriesByKind[kind].length,
      0,
    );

    if (folderTaskLabel) {
      folderTaskLabel.textContent = currentTask
        ? `当前任务 · ${currentTask.name || currentTask.task_id}`
        : '还没有任务';
    }

    if (!currentTask) {
      folderEmpty.hidden = false;
      folderEmpty.textContent = '还没有任务。新建任务，或打开一景影像开始；这里会列出任务的 input、results 与 reports 文件。';
      folderGroups.hidden = true;
      folderGroups.textContent = '';
      showEmptyFolderResultHead();
      renderFolderCompareDock();
      return;
    }

    if (!total) {
      folderEmpty.hidden = false;
      folderEmpty.textContent = `「${currentTask.name || currentTask.task_id}」里还没有文件。打开影像会登记到任务；计算或报告文件落盘后也会出现在这里。`;
      folderGroups.hidden = true;
      folderGroups.textContent = '';
      showEmptyFolderResultHead();
      renderFolderCompareDock();
      return;
    }

    folderEmpty.hidden = true;
    hideEmptyFolderResultHead();
    folderGroups.hidden = false;
    folderGroups.textContent = '';
    for (const [kind, label] of kinds) {
      const files = entriesByKind[kind];
      const group = makeNode('section', 'folder-group');
      group.dataset.folderKind = kind;
      const head = makeNode('div', 'folder-group-head');
      head.appendChild(makeNode('h3', '', label));
      head.appendChild(makeNode('span', 'folder-count', `${files.length} 项`));
      group.appendChild(head);
      if (!files.length) {
        group.appendChild(makeNode('p', 'folder-group-empty', '空'));
      } else {
        const list = makeNode('ul', 'folder-list');
        for (const file of files) {
          list.appendChild(folderFileEntry(file));
        }
        group.appendChild(list);
      }
      folderGroups.appendChild(group);
    }
    renderFolderCompareDock();
  }

  async function refreshFolderListing() {
    if (!bridge) {
      folderListing = null;
      renderFolderListing();
      return null;
    }
    if (!currentTask?.root) {
      folderListing = null;
      renderFolderListing();
      return null;
    }
    const scope = taskScope();
    const taskId = scope.taskId;
    const taskRoot = scope.taskRoot;
    if (folderLoading && folderLoadTaskId === taskId && folderLoadTaskRoot === taskRoot) {
      return folderLoadPromise;
    }
    folderLoading = true;
    folderLoadTaskId = taskId;
    folderLoadTaskRoot = taskRoot;
    folderLoadPromise = (async () => {
      try {
        const response = await bridge.listTaskLayers(taskRoot);
        // 任务在请求期间被切走时，不能把上一个任务的文件画到新任务下。
        if (!scopeIsCurrent(scope)) {
          return folderListing;
        }
        if (response?.ok) {
          folderListing = response;
        } else {
          folderListing = {
            ok: false,
            files_by_kind: { input: [], results: [], reports: [] },
            message: response?.message || '读取任务文件夹失败',
          };
        }
      } catch {
        folderListing = {
          ok: false,
          files_by_kind: { input: [], results: [], reports: [] },
          message: '读取任务文件夹失败',
        };
      } finally {
        if (folderLoadTaskId === taskId && folderLoadTaskRoot === taskRoot) {
          folderLoading = false;
          folderLoadPromise = null;
          renderFolderListing();
        }
      }
      return folderListing;
    })();
    return folderLoadPromise;
  }

  function setCanvasLoading(active, filePath = '') {
    folderPreviewLoading = active === true;
    folderPreviewLoadingPath = folderPreviewLoading ? filePath : '';
    body.dataset.canvasLoading = folderPreviewLoading ? 'true' : 'false';
    if (canvasLoading) {
      canvasLoading.hidden = !folderPreviewLoading;
    }
    if (canvasLoadingText) {
      canvasLoadingText.textContent = folderPreviewLoading
        ? `正在加载 ${baseName(filePath) || '预览'}…`
        : '正在加载预览…';
    }
  }

  /** 新一次点选或其它开图动作会让所有旧预览请求失效，避免旧结果覆盖新画面。 */
  function cancelPendingFolderPreview() {
    folderPreviewSeq += 1;
    if (folderPreviewLoading) {
      setCanvasLoading(false);
    }
  }

  /**
   * 点击文件夹里的 tif/JPG 后立刻切到核对画布并显示加载动画；
   * 预览返回、失败或被下一次点击取代时再结束加载状态。
   */
  async function selectFolderFile(filePath) {
    if (!requireBridge('预览影像')) {
      return { ok: false, message: 'bridge_unavailable' };
    }
    if (!filePath) {
      return { ok: false, message: '缺少文件路径' };
    }
    const scope = taskScope();
    folderPreviewSeq += 1;
    const requestSeq = folderPreviewSeq;
    setRightPaneMode('canvas', { refresh: false });
    setCanvasLoading(true, filePath);
    try {
      const result = await bridge.previewRaster(filePath);
      if (requestSeq !== folderPreviewSeq) {
        // 用户已点选另一个文件；旧预览不得覆盖新画面的加载或结果。
        return { ...(result || {}), ok: result?.ok === true, superseded: true };
      }
      if (scopeIsStale(scope)) {
        // 预览属于发起任务；切走后不能把它的画布状态画到新任务上。
        setCanvasLoading(false);
        notifyScopeStale('预览结果', scope);
        return { ...(result || {}), ok: result?.ok === true, stale: true };
      }
      if (!result?.ok) {
        setCanvasLoading(false);
        showToast(result?.message || '预览影像失败');
        return result || { ok: false };
      }
      setCanvasLoading(false);
      renderPreviewRaster(result);
      return result;
    } catch (error) {
      if (requestSeq !== folderPreviewSeq) {
        return { ok: false, message: error?.message || '预览影像失败', superseded: true };
      }
      setCanvasLoading(false);
      if (scopeIsStale(scope)) {
        notifyScopeStale('预览结果', scope);
        return { ok: false, message: error?.message || '预览影像失败', stale: true };
      }
      showToast(error?.message || '预览影像失败');
      return { ok: false, message: error?.message || '预览影像失败' };
    }
  }

  function conversationSummary(conversation) {
    if (!conversation) {
      return null;
    }
    if (conversation.summary) {
      return conversation.summary;
    }
    return {
      conversation_id: conversation.conversation_id,
      title: conversation.title,
      created_at: conversation.created_at,
      updated_at: conversation.updated_at,
      message_count: Array.isArray(conversation.messages) ? conversation.messages.length : 0,
    };
  }

  function renderConversation(conversation) {
    clearLiveConversation();
    const messages = Array.isArray(conversation?.messages) ? conversation.messages : [];
    for (const message of messages) {
      const turn = appendLiveTurn('turn live-turn');
      turn.appendChild(makeNode('p', 'who', message.role === 'user' ? '你' : '助手'));
      if (message.role === 'user') {
        turn.appendChild(makeNode('div', 'bubble', message.content));
      } else {
        appendRichProse(turn, message.content);
      }
    }
  }

  // ---------- @ 引用当前任务文件 ----------
  const MENTION_KIND_LABELS = { input: '输入影像', results: '结果', reports: '报告' };
  const MENTION_KIND_ORDER = ['input', 'results', 'reports'];

  // layers.json 的角色（input/result/report）与文件分组（input/results/reports）不完全同名。
  function mentionKindForLayerRole(role) {
    const text = String(role || '').toLowerCase();
    if (text === 'result' || text === 'results') {
      return 'results';
    }
    if (text === 'report' || text === 'reports') {
      return 'reports';
    }
    return 'input';
  }

  // 渲染进程没有 node:path；两边返回的路径都已由 sidecar 解析成绝对路径，
  // 这里只做分隔符与尾斜杠归一，用于按绝对路径去重。
  function mentionPathKey(filePath) {
    const text = String(filePath || '').trim();
    return text ? text.replace(/\\/g, '/').replace(/\/+$/, '') : '';
  }

  function renderMentionChips() {
    if (!mentionChips) {
      return;
    }
    mentionChips.textContent = '';
    mentionChips.hidden = mentionPaths.length === 0;
    for (const filePath of mentionPaths) {
      const chip = makeNode('span', 'mention-chip');
      chip.dataset.mentionPath = filePath;
      chip.appendChild(makeNode('span', 'mention-chip-name', `@${baseName(filePath)}`));
      const remove = makeNode('button', 'mention-chip-remove', '×');
      remove.type = 'button';
      remove.title = `移除 @${baseName(filePath)}`;
      remove.dataset.mentionRemove = filePath;
      chip.appendChild(remove);
      mentionChips.appendChild(chip);
    }
  }

  function closeMentionMenu() {
    mentionMenuWanted = false;
    if (mentionMenu) {
      mentionMenu.hidden = true;
      mentionMenu.textContent = '';
    }
  }

  // 只失效 @ 候选缓存与飞行中请求，不清已选 @ 标签：
  // 打开/登记影像后标签仍属于当前任务，但下一次打开 @ 菜单必须重新读。
  function invalidateMentionCandidates() {
    mentionGeneration += 1;
    mentionCandidates = [];
    mentionTaskId = '';
    mentionLoading = false;
    mentionLoadPromise = null;
    mentionLoadScope = null;
  }

  function resetMentions() {
    mentionPaths = [];
    invalidateMentionCandidates();
    renderMentionChips();
    closeMentionMenu();
  }

  async function loadMentionCandidates(options = {}) {
    const attempt = Number(options.attempt) || 0;
    if (!bridge || !currentTask?.root) {
      invalidateMentionCandidates();
      return [];
    }
    if (!options.force && mentionTaskId === currentTask.task_id && mentionCandidates.length) {
      return mentionCandidates;
    }
    const scope = taskScope();
    // 同一任务已有飞行中请求时共用它：并发第二次打开 @ 不能拿到空/旧列表。
    if (mentionLoading && mentionLoadPromise && mentionLoadScope
      && mentionLoadScope.taskId === scope.taskId
      && mentionLoadScope.taskRoot === scope.taskRoot) {
      const awaitedGeneration = mentionGeneration;
      await mentionLoadPromise;
      if (awaitedGeneration === mentionGeneration && scopeIsCurrent(scope)) {
        return mentionCandidates;
      }
      // 等待期间缓存被失效（打开影像/导入/切任务）：只有同一任务才按当前
      // 候选重拉；任务已切走则放弃，避免把旧任务的加载结果带到新任务。
      if (!scopeIsCurrent(scope) || attempt >= 3) {
        return mentionCandidates;
      }
      return loadMentionCandidates({ ...options, attempt: attempt + 1 });
    }
    const generation = mentionGeneration;
    mentionLoading = true;
    mentionLoadScope = scope;
    const request = (async () => {
      try {
        const response = await bridge.listTaskLayers(scope.taskRoot);
        // 返回时任务已切走，或缓存已被打开影像/导入失效：丢弃结果，
        // 绝不能把旧任务的图层列表挂到当前任务的 mentionTaskId 上。
        if (!scopeIsCurrent(scope) || generation !== mentionGeneration) {
          return mentionCandidates;
        }
        const files = response?.files_by_kind || {};
        const byPath = new Map();
        for (const kind of MENTION_KIND_ORDER) {
          for (const file of files[kind] || []) {
            const key = mentionPathKey(file.path);
            if (!key) {
              continue;
            }
            byPath.set(key, {
              path: file.path,
              name: file.name || baseName(file.path),
              kind: file.kind || kind,
              relativePath: file.relative_path || file.name || baseName(file.path),
              isRaster: Boolean(file.is_raster),
              registered: false,
            });
          }
        }
        // /layer/list 同时返回已登记图层（含任务目录外的绝对路径）。按绝对路径
        // 合并去重；物理文件已在 files_by_kind 里出现时只补 registered 标记。
        for (const layer of response?.layers || []) {
          const key = mentionPathKey(layer?.path);
          if (!key) {
            continue;
          }
          const existing = byPath.get(key);
          if (existing) {
            existing.registered = true;
            continue;
          }
          const layerName = layer.display_name || baseName(layer.path);
          byPath.set(key, {
            path: layer.path,
            name: layerName,
            kind: mentionKindForLayerRole(layer.role),
            // 任务外路径不假装落在任务根下，直接用显示名/文件名。
            relativePath: layerName,
            isRaster: /\.tiff?$/i.test(String(layer.path || '')),
            registered: true,
          });
        }
        const collected = [...byPath.values()];
        // 稳定排序把后补的已登记外部图层归回 input/results/reports 分组，
        // 不破坏原有分组顺序；未知角色排在最后，不吞掉任何候选。
        const kindRank = (kind) => {
          const index = MENTION_KIND_ORDER.indexOf(kind);
          return index < 0 ? MENTION_KIND_ORDER.length : index;
        };
        collected.sort((left, right) => kindRank(left.kind) - kindRank(right.kind));
        mentionCandidates = collected;
        mentionTaskId = scope.taskId;
        return mentionCandidates;
      } catch {
        if (!scopeIsCurrent(scope) || generation !== mentionGeneration) {
          return mentionCandidates;
        }
        mentionCandidates = [];
        mentionTaskId = scope.taskId;
        return mentionCandidates;
      } finally {
        // 只有仍属于本次 generation 时才收尾，避免旧请求把新请求的 loading 清掉。
        if (generation === mentionGeneration) {
          mentionLoading = false;
          mentionLoadScope = null;
        }
      }
    })();
    mentionLoadPromise = request;
    let result;
    try {
      result = await request;
    } finally {
      if (mentionLoadPromise === request) {
        mentionLoadPromise = null;
      }
    }
    // 发起加载的原始调用也要与共用飞行中分支一致：若返回时同任务缓存已被
    // 打开/登记影像失效，就按当前任务重拉；任务已切走则直接放弃。
    if (generation !== mentionGeneration && scopeIsCurrent(scope) && attempt < 3) {
      return loadMentionCandidates({ ...options, attempt: attempt + 1 });
    }
    return result;
  }

  function filterMentionCandidates(query) {
    const text = String(query || '').trim().toLowerCase();
    if (!text) {
      return mentionCandidates.slice(0, 24);
    }
    return mentionCandidates
      .filter((file) => `${file.name} ${file.relativePath} ${file.path}`.toLowerCase().includes(text))
      .slice(0, 24);
  }

  function renderMentionMenu(query) {
    if (!mentionMenu) {
      return [];
    }
    mentionMenu.textContent = '';
    const candidates = filterMentionCandidates(query);
    mentionMenu.dataset.query = String(query || '');
    if (!candidates.length) {
      mentionMenu.appendChild(makeNode(
        'p',
        'mention-empty',
        currentTask ? '当前任务里没有匹配的真实文件' : '还没有当前任务；先新建任务或打开影像',
      ));
      mentionMenu.hidden = false;
      return [];
    }
    let lastKind = '';
    for (const file of candidates) {
      if (file.kind !== lastKind) {
        lastKind = file.kind;
        mentionMenu.appendChild(makeNode(
          'p',
          'mention-group',
          MENTION_KIND_LABELS[file.kind] || file.kind,
        ));
      }
      const item = makeNode('button', 'mention-item');
      item.type = 'button';
      item.dataset.mentionPath = file.path;
      item.dataset.mentionName = file.name;
      item.setAttribute('role', 'option');
      item.appendChild(makeNode('span', 'mention-item-name', file.relativePath || file.name));
      item.appendChild(makeNode(
        'span',
        'mention-item-meta',
        file.isRaster ? 'GeoTIFF' : (file.name.split('.').pop() || '文件').toUpperCase(),
      ));
      mentionMenu.appendChild(item);
    }
    mentionMenu.hidden = false;
    return candidates;
  }

  async function openMentionMenu(query = '') {
    mentionMenuWanted = true;
    const scope = currentTask?.root ? taskScope() : null;
    await loadMentionCandidates();
    // 加载期间菜单可能已被关闭（Esc、发送、切任务的 resetMentions），或任务
    // 已切走：过期返回绝不能重新打开菜单，更不能画成「当前任务没有文件」。
    if (!mentionMenuWanted || (scope && !scopeIsCurrent(scope))) {
      return [];
    }
    return renderMentionMenu(query);
  }

  function addMention(filePath) {
    const text = typeof filePath === 'string' ? filePath.trim() : '';
    if (!text) {
      return false;
    }
    const known = mentionCandidates.find((file) => file.path === text);
    const chosen = known ? known.path : text;
    if (!mentionPaths.includes(chosen)) {
      mentionPaths = [...mentionPaths, chosen];
    }
    renderMentionChips();
    closeMentionMenu();
    return true;
  }

  function removeMention(filePath) {
    mentionPaths = mentionPaths.filter((item) => item !== filePath);
    renderMentionChips();
    return true;
  }

  function mentionQueryFromInput() {
    if (!composerInput) {
      return null;
    }
    const value = composerInput.value || '';
    const cursor = composerInput.selectionStart ?? value.length;
    const before = value.slice(0, cursor);
    const at = before.lastIndexOf('@');
    if (at < 0) {
      return null;
    }
    if (at > 0 && !/\s/.test(before[at - 1])) {
      return null;
    }
    const query = before.slice(at + 1);
    if (/[\s\n]/.test(query)) {
      return null;
    }
    return { at, query, cursor };
  }

  async function handleComposerInput() {
    const marker = mentionQueryFromInput();
    if (!marker) {
      closeMentionMenu();
      return;
    }
    await openMentionMenu(marker.query);
  }

  function removeMentionTokenFromInput(marker) {
    if (!marker || !composerInput) {
      return;
    }
    const value = composerInput.value || '';
    const next = `${value.slice(0, marker.at)}${value.slice(marker.cursor)}`;
    composerInput.value = next;
    const caret = marker.at;
    composerInput.setSelectionRange?.(caret, caret);
  }

  function renderTaskList() {
    if (!taskListEl) {
      return;
    }
    taskListEl.textContent = '';
    updateTaskChrome();
    for (const task of tasks) {
      const id = task.task_id;
      const expanded = expandedTaskIds.has(id);
      const isCurrentTask = taskIdOf(currentTask) === id;
      const item = makeNode('li', 'task-item');
      item.dataset.taskId = id;

      const row = makeNode('button', `task-row${isCurrentTask ? ' is-current' : ''}`);
      row.type = 'button';
      row.dataset.taskCommand = 'select';
      row.dataset.taskId = id;
      row.title = task.root || task.name;
      row.appendChild(makeNode('span', 'task-caret', expanded ? '▾' : '▸'));
      const nameNode = makeNode('span', 'task-name', task.name || task.task_id);
      nameNode.dataset.taskName = '';
      row.appendChild(nameNode);
      const rowEntry = makeNode('div', 'task-entry');
      rowEntry.appendChild(row);
      const removeTask = makeNode('button', 'task-delete', '×');
      removeTask.type = 'button';
      removeTask.dataset.taskCommand = 'delete-task';
      removeTask.dataset.taskId = id;
      removeTask.dataset.taskTitle = task.name || task.task_id;
      removeTask.dataset.taskRoot = task.root || '';
      removeTask.dataset.taskWriteInPlace = task.write_in_place === true ? 'true' : 'false';
      removeTask.title = `删除任务「${task.name || task.task_id}」`;
      removeTask.setAttribute('aria-label', `删除任务「${task.name || task.task_id}」`);
      rowEntry.appendChild(removeTask);
      item.appendChild(rowEntry);

      if (expanded) {
        const conversations = taskConversations.get(id);
        if (conversations === undefined) {
          loadTaskConversations(task);
        }
        const list = makeNode('ul', 'conversation-list');
        for (const conversation of conversations || []) {
          const isCurrentConversation = isCurrentTask
            && currentConversation?.conversation_id === conversation.conversation_id;
          const button = makeNode(
            'button',
            `conversation-row${isCurrentConversation ? ' is-current' : ''}`
              + `${conversation.draft ? ' is-draft' : ''}`,
          );
          button.type = 'button';
          button.dataset.taskCommand = 'conversation';
          button.dataset.conversationId = conversation.conversation_id;
          button.dataset.taskId = id;
          button.title = conversation.title || conversation.conversation_id;
          button.appendChild(makeNode('span', 'conversation-dot'));
          button.appendChild(makeNode(
            'span',
            'conversation-name',
            conversation.title || '未命名对话',
          ));
          const entry = makeNode('li', 'conversation-entry');
          entry.appendChild(button);
          const remove = makeNode('button', 'conversation-delete', '×');
          remove.type = 'button';
          remove.dataset.taskCommand = 'delete-conversation';
          remove.dataset.deleteConversationId = conversation.conversation_id;
          remove.dataset.conversationTitle = conversation.title || '未命名对话';
          remove.title = `删除「${conversation.title || '未命名对话'}」`;
          remove.setAttribute('aria-label', `删除「${conversation.title || '未命名对话'}」`);
          entry.appendChild(remove);
          list.appendChild(entry);
        }
        if (isCurrentTask) {
          // 「＋ 新对话」只挂在当前任务下面，切换任务时跟着当前任务走。
          const add = makeNode('button', 'conversation-add', '＋ 新对话');
          add.type = 'button';
          add.dataset.taskCommand = 'create-conversation';
          add.dataset.taskId = id;
          const entry = makeNode('li');
          entry.appendChild(add);
          list.appendChild(entry);
        }
        if (!(conversations || []).length && !isCurrentTask) {
          const entry = makeNode('li');
          entry.appendChild(makeNode('p', 'conversation-empty', '还没有对话'));
          list.appendChild(entry);
        }
        item.appendChild(list);
      }
      taskListEl.appendChild(item);
    }
  }

  async function loadTaskConversations(task) {
    if (!bridge || !task?.root || taskConversations.has(task.task_id)) {
      return;
    }
    const id = task.task_id;
    taskConversations.set(id, []);
    try {
      const response = await bridge.listConversations(task.root);
      if (response?.ok) {
        taskConversations.set(id, response.conversations || []);
      }
    } catch {
      // 单个任务的对话索引坏掉时只留空列表，不影响其它任务。
    }
    renderTaskList();
  }

  async function refreshWorkspace() {
    if (!bridge || !workspaceLoaded) {
      return;
    }
    try {
      const listing = await bridge.listWorkspace({ workspaceRoot });
      if (listing?.ok) {
        workspaceRoot = listing.workspace_root || workspaceRoot;
        tasks = Array.isArray(listing.tasks) ? listing.tasks : [];
        renderTaskList();
      }
    } catch {
      // 工作区暂时读不到时保留现有列表，不伪造任务。
    }
  }

  async function initWorkspace() {
    if (!bridge) {
      return false;
    }
    if (workspaceLoaded) {
      return true;
    }
    if (workspaceReadyPromise) {
      return workspaceReadyPromise;
    }
    workspaceReadyPromise = (async () => {
      workspaceLoading = true;
      try {
        const info = await bridge.getWorkspaceRoot();
        if (info?.workspace_root) {
          workspaceRoot = info.workspace_root;
          if (taskWorkspaceHint) {
            taskWorkspaceHint.textContent = `工作区：${workspaceRoot}`;
          }
        }
        const listing = await bridge.listWorkspace({ workspaceRoot });
        if (listing?.ok) {
          workspaceRoot = listing.workspace_root || workspaceRoot;
          tasks = Array.isArray(listing.tasks) ? listing.tasks : [];
          workspaceLoaded = true;
          // 启动时主进程已恢复当前任务；渲染侧选中同一任务并高亮。
          // 首次恢复不是“切换任务”，任务 ID 未变时不误清本不存在的画布。
          const restored = info?.current_task;
          if (restored?.task_id && !currentTask) {
            // 用户自选文件夹里的任务不在应用工作区列表中，也要让当前任务可见。
            if (!tasks.some((item) => item.task_id === restored.task_id)) {
              tasks = [restored, ...tasks];
            }
            currentTask = tasks.find((item) => item.task_id === restored.task_id) || restored;
            renderTaskList();
            const previousTaskId = taskIdOf(currentTask);
            const opened = await bridge.openTask(restored.root);
            if (opened?.ok) {
              await applyOpenedTask(opened, previousTaskId);
            } else {
              updateTaskTitle();
            }
          }
          renderTaskList();
        }
        return workspaceLoaded;
      } catch {
        // sidecar 未就绪时保持空态，状态栏会继续如实显示。
        return false;
      } finally {
        workspaceLoading = false;
        renderTaskList();
        if (!workspaceLoaded) {
          // 允许 sidecar 就绪后重试，而不是把失败结果永久缓存。
          workspaceReadyPromise = null;
        }
      }
    })();
    return workspaceReadyPromise;
  }

  function clearTaskCanvas() {
    // 切换任务时画布属于上一个任务，清掉真实影像、预览与结果，恢复空态。
    viewingRaster = null;
    previewOnly = false;
    folderListing = null;
    // 勾选与快视图缓存也属于上一个任务，换任务必须清空，避免拿旧路径对比。
    resetFolderCompareSelection();
    // 对话流缓存同样按任务隔离；换任务必须整批丢弃，避免把上一个任务的
    // 方案卡 / 结果卡串到新任务里。
    conversationLiveCache.clear();
    setState('empty', { announce: false, updateUrl: false });
    renderFolderListing();
  }

  function firstConversation(conversations) {
    return Array.isArray(conversations) && conversations.length ? conversations[0] : null;
  }

  async function openConversationById(conversationId) {
    if (!bridge || !currentTask || !conversationId) {
      return { ok: false, message: '当前没有可读取的对话' };
    }
    const scope = taskScope();
    // 先按「切走瞬间」的 DOM 暂存当前对话，再异步读取目标对话；
    // 目标命中缓存时直接挂回，方案卡 / 结果卡与确认按钮都保持原样。
    const previousConversation = currentConversation;
    const previousConversationId = previousConversation?.conversation_id || '';
    // 开始切换就推进打开令牌，作废所有更早发出的 hydrate / 打开请求。
    const openToken = conversationSwitchGuard.beginSwitch();
    stashLiveConversation(previousConversationId);
    // 闭合身份窗口：getConversation 等待期间不能再把旧对话当成当前对话。
    // 旧 hydrate 的 conversationStillCurrent(旧 id) 会立刻为 false，
    // 不得再写对话区 DOM、pendingPlans、liveResult 或画布。
    currentConversation = null;
    if (isDraftConversationId(conversationId)) {
      // 草稿只从内存列表恢复，不访问 sidecar，也不占对话编号。
      const draft = (taskConversations.get(scope.taskId) || [])
        .find((item) => item.conversation_id === conversationId);
      if (!draft) {
        return { ok: false, message: '找不到这段草稿对话' };
      }
      currentConversation = draft;
      if (!restoreLiveConversation(conversationId, draft)) {
        renderConversation(draft);
      }
      resetMentions();
      renderTaskList();
      updateTaskTitle();
      return { ok: true, conversation: draft };
    }
    const response = await bridge.getConversation(scope.taskRoot, conversationId);
    if (!scopeIsCurrent(scope) || !conversationSwitchGuard.isCurrent(openToken)) {
      // 对话属于发起任务，或已被更新的一次打开取代：
      // 不重绘当前任务，也不把旧任务的对话身份带过来。
      return { ...(response || {}), stale: true };
    }
    if (!response?.ok) {
      showToast(response?.message || '读取对话失败');
      // 读取失败时把旧对话对象和 DOM 一起挂回去，保证身份与对话区一致。
      currentConversation = previousConversation;
      if (!restoreLiveConversation(previousConversationId, previousConversation)
        && previousConversation) {
        // 旧对话恰好仍在 hydrate（半截 DOM 已丢弃）时缓存恢复会返回 false，
        // 至少按已知消息重绘，不能只留下空对话区。
        renderConversation(previousConversation);
      }
      return response || { ok: false };
    }
    currentConversation = response.conversation;
    expandedTaskIds.add(scope.taskId);
    if (!restoreLiveConversation(conversationId, response.conversation)) {
      renderConversation(response.conversation);
      // 内存里没有活卡缓存（例如整窗重启）：按会话 JSON 里的 cards 重建 DOM。
      await hydrateConversationCards(response.conversation);
    }
    // hydrate 等异步恢复期间又切走了：不把旧对话的标题、摘要写回当前任务。
    if (!conversationSwitchGuard.isCurrent(openToken)) {
      return { ...response, stale: true };
    }
    resetMentions();
    renderTaskList();
    updateTaskTitle();
    return response;
  }

  async function applyOpenedTask(response, previousTaskId) {
    const task = response?.task;
    if (!task) {
      return response;
    }
    const changed = previousTaskId !== task.task_id;
    upsertTask(task);
    currentTask = task;
    expandedTaskIds.add(task.task_id);
    const conversations = Array.isArray(response.conversations) ? response.conversations : [];
    taskConversations.set(task.task_id, conversations);
    if (changed) {
      clearTaskCanvas();
      resetMentions();
      currentConversation = firstConversation(conversations);
      // 切任务后先回到文件夹页，列出新当前任务的真实目录。
      setRightPaneMode('folder', { refresh: false });
    } else {
      // 同一任务被重新打开/导入时也重新读取可见集合，避免沿用导入前的候选。
      invalidateMentionCandidates();
      if (!currentConversation) {
        currentConversation = firstConversation(conversations);
      }
    }
    renderTaskList();
    await refreshFolderListing();
    if (currentConversation) {
      await openConversationById(currentConversation.conversation_id);
    } else {
      updateTaskTitle();
    }
    return response;
  }

  async function selectTaskById(taskId) {
    const task = tasks.find((item) => item.task_id === taskId);
    if (!task) {
      return { ok: false, message: '找不到任务' };
    }
    if (!requireBridge('打开任务')) {
      return { ok: false, message: 'bridge_unavailable' };
    }
    const previousTaskId = taskIdOf(currentTask);
    try {
      const response = await bridge.openTask(task.root);
      if (!response?.ok) {
        showToast(response?.message || '打开任务失败');
        return response || { ok: false };
      }
      return applyOpenedTask(response, previousTaskId);
    } catch (error) {
      showToast(error?.message || '打开任务失败');
      return { ok: false, message: error?.message || '打开任务失败' };
    }
  }

  async function openTaskThroughUi(taskRoot) {
    if (!requireBridge('打开任务')) {
      return { ok: false, message: 'bridge_unavailable' };
    }
    if (!taskRoot) {
      return { ok: false, message: 'task_root 不能为空' };
    }
    const previousTaskId = taskIdOf(currentTask);
    try {
      const response = await bridge.openTask(taskRoot);
      if (!response?.ok) {
        showToast(response?.message || '打开任务失败');
        return response || { ok: false };
      }
      return applyOpenedTask(response, previousTaskId);
    } catch (error) {
      showToast(error?.message || '打开任务失败');
      return { ok: false, message: error?.message || '打开任务失败' };
    }
  }

  /**
   * 选取任意文件夹导入为任务：有 task.json 由主进程按打开处理，没有则由
   * sidecar 在工作区新建任务并登记源文件夹里的影像路径。源文件夹保持不动。
   */
  async function importFolderThroughUi(folderPath) {
    if (!requireBridge('导入文件夹')) {
      return { ok: false, message: 'bridge_unavailable' };
    }
    if (!folderPath) {
      return { ok: false, message: 'folder_path 不能为空' };
    }
    const previousTaskId = taskIdOf(currentTask);
    try {
      const response = await bridge.importFolder(folderPath);
      if (!response?.ok) {
        showToast(response?.message || '导入任务文件夹失败');
        return response || { ok: false };
      }
      const applied = await applyOpenedTask(response, previousTaskId);
      const label = response.task?.name || response.task?.task_id || '';
      showToast(response.imported
        ? `已导入任务「${label}」`
        : `已打开任务「${label}」`);
      return applied;
    } catch (error) {
      showToast(error?.message || '导入任务文件夹失败');
      return { ok: false, message: error?.message || '导入任务文件夹失败' };
    }
  }

  /**
   * 把用户选中的文件夹变成任务：文件夹就是任务根，已有影像只登记不复制。
   * 已有 task.json 时由 sidecar 直接打开。
   */
  async function createTaskInFolderThroughUi(folderPath) {
    if (!requireBridge('新建任务')) {
      return { ok: false, message: 'bridge_unavailable' };
    }
    if (!folderPath) {
      return { ok: false, message: 'folder_path 不能为空' };
    }
    const previousTaskId = taskIdOf(currentTask);
    try {
      const response = await bridge.createTaskInFolder(folderPath);
      if (!response?.ok) {
        showToast(response?.message || '新建任务失败');
        return response || { ok: false };
      }
      const applied = await applyOpenedTask(response, previousTaskId);
      const label = response.task?.name || response.task?.task_id || '';
      showToast(response.opened
        ? `已打开任务「${label}」`
        : `已在此文件夹新建任务「${label}」`);
      return applied;
    } catch (error) {
      showToast(error?.message || '新建任务失败');
      return { ok: false, message: error?.message || '新建任务失败' };
    }
  }

  /** 「新建任务…」：先弹系统文件夹选择框；取消时不建任务。 */
  async function createTaskDialogThroughUi() {
    if (!requireBridge('新建任务')) {
      return { ok: false, message: 'bridge_unavailable' };
    }
    try {
      const response = await bridge.createTaskDialog();
      if (response?.canceled) {
        return response;
      }
      if (!response?.ok) {
        showToast(response?.message || '新建任务失败');
        return response || { ok: false };
      }
      const previousTaskId = taskIdOf(currentTask);
      const applied = await applyOpenedTask(response, previousTaskId);
      const label = response.task?.name || response.task?.task_id || '';
      showToast(response.opened
        ? `已打开任务「${label}」`
        : `已在此文件夹新建任务「${label}」`);
      return applied;
    } catch (error) {
      showToast(error?.message || '新建任务失败');
      return { ok: false, message: error?.message || '新建任务失败' };
    }
  }

  /** 兼容旧调用/离线探针：按名称在应用工作区创建任务。 */
  async function createTaskThroughUi(name) {
    if (!requireBridge('新建任务')) {
      return { ok: false, message: 'bridge_unavailable' };
    }
    const chosen = String(name || '').trim() || '未命名任务';
    const previousTaskId = taskIdOf(currentTask);
    try {
      const response = await bridge.createTask(chosen);
      if (!response?.ok) {
        showToast(response?.message || '创建任务失败');
        return response || { ok: false };
      }
      const applied = await applyOpenedTask(response, previousTaskId);
      showToast(`已新建任务「${response.task?.name || chosen}」`);
      return applied;
    } catch (error) {
      showToast(error?.message || '创建任务失败');
      return { ok: false, message: error?.message || '创建任务失败' };
    }
  }

  function updateConversationSummary(conversation) {
    const summary = conversationSummary(conversation);
    if (!summary) {
      return null;
    }
    currentConversation = {
      ...summary,
      ...(Array.isArray(conversation?.messages) ? { messages: conversation.messages } : {}),
      ...(Array.isArray(conversation?.cards) ? { cards: conversation.cards } : {}),
    };
    if (currentTask?.task_id) {
      const existing = taskConversations.get(currentTask.task_id) || [];
      const next = existing.some((item) => item.conversation_id === summary.conversation_id)
        ? existing.map((item) => (
          item.conversation_id === summary.conversation_id ? summary : item
        ))
        : [...existing, summary];
      taskConversations.set(currentTask.task_id, next);
      upsertTask(currentTask);
    }
    renderTaskList();
    updateTaskTitle();
    setBodyTaskState();
    return summary;
  }

  // 草稿只活在内存里；用本地 draft-* id 让左右栏能切换它，但绝不写 index.json。
  let draftConversationSeq = 0;

  function isDraftConversationId(conversationId) {
    return typeof conversationId === 'string' && conversationId.startsWith('draft-');
  }

  /** 只在内存里的新对话草稿；发第一句话或出方案卡时才真正落盘。 */
  function makeDraftConversation(title) {
    draftConversationSeq += 1;
    return {
      conversation_id: `draft-${draftConversationSeq}`,
      title: typeof title === 'string' && title.trim() ? title.trim() : '新对话',
      created_at: '',
      updated_at: '',
      messages: [],
      cards: [],
      draft: true,
    };
  }

  function isDraftConversation(conversation = currentConversation) {
    return Boolean(conversation?.draft)
      && isDraftConversationId(conversation?.conversation_id);
  }

  /**
   * 首次发送时若任务还没有对话，只建一段内存草稿；真正落盘在
   * ``persistDraftConversation``（append 历史或方案卡出现时调用）。
   * 不清图层、影像、结果或文件夹页。
   */
  async function ensureCurrentConversation(scope = taskScope()) {
    if (!bridge || !scope?.taskRoot) {
      return null;
    }
    if (!scopeIsCurrent(scope)) {
      return null;
    }
    if (currentConversation) {
      return currentConversation;
    }
    currentConversation = makeDraftConversation();
    const existing = taskConversations.get(scope.taskId) || [];
    taskConversations.set(scope.taskId, [...existing, currentConversation]);
    expandedTaskIds.add(scope.taskId);
    renderTaskList();
    updateTaskTitle();
    return currentConversation;
  }

  /**
   * 把当前草稿真正写成会话 JSON。
   *
   * 编号由 sidecar 按已落盘对话数生成，草稿本身不占号；只有第一句话或
   * 第一张方案卡出现时才走到这里。成功后就地替换为真实摘要，后续消息
   * 都写同一个 conversation_id。
   */
  async function persistDraftConversation(scope = taskScope()) {
    if (!isDraftConversation()) {
      return currentConversation;
    }
    if (!bridge || !scope?.taskRoot) {
      return null;
    }
    const draftId = currentConversation.conversation_id;
    const title = currentConversation.title && currentConversation.title !== '新对话'
      ? currentConversation.title
      : undefined;
    let response;
    try {
      response = await bridge.createConversation(scope.taskRoot, title);
    } catch (error) {
      response = { ok: false, message: error?.message || '新建对话失败' };
    }
    if (!response?.ok) {
      if (scopeIsCurrent(scope)) {
        showToast(response?.message || '新建对话失败');
      }
      return null;
    }
    if (!scopeIsCurrent(scope)) {
      // 已切走：对话落在原任务，但不要把响应套到当前任务/当前对话上。
      return conversationSummary(response.conversation);
    }
    if (response.task) {
      currentTask = response.task;
      upsertTask(response.task);
    }
    expandedTaskIds.add(scope.taskId);
    const summary = updateConversationSummary(response.conversation);
    const existing = (taskConversations.get(currentTask.task_id) || [])
      .filter((item) => item.conversation_id !== draftId);
    if (summary && !existing.some((item) => item.conversation_id === summary.conversation_id)) {
      taskConversations.set(currentTask.task_id, [...existing, summary]);
    } else {
      taskConversations.set(currentTask.task_id, existing);
    }
    renderTaskList();
    return currentConversation;
  }

  /**
   * 把一条消息写进指定对话。
   *
   * 计算完成消息必须落在「发起计算的那段对话」，而不是等待期间用户切到的
   * 另一段；只有当前对话仍是它时才同步摘要，避免把旧对话顶到界面上。
   */
  async function appendMessageToConversation(scope, conversationId, role, content) {
    // 草稿还没有磁盘对话 id，必须先经 persistDraftConversation 落盘。
    if (!bridge || !scope?.taskRoot || !conversationId
      || isDraftConversationId(conversationId)) {
      return null;
    }
    try {
      // 始终写发起任务的 conversations/；切换任务后再返回也不会写进新任务。
      const response = await bridge.appendMessage(
        scope.taskRoot,
        conversationId,
        role,
        content,
      );
      if (!response?.ok) {
        if (scopeIsCurrent(scope)) {
          showToast(response?.message || '写入对话历史失败');
        }
        return null;
      }
      if (scopeIsCurrent(scope)
        && currentConversation?.conversation_id === conversationId) {
        updateConversationSummary(response.conversation);
      }
      return response.conversation;
    } catch (error) {
      if (scopeIsCurrent(scope)) {
        showToast(error?.message || '写入对话历史失败');
      }
      return null;
    }
  }

  async function appendHistoryMessage(role, content, options = {}) {
    const scope = options.scope || taskScope();
    if (!scope?.taskRoot) {
      return null;
    }
    let conversation = options.conversation
      || await ensureCurrentConversation(scope);
    // 草稿只有在这一刻（确实要写历史）才落盘；编号按已落盘对话数生成。
    if (conversation && isDraftConversation(conversation)) {
      const persisted = await persistDraftConversation(scope);
      conversation = persisted?.conversation_id ? currentConversation : null;
    }
    if (!conversation?.conversation_id) {
      return null;
    }
    return appendMessageToConversation(
      scope,
      conversation.conversation_id,
      role,
      content,
    );
  }

  /**
   * 新对话先只在内存里当草稿，不调用 /conversation/create，也不占编号。
   * 不清当前影像、结果或画布；发出第一句话或出现方案卡时才落盘。
   */
  async function startNewConversation(title) {
    if (!requireBridge('新建对话')) {
      return { ok: false, message: 'bridge_unavailable' };
    }
    if (!currentTask) {
      showToast('当前还没有任务；请先新建任务或打开一景影像。');
      return { ok: false, message: '尚未选择任务' };
    }
    // 旧对话的活卡与 liveResult 先暂存；切回时再恢复该对话自己的结果，
    // openedRaster 仍保持不动，避免新建对话误关当前影像。
    const previousConversationId = currentConversation?.conversation_id || '';
    stashLiveConversation(previousConversationId);
    currentConversation = makeDraftConversation(title);
    const existing = taskConversations.get(currentTask.task_id) || [];
    taskConversations.set(currentTask.task_id, [...existing, currentConversation]);
    expandedTaskIds.add(currentTask.task_id);
    clearLiveConversation();
    resetMentions();
    composerInput.value = '';
    renderTaskList();
    updateTaskTitle();
    showToast('已新建对话（发送后才会保存）');
    return { ok: true, conversation: { ...currentConversation } };
  }

  /** 判断任务根是否在应用工作区内；只用于确认文案，真正删除由主进程再校验。 */
  function taskRootWithinWorkspace(taskRoot) {
    const root = String(taskRoot || '').replace(/[\\/]+$/, '');
    const workspace = String(workspaceRoot || '').replace(/[\\/]+$/, '');
    if (!root || !workspace || root === workspace) {
      return false;
    }
    return root.startsWith(`${workspace}/`) || root.startsWith(`${workspace}\\`);
  }

  /**
   * 删除一个任务。用户自选文件夹（write_in_place）或工作区外目录只取消登记，
   * 不递归删除用户目录；只有应用工作区内自建的任务目录才连同目录一起删。
   */
  async function deleteTaskById(taskId) {
    const wantedId = String(taskId || '');
    const task = wantedId
      ? tasks.find((item) => item.task_id === wantedId)
      : (tasks.find((item) => item.task_id === taskIdOf(currentTask)) || tasks[0]);
    if (!task) {
      return { ok: false, message: '找不到任务' };
    }
    if (!bridge || !bridge.deleteTask) {
      return { ok: false, message: 'bridge_unavailable' };
    }
    const label = task.name || task.task_id;
    const inPlace = task.write_in_place === true || !taskRootWithinWorkspace(task.root);
    const confirmed = typeof window.confirm === 'function'
      ? window.confirm(inPlace
        ? `从任务列表移除「${label}」？\n只会删除应用写入的 task.json、layers.json，文件夹里的影像和结果保持不动。`
        : `删除任务「${label}」？\n这会删除任务文件夹 ${task.root} 及其中的对话和结果，删除后无法恢复。`)
      : true;
    if (!confirmed) {
      return { ok: false, canceled: true };
    }
    let response;
    try {
      response = await bridge.deleteTask(task.root);
    } catch (error) {
      response = { ok: false, message: error?.message || '删除任务失败' };
    }
    if (!response?.ok) {
      showToast(response?.message || '删除任务失败');
      return response || { ok: false };
    }
    const deletedId = task.task_id;
    const wasCurrent = taskIdOf(currentTask) === deletedId;
    tasks = tasks.filter((item) => item.task_id !== deletedId);
    taskConversations.delete(deletedId);
    expandedTaskIds.delete(deletedId);
    if (wasCurrent) {
      clearLiveConversation();
      clearLiveResult();
      currentTask = null;
      currentConversation = null;
      clearTaskCanvas();
      updateTaskTitle();
      setBodyTaskState();
    }
    await refreshWorkspace();
    if (wasCurrent) {
      const next = tasks[0];
      if (next) {
        await selectTaskById(next.task_id);
      } else {
        renderTaskList();
        renderFolderListing();
        updateTaskTitle();
        setBodyTaskState();
      }
    }
    showToast(response.mode === 'unregister'
      ? `已从列表移除「${label}」，没有删除文件夹`
      : `已删除任务「${label}」`);
    return response;
  }

  /**
   * 删除一段已落盘对话：先弹确认，再同时删会话 JSON 与 index.json。
   *
   * 删的是当前对话时，优先切到相邻对话；没有相邻对话就停在草稿空态，
   * 不白屏，也不让旧的 liveResult / 画布串到别的对话。
   */
  async function deleteConversationById(conversationId, title) {
    if (!bridge || !currentTask || !conversationId) {
      return { ok: false, message: '当前没有可删除的对话' };
    }
    const label = title || '这段对话';
    const confirmed = typeof window.confirm === 'function'
      ? window.confirm(`删除「${label}」？删除后无法恢复。`)
      : true;
    if (!confirmed) {
      return { ok: false, canceled: true };
    }
    const scope = taskScope();
    const wasCurrent = currentConversation?.conversation_id === conversationId;
    const existing = taskConversations.get(scope.taskId) || [];
    const index = existing.findIndex((item) => item.conversation_id === conversationId);
    const draft = isDraftConversationId(conversationId);
    let response;
    if (draft) {
      // 草稿不在磁盘上，只从内存列表移除，不调用 sidecar。
      response = {
        ok: true,
        conversations: existing.filter((item) => item.conversation_id !== conversationId),
      };
    } else {
      try {
        response = await bridge.deleteConversation(scope.taskRoot, conversationId);
      } catch (error) {
        response = { ok: false, message: error?.message || '删除对话失败' };
      }
    }
    if (!response?.ok) {
      if (scopeIsCurrent(scope)) {
        showToast(response?.message || '删除对话失败');
      }
      return response || { ok: false };
    }
    const remaining = Array.isArray(response.conversations)
      ? response.conversations
      : existing.filter((item) => item.conversation_id !== conversationId);
    taskConversations.set(scope.taskId, remaining);
    conversationLiveCache.delete(conversationId);
    if (!scopeIsCurrent(scope)) {
      return response;
    }
    if (wasCurrent) {
      // 先断开被删对话的 DOM、活卡与画布结果，避免残留成串话状态。
      clearLiveConversation();
      clearLiveResult();
      currentConversation = null;
      const next = remaining[Math.min(Math.max(index, 0), remaining.length - 1)];
      if (next) {
        await openConversationById(next.conversation_id);
      } else {
        // 没有相邻对话：停在草稿空态，下一次发送才落盘新对话。
        currentConversation = makeDraftConversation();
        taskConversations.set(scope.taskId, [currentConversation]);
        expandedTaskIds.add(scope.taskId);
        renderConversation({ messages: [] });
        applyStateVisibility();
        updateTaskTitle();
        setBodyTaskState();
      }
    }
    renderTaskList();
    updateTaskTitle();
    setBodyTaskState();
    showToast(`已删除「${label}」`);
    return response;
  }

  function openTaskModal() {
    if (!requireBridge('新建任务')) {
      return;
    }
    if (!taskModal) {
      return;
    }
    if (!taskWorkspaceHint) {
      return;
    }
    taskWorkspaceHint.textContent = workspaceRoot ? `工作区：${workspaceRoot}` : '工作区：正在读取…';
    taskNameInput.value = '未命名任务';
    taskModal.hidden = false;
    taskNameInput.focus();
    taskNameInput.select();
  }

  function closeTaskModal() {
    if (taskModal) {
      taskModal.hidden = true;
    }
  }

  async function submitTaskForm(event) {
    event?.preventDefault?.();
    if (!taskModal || taskModal.hidden) {
      return;
    }
    const name = taskNameInput?.value?.trim() || '未命名任务';
    if (taskSubmit) {
      taskSubmit.disabled = true;
    }
    const response = await createTaskThroughUi(name);
    if (taskSubmit) {
      taskSubmit.disabled = false;
    }
    if (response?.ok) {
      closeTaskModal();
    }
  }

  taskListEl?.addEventListener('click', async (event) => {
    const add = event.target.closest('[data-task-command="create-conversation"]');
    if (add) {
      event.stopPropagation();
      await startNewConversation();
      return;
    }
    const remove = event.target.closest('[data-task-command="delete-conversation"]');
    if (remove) {
      event.stopPropagation();
      await deleteConversationById(
        remove.dataset.deleteConversationId,
        remove.dataset.conversationTitle,
      );
      return;
    }
    const removeTask = event.target.closest('[data-task-command="delete-task"]');
    if (removeTask) {
      event.stopPropagation();
      await deleteTaskById(removeTask.dataset.taskId);
      return;
    }
    const conversation = event.target.closest('[data-conversation-id]');
    if (conversation) {
      event.stopPropagation();
      await openConversationById(conversation.dataset.conversationId);
      return;
    }
    const row = event.target.closest('[data-task-command="select"]');
    if (!row) {
      return;
    }
    const id = row.dataset.taskId;
    if (taskIdOf(currentTask) === id && expandedTaskIds.has(id)) {
      expandedTaskIds.delete(id);
      renderTaskList();
      return;
    }
    await selectTaskById(id);
  });

  document.querySelectorAll('[data-pane-tab]').forEach((tab) => {
    tab.addEventListener('click', () => {
      setRightPaneMode(tab.dataset.paneTab);
    });
  });

  viewFolderBtn?.addEventListener('click', async () => {
    const taskRoot = currentTask?.root || '';
    if (!taskRoot) {
      // 只切面板不够：没有任务时如实提示，不假装打开了一个目录。
      setRightPaneMode('folder');
      showToast('还没有当前任务；先新建任务或打开影像，再用系统文件管理器打开任务文件夹');
      return;
    }
    if (!bridge?.openTaskFolder) {
      setRightPaneMode('folder');
      showToast('当前环境不能调用系统文件管理器；已切到任务文件夹');
      return;
    }
    try {
      const result = await bridge.openTaskFolder(taskRoot);
      if (result?.ok) {
        // 同步把右栏切到文件夹，保留原来的文件浏览入口。
        setRightPaneMode('folder');
        showToast(`已在系统文件管理器中打开任务文件夹：${taskRoot}`);
      } else {
        showToast(result?.message || '打开任务文件夹失败');
      }
    } catch (error) {
      showToast(error?.message || '打开任务文件夹失败');
    }
  });

  folderRefreshBtn?.addEventListener('click', async () => {
    // 重新扫描当前任务的 input / results / reports；没有任务时只重画空态。
    if (!currentTask?.root) {
      renderFolderListing();
      return;
    }
    if (folderRefreshBtn.disabled) {
      return;
    }
    folderRefreshBtn.disabled = true;
    const label = folderRefreshBtn.textContent;
    folderRefreshBtn.textContent = '刷新中…';
    try {
      await refreshFolderListing();
    } finally {
      folderRefreshBtn.textContent = label || '刷新';
      folderRefreshBtn.disabled = false;
    }
  });

  folderGroups?.addEventListener('click', async (event) => {
    const file = event.target.closest('[data-folder-file]');
    if (!file) {
      return;
    }
    event.preventDefault();
    if (file.dataset.folderRaster !== 'true'
      && file.dataset.folderPreviewImage !== 'true') {
      showToast('当前只在画布预览栅格影像；报告文件暂不在这里打开');
      return;
    }
    await selectFolderFile(file.dataset.folderFile);
  });

  folderGroups?.addEventListener('change', (event) => {
    const select = event.target.closest('[data-folder-select]');
    if (!select) {
      return;
    }
    const changed = toggleFolderCompareSelection(
      select.dataset.folderSelect,
      select.checked,
    );
    // 超过两幅时 toggle 会拒绝；把复选框恢复为真实勾选状态。
    if (!changed) {
      select.checked = folderCompareSelectionHas(select.dataset.folderSelect);
    }
  });

  folderCompareBtn?.addEventListener('click', () => {
    if (!folderCompareBtn.disabled) {
      enterFolderCompare();
    }
  });
  folderCompareConfirmBtn?.addEventListener('click', () => {
    if (!folderCompareConfirmBtn.disabled) {
      confirmFolderCompareGrid();
    }
  });
  folderCompareClearBtn?.addEventListener('click', clearFolderCompareSelection);
  folderCompareDockExitBtn?.addEventListener('click', () => exitFolderCompare());
  folderCompareModeBtn?.addEventListener('click', () => toggleFolderCompareMode());
  folderCompareExitBtn?.addEventListener('click', () => exitFolderCompare());

  function renderSidecar(status) {
    sidecarStatus = status || null;
    const ready = Boolean(status?.ok);
    const starting = status?.state === 'starting' || status?.state === 'idle';
    const detail = status?.detail || '本地计算服务状态未知';
    const summary = ready ? '已连接' : starting ? '启动中' : '未就绪';

    if (statusbar) {
      statusbar.title = `本地计算服务：${summary} — ${detail}`;
    }
    if (aboutSidecar) {
      aboutSidecar.textContent = `${summary} — ${detail}`;
    }
    updateStatusLine();
    if (ready) {
      initWorkspace();
    }
  }

  /**
   * 记录当前预览是否被降采样，并在画井 HUD 里如实标注。
   *
   * 快视图默认最长边 2048 像素；更大的源影像仍会被降采样，不能让人误以为
   * 放大后看到的是全分辨率原始像素。
   */
  function updatePreviewNotice(result) {
    const preview = result?.preview || {};
    const width = Number(preview.width);
    const height = Number(preview.height);
    const sourceWidth = Number(preview.sourceWidth);
    const sourceHeight = Number(preview.sourceHeight);
    const downsampled = Number.isFinite(width) && Number.isFinite(height)
      && Number.isFinite(sourceWidth) && Number.isFinite(sourceHeight)
      && width > 0 && height > 0
      && (width < sourceWidth || height < sourceHeight);
    previewNotice = downsampled
      ? { width, height, sourceWidth, sourceHeight }
      : null;
    renderPreviewNotice();
  }

  function renderPreviewNotice() {
    if (!previewFlag) {
      return;
    }
    previewFlag.hidden = !previewNotice;
    if (!previewNotice) {
      previewFlag.removeAttribute('title');
      return;
    }
    previewFlag.textContent = '预览 · 非原始分辨率';
    previewFlag.title = `预览 ${previewNotice.width} × ${previewNotice.height}，`
      + `源影像 ${previewNotice.sourceWidth} × ${previewNotice.sourceHeight}`;
  }

  function fitCanvas() {
    canvasView.fit();
    renderPreviewNotice();
    updateCanvasOverlays(canvasView.getState());
  }

  function parseEpsgCode(value) {
    const match = /(\d{4,6})/.exec(String(value || ''));
    return match ? Number(match[1]) : null;
  }

  function rasterSceneMetadata(raster) {
    const scene = raster?.scene || {};
    const file = Array.isArray(scene.files) ? scene.files[0] : null;
    const metadata = file?.metadata || scene.metadata;
    if (metadata) {
      return metadata;
    }
    if (Number.isFinite(Number(scene.width)) && Array.isArray(scene.transform)) {
      return scene;
    }
    return null;
  }

  /** 当前画布正在展示的那张图，以及它对应的地理参考/预览尺寸。 */
  function activeCanvasRaster() {
    const hasLive = Boolean(liveResult) && isOpenedView() && !previewOnly;
    if (hasLive) {
      return {
        image: sceneResult,
        preview: liveResult,
        metadata: rasterSceneMetadata(viewingRaster) || rasterSceneMetadata(openedRaster),
      };
    }
    if (viewingRaster) {
      return {
        image: scenePlan,
        preview: viewingRaster.preview || {},
        metadata: rasterSceneMetadata(viewingRaster),
      };
    }
    if (currentState === 'result' || currentState === 'compare') {
      return { image: sceneResult, preview: {}, metadata: null };
    }
    return { image: scenePlan, preview: {}, metadata: null };
  }

  /**
   * 每个源像元的地面米数。投影坐标系直接取像元大小；经纬度坐标系按
   * 影像中心纬度把度换算成米，避免把 0.0001° 当成 0.0001 m。
   */
  function groundMetersPerSourcePixel(metadata) {
    if (!metadata) {
      return null;
    }
    const resolution = Array.isArray(metadata.resolution) ? metadata.resolution : [];
    const transform = Array.isArray(metadata.transform) ? metadata.transform : [];
    const rawX = Math.abs(Number(resolution[0] ?? transform[0]));
    if (!Number.isFinite(rawX) || rawX <= 0) {
      return null;
    }
    const epsg = Number(metadata.crs_epsg) || parseEpsgCode(metadata.crs);
    const crsText = String(metadata.crs || metadata.crs_wkt || '');
    const geographic = epsg === 4326
      || /geogcs|geographic|\b4326\b/i.test(crsText);
    if (!geographic) {
      return epsg ? rawX : null;
    }
    const width = Number(metadata.width);
    const height = Number(metadata.height);
    if (!Number.isFinite(width) || !Number.isFinite(height) || transform.length < 6) {
      return null;
    }
    const latitude = Number(transform[3]) * (width / 2)
      + Number(transform[4]) * (height / 2)
      + Number(transform[5]);
    if (!Number.isFinite(latitude)) {
      return null;
    }
    const metersPerDegree = 111320 * Math.max(0.05, Math.cos((latitude * Math.PI) / 180));
    return rawX * metersPerDegree;
  }

  function geoResolutionText(metadata) {
    if (!metadata) {
      return '无地理参考';
    }
    const resolution = Array.isArray(metadata.resolution) ? metadata.resolution : [];
    const transform = Array.isArray(metadata.transform) ? metadata.transform : [];
    const rawX = Math.abs(Number(resolution[0] ?? transform[0]));
    const rawY = Math.abs(Number(resolution[1] ?? transform[4]));
    if (!Number.isFinite(rawX) || rawX <= 0 || !Number.isFinite(rawY) || rawY <= 0) {
      return '无地理参考';
    }
    const epsg = Number(metadata.crs_epsg) || parseEpsgCode(metadata.crs);
    const crsText = String(metadata.crs || metadata.crs_wkt || '');
    const geographic = epsg === 4326 || /geogcs|geographic|\b4326\b/i.test(crsText);
    if (geographic) {
      return `${Number(rawX.toPrecision(4))}° × ${Number(rawY.toPrecision(4))}°`;
    }
    if (!epsg) {
      return '无地理参考';
    }
    return `${Number(rawX.toPrecision(4))} × ${Number(rawY.toPrecision(4))} m`;
  }

  function niceScaleDistance(rawMeters) {
    if (!Number.isFinite(rawMeters) || rawMeters <= 0) {
      return null;
    }
    const exponent = Math.floor(Math.log10(rawMeters));
    const base = 10 ** exponent;
    const fraction = rawMeters / base;
    const multiplier = fraction < 1.5 ? 1 : fraction < 3.5 ? 2 : fraction < 7.5 ? 5 : 10;
    return multiplier * base;
  }

  function formatScaleDistance(meters) {
    if (!Number.isFinite(meters) || meters <= 0) {
      return '';
    }
    if (meters >= 1000) {
      const km = meters / 1000;
      return `${Number(km.toFixed(km < 10 ? 2 : 1))} km`;
    }
    if (meters >= 1) {
      return `${Number(meters.toFixed(meters < 10 ? 1 : 0))} m`;
    }
    return `${Number((meters * 100).toFixed(0))} cm`;
  }

  /**
   * 比例尺随缩放变化；鹰眼框表示当前视口在整幅影像中的位置和大小。
   * 两者都只读画布状态和真实地理参考，没有地理参考时比例尺明确写「无地理参考」。
   */
  function updateCanvasOverlays(state) {
    const zoom = Number(state?.zoom);
    const panX = Number(state?.panX) || 0;
    const panY = Number(state?.panY) || 0;
    const active = activeCanvasRaster();
    const image = active.image;
    const hold = image?.closest?.('.raster-hold');
    if (hudResolution) {
      hudResolution.textContent = geoResolutionText(active.metadata);
    }
    if (!image || !hold || !image.getAttribute('src')) {
      if (overviewBox) {
        overviewBox.hidden = true;
      }
      if (scaleText) {
        scaleText.textContent = '无地理参考';
      }
      if (scaleBar) {
        scaleBar.style.width = '0px';
      }
      scaleReadout?.setAttribute('data-georef', 'false');
      return;
    }

    const preview = active.preview || {};
    const naturalWidth = Number(image.naturalWidth)
      || Number(preview.previewWidth)
      || Number(preview.previewSourceWidth)
      || Number(preview.width)
      || Number(preview.sourceWidth);
    const naturalHeight = Number(image.naturalHeight)
      || Number(preview.previewHeight)
      || Number(preview.previewSourceHeight)
      || Number(preview.height)
      || Number(preview.sourceHeight);
    const baseWidth = Number(hold.clientWidth);
    const baseHeight = Number(hold.clientHeight);
    const ratio = Math.max(1e-9, zoom || 1);
    if (!(naturalWidth > 0) || !(naturalHeight > 0) || !(baseWidth > 0) || !(baseHeight > 0)) {
      if (overviewBox) {
        overviewBox.hidden = true;
      }
      return;
    }

    const aspect = naturalWidth / naturalHeight;
    const contentWidth = baseWidth / baseHeight > aspect ? baseHeight * aspect : baseWidth;
    const contentHeight = baseWidth / baseHeight > aspect ? baseHeight : baseWidth / aspect;
    const screenWidth = contentWidth * ratio;
    const screenHeight = contentHeight * ratio;
    const imageLeft = baseWidth / 2 + panX - screenWidth / 2;
    const imageTop = baseHeight / 2 + panY - screenHeight / 2;
    const visibleLeft = clamp(imageLeft, 0, baseWidth);
    const visibleRight = clamp(imageLeft + screenWidth, 0, baseWidth);
    const visibleTop = clamp(imageTop, 0, baseHeight);
    const visibleBottom = clamp(imageTop + screenHeight, 0, baseHeight);
    const visibleWidth = visibleRight - visibleLeft;
    const visibleHeight = visibleBottom - visibleTop;
    if (overviewBox) {
      if (visibleWidth <= 0 || visibleHeight <= 0) {
        overviewBox.hidden = true;
      } else {
        overviewBox.hidden = false;
        overviewBox.style.left = `${((visibleLeft - imageLeft) / screenWidth) * 100}%`;
        overviewBox.style.top = `${((visibleTop - imageTop) / screenHeight) * 100}%`;
        overviewBox.style.width = `${(visibleWidth / screenWidth) * 100}%`;
        overviewBox.style.height = `${(visibleHeight / screenHeight) * 100}%`;
      }
    }

    if (!scaleText || !scaleBar) {
      return;
    }
    const metersPerSourcePixel = groundMetersPerSourcePixel(active.metadata);
    const sourceWidth = Number(active.metadata?.width)
      || Number(preview.previewSourceWidth)
      || Number(preview.sourceWidth)
      || naturalWidth;
    if (!metersPerSourcePixel || !Number.isFinite(sourceWidth) || sourceWidth <= 0) {
      scaleReadout?.setAttribute('data-georef', 'false');
      scaleText.textContent = '无地理参考';
      scaleBar.style.width = '0px';
      return;
    }
    const metersPerScreenPixel = (metersPerSourcePixel * sourceWidth) / screenWidth;
    const distance = niceScaleDistance(metersPerScreenPixel * 80);
    if (!distance) {
      scaleReadout?.setAttribute('data-georef', 'false');
      scaleText.textContent = '无地理参考';
      scaleBar.style.width = '0px';
      return;
    }
    const widthPx = clamp(distance / metersPerScreenPixel, 12, 180);
    const widthText = `${widthPx.toFixed(1)}px`;
    const firstReveal = !scaleBar.style.width || scaleBar.style.width === '0px';
    scaleReadout?.setAttribute('data-georef', 'true');
    scaleText.textContent = formatScaleDistance(distance);
    if (firstReveal) {
      // 空态首次恢复真实比例尺时直接给出宽度，避免从 0 开始的过渡卡住量测。
      scaleBar.style.transition = 'none';
      scaleBar.style.width = widthText;
      void scaleBar.offsetWidth;
      scaleBar.style.transition = '';
    } else {
      scaleBar.style.width = widthText;
    }
  }

  function closeMenus() {
    document.querySelectorAll('.menu-wrap.open').forEach((wrap) => {
      wrap.classList.remove('open');
      wrap.querySelector('.menu-trigger')?.setAttribute('aria-expanded', 'false');
    });
  }

  function openAbout() {
    aboutModal.hidden = false;
    aboutState.textContent = LABELS[currentState];
    renderSidecar(sidecarStatus);
    if (bridge) {
      bridge
        .getInfo()
        .then((info) => {
          aboutEnv.textContent = `Electron ${info.electron} · Chromium ${info.chrome} · Node ${info.node}`;
          if (info.sidecar) {
            renderSidecar(info.sidecar);
          }
        })
        .catch(() => {
          aboutEnv.textContent = '无法读取运行环境';
        });
    } else {
      aboutEnv.textContent = '浏览器静态预览（未在 Electron 中运行）';
    }
  }

  function closeAbout() {
    aboutModal.hidden = true;
  }

  /** 产品空态：清掉打包示意、鹰眼和底部图层名，只留画布里的空态提示。 */
  function clearCanvasForEmpty() {
    scenePlan.removeAttribute('src');
    scenePlan.alt = '尚未打开影像';
    scenePlan.dataset.compareSource = '';
    sceneResult.removeAttribute('src');
    sceneResult.alt = '尚未计算结果';
    const overviewSource = document.getElementById('overviewSourceImg');
    if (overviewSource) {
      overviewSource.removeAttribute('src');
      overviewSource.alt = '尚未打开影像';
    }
    const thumb = document.getElementById('sourceLayerThumb');
    if (thumb) {
      thumb.removeAttribute('src');
    }
    const name = document.getElementById('sourceLayerName');
    if (name) {
      name.textContent = '';
    }
    const desc = document.getElementById('sourceLayerDesc');
    if (desc) {
      desc.textContent = '';
    }
    const instr = document.getElementById('instrLayerSource');
    if (instr) {
      instr.textContent = '真彩 · 源影像';
    }
    const crs = document.getElementById('statusCrs');
    if (crs) {
      crs.textContent = '—';
    }
    const resolution = document.getElementById('statusResolution');
    if (resolution) {
      resolution.textContent = '—';
    }
    const size = document.getElementById('statusSize');
    if (size) {
      size.textContent = '—';
    }
    const chip = document.getElementById('displayChip');
    if (chip) {
      chip.textContent = '真彩 · (R,G,B)=B4/B3/B2';
    }
    updatePreviewNotice(null);
  }

  function restoreSampleAssets() {
    scenePlan.src = SAMPLE_SCENE_SRC;
    scenePlan.alt = '长春 Sentinel-2 真彩预览';
    sceneResult.src = SAMPLE_RESULT_SRC;
    sceneResult.alt = '长春 NDVI 伪彩色预览';
    const overviewSource = document.getElementById('overviewSourceImg');
    if (overviewSource) {
      overviewSource.src = SAMPLE_OVERVIEW_SRC;
    }
    const thumb = document.getElementById('sourceLayerThumb');
    if (thumb) {
      thumb.src = SAMPLE_OVERVIEW_SRC;
    }
    const name = document.getElementById('sourceLayerName');
    if (name) {
      name.textContent = 'S2L2A_20260918_Changchun.tif';
    }
    const desc = document.getElementById('sourceLayerDesc');
    if (desc) {
      desc.textContent = 'Sentinel-2 L2A 地表反射率，10 m';
    }
    const instr = document.getElementById('instrLayerSource');
    if (instr) {
      instr.textContent = '真彩 · 源影像';
    }
    const chip = document.getElementById('displayChip');
    if (chip) {
      chip.textContent = '真彩 · (R,G,B)=B4/B3/B2';
    }
    const crs = document.getElementById('statusCrs');
    if (crs) {
      crs.textContent = 'EPSG:32651';
    }
    const resolution = document.getElementById('statusResolution');
    if (resolution) {
      resolution.textContent = '10 m';
    }
    const size = document.getElementById('statusSize');
    if (size) {
      size.textContent = '4096 × 3472';
    }
    updatePreviewNotice(null);
    fitCanvas();
  }

  function describeOpenedScene(result) {
    const meta = result.scene?.files?.[0]?.metadata || result.scene?.metadata || {};
    const preview = result.preview || {};
    const crsText = meta.crs_epsg
      ? `EPSG:${meta.crs_epsg}`
      : (meta.crs || '坐标系未知');
    const resolution = Array.isArray(meta.resolution) && meta.resolution.length
      ? `${Number(meta.resolution[0]).toFixed(Number(meta.resolution[0]) < 1 ? 4 : 0)} m`
      : '';
    const sizeText = meta.width && meta.height
      ? `${meta.width} × ${meta.height}`
      : `${preview.sourceWidth || '?'} × ${preview.sourceHeight || '?'}`;
    const bands = Array.isArray(preview.bands) ? preview.bands : [];
    const ramp = typeof preview.ramp === 'string' ? preview.ramp : '';
    const isClassification = preview.mode === 'classification';
    // 单波段但带 ramp 的结果快视图已经是伪彩色像素，不能再写「灰度 · B1」。
    const isPseudocolor = bands.length === 1
      && Boolean(ramp)
      && (preview.mode === 'pseudocolor' || preview.mode === 'rgb');
    const bandList = bands.map((band) => `B${band}`).join('/');
    // 只有 sidecar 明确识别到传感器时才写「真彩」；否则如实写「多波段 RGB 回退」。
    const composition = typeof preview.composition === 'string' && preview.composition
      ? preview.composition
      : (bands.length === 3 ? `多波段 RGB 回退 · ${bandList}` : '');
    const bandText = isClassification
      ? (composition || '分类 · 背景色/水稻/玉米')
      : isPseudocolor
        ? resultRampChipText('结果', ramp, preview.vmin, preview.vmax)
        : bands.length === 3
          ? `${composition.replace(' · ', ' · (R,G,B)=')}`
          : bands.length === 1
            ? `灰度 · B${bands[0]}`
            : '快视图';
    const stretchNote = bands.length === 3 ? '，显示拉伸 2–98%，非数据改写' : '';
    return {
      crsText,
      resolution,
      sizeText,
      bandText,
      isResult: Boolean(result?.resultInfo?.isResult) || isPseudocolor,
      layerDesc: `${bandText.replace(' · ', '，')}快视图，${sizeText}${stretchNote}`,
    };
  }

  // ---------- 方案卡 / 结果卡落盘与整窗重启恢复 ----------
  // 会话 JSON 只保存路径与统计摘要；dataURL 仍然只存在于内存和当前画布。
  function planCardSnapshot(plan) {
    const isHrcfr = plan?.kind === 'hrcfr';
    const bands = {};
    for (const role of plan?.definition?.roles || []) {
      const item = plan?.bands?.[role] || {};
      bands[role] = {
        path: item.path || '',
        band: Number(item.band) >= 1 ? Number(item.band) : '',
        inferred: item.inferred === true,
      };
    }
    return {
      type: 'plan',
      version: 1,
      kind: isHrcfr ? 'hrcfr' : 'index',
      id: plan?.id || '',
      index: isHrcfr ? '' : (plan?.index || 'ndvi'),
      indexChosen: plan?.indexChosen !== false,
      ambiguous: Array.isArray(plan?.ambiguous) ? plan.ambiguous.slice() : [],
      sourcePath: plan?.sourcePath || '',
      sourceName: plan?.sourceName || '',
      soilL: Number.isFinite(Number(plan?.soilL)) ? Number(plan.soilL) : 0.5,
      bands,
      confirmed: plan?.confirmed === true,
      imageCandidates: (Array.isArray(plan?.imageCandidates) ? plan.imageCandidates : [])
        .filter((file) => file?.path)
        .map((file) => ({
          path: file.path,
          name: file.name || baseName(file.path),
        })),
      gridResampleConfirmed: plan?.gridResampleConfirmed === true,
      calibrationInputs: { ...(plan?.calibrationInputs || {}) },
    };
  }

  /** 按对话流顺序收集活卡；结果卡数据直接读它落盘时的 dataset.card。 */
  function collectConversationCards() {
    const cards = [];
    const turns = liveTranscript ? [...liveTranscript.children] : [];
    for (const turn of turns) {
      if (turn.hasAttribute('data-live-plan')) {
        const plan = pendingPlans.get(turn.dataset.planId);
        if (plan) {
          cards.push(planCardSnapshot(plan));
        }
        continue;
      }
      if (!turn.hasAttribute('data-live-result')) {
        continue;
      }
      let data = null;
      try {
        data = JSON.parse(turn.dataset.card || '');
      } catch {
        data = null;
      }
      if (!data || (data.type !== 'result' && data.type !== 'hrcfr-result')) {
        continue;
      }
      // 高分耕地提取结果卡自带来源快照与分类图路径，直接按落盘描述恢复。
      if (data.type === 'hrcfr-result') {
        cards.push(data);
        continue;
      }
      // 最新结果卡的来源快照只活在 liveResult 里；落盘前补进卡片描述。
      if (liveResult && liveResult.outputPath && liveResult.outputPath === data.outputPath) {
        data = {
          ...data,
          sourceLayerId: liveResult.sourceLayerId || data.sourceLayerId || '',
          sourceName: liveResult.sourceName || data.sourceName || '',
          sourcePreviewPath: liveResult.sourcePreviewPath || data.sourcePreviewPath || '',
          previewPath: data.previewPath || liveResult.previewPath || '',
          previewPngPath: data.previewPngPath || liveResult.previewPngPath || '',
        };
      }
      cards.push(data);
    }
    return cards;
  }

  /**
   * 把当前对话的方案卡 / 结果卡快照写回会话 JSON。
   *
   * 只写发起任务的对话；切走后返回也不会把旧卡写进新任务。
   */
  async function persistConversationCards(options = {}) {
    // 直接落盘立即作废所有未发出的定时快照，避免旧 cards 盖掉刚落盘的新结果卡。
    if (persistCardsTimer) {
      clearTimeout(persistCardsTimer);
      persistCardsTimer = null;
    }
    persistCardsState.invalidate();
    // 记下本次写盘的代数：await 返回后若已有更新的直接落盘（再次 invalidate），
    // 这次在途响应必须作废，不能覆盖或摘要更新成旧 cards。
    const writeGeneration = persistCardsState.current();
    const scope = options.scope || taskScope();
    const conversationId = options.conversationId
      || (options.conversation || currentConversation)?.conversation_id
      || '';
    if (!bridge || !scope?.taskRoot || !conversationId) {
      return null;
    }
    const cards = Array.isArray(options.cards)
      ? options.cards
      : collectConversationCards();
    try {
      // 把本次写盘代数一并交给 preload / 主进程 / sidecar：渲染侧代数只能挡
      // UI 摘要，磁盘必须以 sidecar 进程内的最大序号为准，防止旧 IPC 晚到后
      // 用不带来源快照的 cards 盖掉已经落盘的新结果卡。
      const response = await bridge.setConversationCards(
        scope.taskRoot,
        conversationId,
        cards,
        writeGeneration,
      );
      // sidecar 已按落盘代数拒绝这次旧写（不改盘）：按过期处理，不弹错。
      if (response?.stale) {
        return null;
      }
      // 在途写盘结果已过期：期间有更新的直接落盘，旧响应静默作废。
      if (!shouldApplyPersistWrite(writeGeneration)) {
        return null;
      }
      if (!response?.ok) {
        if (scopeIsCurrent(scope)) {
          showToast(response?.message || '写入对话卡片失败');
        }
        return null;
      }
      // 只有仍在看同一段对话时才更新当前摘要；切走后只写盘，不改新对话状态。
      if (scopeIsCurrent(scope)
        && response.conversation
        && response.conversation.conversation_id === currentConversation?.conversation_id) {
        updateConversationSummary(response.conversation);
      }
      return response.conversation;
    } catch (error) {
      // 失败返回同样要核代数；过期响应不得弹错，避免干扰更新的写盘。
      if (shouldApplyPersistWrite(writeGeneration) && scopeIsCurrent(scope)) {
        showToast(error?.message || '写入对话卡片失败');
      }
      return null;
    }
  }

  let persistCardsTimer = null;
  // 单调代数：直接落盘后前进，用来作废尚未发出的 250ms 快照与已发出的在途写盘。
  const persistCardsState = persistCardsApi?.createPersistCardsState?.()
    || { current: () => 0, invalidate: () => 0, isStale: () => false };
  // 对话打开令牌：开始切换就前进，让更早发出的 hydrate 在每次 await 后作废。
  const conversationSwitchGuard = persistCardsApi?.createConversationSwitchGuard?.()
    || { current: () => 0, beginSwitch: () => 0, isCurrent: () => true };
  // 正在 hydrate 的对话与进入时的打开令牌；stash 时据此丢弃半截 DOM，
  // finally 只有「id + 令牌」都匹配才清空，避免旧 hydrate 误清新一轮在途标志。
  let hydrateInFlight = null;

  function shouldApplyPersistWrite(writeGeneration) {
    return persistCardsApi?.shouldApplyPersistWrite
      ? persistCardsApi.shouldApplyPersistWrite(persistCardsState, writeGeneration)
      : !persistCardsState.isStale(writeGeneration);
  }

  // 对话 id 是 hydrate 的硬绑定；缺省不传时保持旧的调用行为。
  function conversationStillCurrent(conversationId) {
    return Boolean(conversationId)
      && persistCardsApi.conversationStillCurrent(conversationId, currentConversation);
  }

  /**
   * hydrate 内层每次 await 后的统一校验。
   *
   * 只看对话 id 不够：切走后很快切回同一 id 时，旧 hydrate 的 id 会重新命中，
   * 必须同时核对进入时的打开令牌。openToken 缺省（null/undefined/''）时只校验
   * id，兼容旧的内部调用；真正从 hydrateConversationCards 进入时总会带令牌。
   */
  function hydrateStillCurrent(conversationId, openToken) {
    if (!conversationId) {
      return true;
    }
    if (!conversationStillCurrent(conversationId)) {
      return false;
    }
    if (openToken === null || openToken === undefined || openToken === '') {
      return true;
    }
    return conversationSwitchGuard.isCurrent(openToken);
  }

  function schedulePersistConversationCards() {
    const scope = taskScope();
    const conversationId = currentConversation?.conversation_id || '';
    if (!conversationId) {
      return;
    }
    // 立刻拍下这次改动对应的卡片，避免 250ms 内切走对话后把旧卡写进新对话。
    const cards = collectConversationCards();
    const generation = persistCardsState.current();
    if (persistCardsTimer) {
      clearTimeout(persistCardsTimer);
    }
    persistCardsTimer = setTimeout(() => {
      persistCardsTimer = null;
      // 这 250ms 内已有直接落盘（如结果卡补了来源快照），旧快照必须丢弃。
      if (persistCardsState.isStale(generation)) {
        return;
      }
      void persistConversationCards({ scope, conversationId, cards });
    }, 250);
  }

  /** 把方案卡 JSON 重建为运行期 plan 对象；波段选择与确认状态都保留。 */
  function planFromCard(card) {
    if (card?.kind === 'hrcfr') {
      return {
        kind: 'hrcfr',
        id: card?.id || '',
        index: '',
        definition: intentApi.HRCFR,
        bands: {},
        missing: [],
        rolesInferred: false,
        ambiguous: [],
        indexChosen: true,
        sourcePath: card?.sourcePath || '',
        sourceName: card?.sourceName || '',
        scene: null,
        sceneByPath: {},
        sceneNames: {},
        imageCandidates: (Array.isArray(card?.imageCandidates) ? card.imageCandidates : [])
          .filter((file) => file?.path)
          .map((file) => ({ path: file.path, name: file.name || baseName(file.path) })),
        confirmed: card?.confirmed === true,
      };
    }
    const indexKey = intentApi.INDEXES[card?.index] ? card.index : 'ndvi';
    const definition = intentApi.INDEXES[indexKey];
    const plan = {
      id: card?.id || '',
      index: indexKey,
      definition,
      bands: {},
      missing: [],
      rolesInferred: false,
      ambiguous: Array.isArray(card?.ambiguous) ? card.ambiguous.slice() : [],
      indexChosen: card?.indexChosen !== false,
      soilL: Number.isFinite(Number(card?.soilL)) ? Number(card.soilL) : 0.5,
      sourcePath: card?.sourcePath || '',
      sourceName: card?.sourceName || '',
      scene: null,
      sceneByPath: {},
      sceneNames: {},
      imageCandidates: (Array.isArray(card?.imageCandidates) ? card.imageCandidates : [])
        .filter((file) => file?.path)
        .map((file) => ({ path: file.path, name: file.name || baseName(file.path) })),
      confirmed: card?.confirmed === true,
      // 网格重采样确认要等文件头元数据回来、签名稳定后再恢复。
      gridResampleConfirmed: false,
      calibrationInputs: { ...(card?.calibrationInputs || {}) },
    };
    const rawBands = card?.bands && typeof card.bands === 'object' ? card.bands : {};
    for (const role of definition.roles) {
      const item = rawBands[role] || {};
      plan.bands[role] = {
        path: item.path || '',
        band: Number(item.band) >= 1 ? Number(item.band) : '',
        inferred: item.inferred === true,
      };
    }
    updatePlanDerived(plan);
    return plan;
  }

  async function hydratePlanCard(card, targetConversationId = '', openToken = null) {
    const plan = planFromCard(card);
    appendPlanCard(plan);
    // 高分耕地提取没有角色行、网格和系数门禁；方案卡已经按确认状态锁好。
    if (plan.kind === 'hrcfr') {
      return plan;
    }
    // 角色行会在 metadata 缺失时懒加载；这里主动等齐，恢复后按钮状态立即正确。
    const paths = [];
    for (const role of plan.definition.roles) {
      const filePath = planRolePath(plan, role);
      if (filePath && !paths.some((item) => mentionPathKey(item) === mentionPathKey(filePath))) {
        paths.push(filePath);
      }
    }
    for (const filePath of paths) {
      if (!planSceneFor(plan, filePath)) {
        await ensurePlanScene(plan, filePath);
        // 异步读文件头期间已切走对话（或切回同一 id 但令牌已旧）：不得再改确认状态或重画角色行。
        if (!hydrateStillCurrent(targetConversationId, openToken)) {
          return null;
        }
      }
    }
    if (!hydrateStillCurrent(targetConversationId, openToken)) {
      return null;
    }
    // 签名在首次渲染时已按角色路径/波段固定，此时恢复确认不会又被清空。
    plan.gridResampleConfirmed = card?.gridResampleConfirmed === true;
    plan.calibrationInputs = { ...(card?.calibrationInputs || {}) };
    if (plan.card?.isConnected) {
      renderPlanRoles(plan, plan.bandsHolder);
    }
    return plan;
  }

  async function loadPreviewDataUrl(imagePath) {
    if (!imagePath || !bridge?.readPreviewImage) {
      return '';
    }
    try {
      const response = await bridge.readPreviewImage(imagePath);
      return response?.ok ? (response.dataUrl || '') : '';
    } catch {
      return '';
    }
  }

  /** 预览 PNG 丢失时，用现有 previewRaster 桥按结果 GeoTIFF 重新生成一次。 */
  async function regeneratePreview(rasterPath) {
    if (!rasterPath || !bridge?.previewRaster) {
      return null;
    }
    try {
      const response = await bridge.previewRaster(rasterPath);
      return response?.ok ? response : null;
    } catch {
      return null;
    }
  }

  /**
   * 用会话 JSON 的结果卡恢复全局 liveResult 与画布。
   *
   * 来源快照优先读 sourcePreviewPath；读不到才退回按 sourceLayerId 重新预览，
   * 绝不会拿结果图冒充来源侧。
   */
  async function restoreLiveResultFromCard(
    card,
    plan,
    targetConversationId = '',
    openToken = null,
  ) {
    // 每次异步等待后都确认目标对话与打开令牌都仍有效；切走再切回同一 id
    // 也不能让旧 hydrate 继续写全局 liveResult 或画布。
    const stale = () => !hydrateStillCurrent(targetConversationId, openToken);
    let resultDataUrl = await loadPreviewDataUrl(card?.previewPngPath);
    if (stale()) {
      return;
    }
    if (!resultDataUrl) {
      const regeneratedResult = await regeneratePreview(card?.outputPath);
      if (stale()) {
        return;
      }
      resultDataUrl = regeneratedResult?.previewDataUrl || '';
    }
    let sourceDataUrl = await loadPreviewDataUrl(card?.sourcePreviewPath);
    if (stale()) {
      return;
    }
    let sourcePreviewPath = card?.sourcePreviewPath || '';
    if (!sourceDataUrl && card?.sourceLayerId) {
      const regeneratedSource = await regeneratePreview(card.sourceLayerId);
      if (stale()) {
        return;
      }
      sourceDataUrl = regeneratedSource?.previewDataUrl || '';
      sourcePreviewPath = regeneratedSource?.preview?.previewPngPath
        || regeneratedSource?.preview?.previewPath
        || sourcePreviewPath;
    }
    // 真正写 liveResult 与画布前再校验一次，避免中途切走留下串话状态。
    if (stale()) {
      return;
    }
    clearPreviewResultInfo();
    const indexName = card?.indexName || plan?.definition?.name || '指数';
    const classification = card?.previewMode === 'classification'
      || card?.kind === 'hrcfr'
      || card?.indexKey === 'hrcfr';
    liveResult = {
      indexKey: card?.indexKey || plan?.index || '',
      indexName,
      outputPath: card?.outputPath || '',
      resultsDir: card?.resultsDir || '',
      previewPath: card?.previewPath || '',
      previewPngPath: card?.previewPngPath || '',
      previewMode: card?.previewMode || '',
      previewRamp: card?.previewRamp || '',
      previewVmin: card?.previewVmin ?? null,
      previewVmax: card?.previewVmax ?? null,
      previewStretchLimits: card?.previewStretchLimits || null,
      previewWidth: card?.previewWidth ?? null,
      previewHeight: card?.previewHeight ?? null,
      previewSourceWidth: card?.previewSourceWidth ?? null,
      previewSourceHeight: card?.previewSourceHeight ?? null,
      previewDataUrl: resultDataUrl,
      sourceLayerId: card?.sourceLayerId || '',
      sourceName: card?.sourceName || '',
      sourcePreviewDataUrl: sourceDataUrl,
      sourcePreviewPath,
      statistics: card?.statistics || null,
      completedAt: card?.completedAt || '',
      plan: plan || null,
    };
    liveCompare = false;
    compareMode = 'split';
    previewOnly = false;
    body.dataset.previewOnly = '';
    body.dataset.liveResultRetained = 'true';
    if (card?.sourceLayerId) {
      const sourceName = card.sourceName || baseName(card.sourceLayerId);
      viewingRaster = {
        sourcePath: card.sourceLayerId,
        fileName: sourceName,
        previewDataUrl: sourceDataUrl,
        scene: planSceneFor(plan, card.sourceLayerId) || plan?.scene || null,
      };
      body.classList.add('has-opened-raster');
      body.dataset.openState = 'opened';
      body.dataset.viewingSourcePath = card.sourceLayerId;
    }
    if (resultDataUrl) {
      sceneResult.src = resultDataUrl;
      sceneResult.alt = `${liveResult.sourceName || '来源影像'} 的 ${indexName} 计算结果`;
      if (liveResultThumb) {
        liveResultThumb.src = resultDataUrl;
      }
      if (liveOverviewResultImg) {
        liveOverviewResultImg.src = resultDataUrl;
        liveOverviewResultImg.alt = `${liveResult.sourceName || '来源影像'} 的 ${indexName} 结果总览`;
      }
    }
    if (liveResultName) {
      liveResultName.textContent = baseName(card?.outputPath) || `${indexName} 结果`;
    }
    if (liveResultDesc) {
      liveResultDesc.textContent = classification
        ? `${indexName}，UInt8 分类结果（0/1/2）`
        : `${indexName}，Float32，NoData = −9999`;
    }
    if (classification) {
      if (liveRamp) {
        liveRamp.hidden = true;
      }
      if (liveRampTicks) {
        liveRampTicks.textContent = '';
      }
    } else {
      const stats = card?.statistics || {};
      const tickValues = rampTickValues(
        stats,
        card?.previewVmin,
        card?.previewVmax,
        card?.previewStretchLimits,
      );
      if (liveRampImg) {
        liveRampImg.src = rampColorbarSrc(card?.previewRamp || '');
      }
      if (liveRampTicks && tickValues.length) {
        liveRampTicks.textContent = '';
        for (const value of tickValues) {
          liveRampTicks.appendChild(makeNode('span', '', formatNumber(value, 2)));
        }
      }
    }
    updateLiveResultChrome();
    applyStateVisibility();
    updateStatusLine();
    setRightPaneMode('canvas', { refresh: false });
    canvasView.refresh();
    updateCanvasOverlays(canvasView.getState());
  }

  /**
   * 从会话 JSON 的 cards 重建活卡。
   *
   * 顺序按落盘数组：先方案卡、后结果卡；只有最后一张结果卡接管全局
   * liveResult 与画布，和运行期「最新结果可对比」的语义一致。
   */
  async function hydrateConversationCards(conversation) {
    const cards = Array.isArray(conversation?.cards) ? conversation.cards : [];
    // 对话 id 是硬绑定；目标为空或异步等待期间已切走，都不能继续改 DOM。
    const targetConversationId = conversation?.conversation_id || '';
    if (!cards.length || !targetConversationId) {
      return false;
    }
    // 进入时记下打开令牌：即使切回同一 id，更早发出的 hydrate 也必须作废。
    const openToken = conversationSwitchGuard.current();
    const stillCurrent = () => hydrateStillCurrent(targetConversationId, openToken);
    const scope = taskScope();
    let lastResultCard = null;
    // 标记该对话 hydrate 未完成：若此刻被 stash，半截 DOM 不能进活卡缓存。
    // 同时记下打开令牌，finally 只有配对成功才清空。
    hydrateInFlight = { conversationId: targetConversationId, openToken };
    try {
      for (const card of cards) {
        if (!card || typeof card !== 'object' || scopeIsStale(scope)) {
          continue;
        }
        if (!stillCurrent()) {
          return false;
        }
        if (card.type === 'plan') {
          const plan = await hydratePlanCard(card, targetConversationId, openToken);
          // hydratePlanCard 返回 null 表示等元数据期间已经切走或令牌已旧。
          if (!plan || !stillCurrent()) {
            return false;
          }
        } else if (card.type === 'result') {
          const plan = pendingPlans.get(card.planId) || null;
          renderResultCardFromData(card, plan);
          lastResultCard = card;
        } else if (card.type === 'hrcfr-result') {
          // 高分耕地提取结果卡也接管 liveResult 与画布，恢复后仍是黑/绿/棕分类图。
          const plan = pendingPlans.get(card.planId) || null;
          renderHrcfrResultCardFromData(card, plan);
          lastResultCard = card;
        }
      }
      if (lastResultCard && stillCurrent()) {
        const plan = pendingPlans.get(lastResultCard.planId) || null;
        await restoreLiveResultFromCard(
          lastResultCard,
          plan,
          targetConversationId,
          openToken,
        );
        if (!stillCurrent()) {
          return false;
        }
      }
      return true;
    } finally {
      // 只有「同一对话 + 同一打开令牌」才清除；同一 id 重入时旧 finally
      // 不得把新一轮 hydrate 的在途标志误清掉。
      hydrateInFlight = persistCardsApi?.clearHydrateInFlight
        ? persistCardsApi.clearHydrateInFlight(
          hydrateInFlight,
          targetConversationId,
          openToken,
        )
        : (hydrateInFlight
          && hydrateInFlight.conversationId === targetConversationId
          && hydrateInFlight.openToken === openToken
          ? null
          : hydrateInFlight);
    }
  }

  function clearLiveConversation() {
    if (liveTranscript) {
      liveTranscript.textContent = '';
    }
    // setState(!keepOpened) 也会走到这里。只删除「当前对话」的缓存项：
    // 若清流后仍留着该对话的旧 fragment，下次切回会命中已被抽空的空壳，
    // 跳过 renderConversation 重绘，对话区就变空白。
    const conversationId = currentConversation?.conversation_id || '';
    if (conversationId) {
      conversationLiveCache.delete(conversationId);
    }
    pendingPlans.clear();
    planCounter = 0;
  }

  /**
   * 切走当前对话前，把对话流 DOM 与 pendingPlans 暂存到 conversationLiveCache。
   *
   * document 节点（含方案卡 / 结果卡及其事件监听）只是移入 DocumentFragment，
   * 不销毁；pendingPlans 复制一份，planCounter 也一并记住，切回时才能
   * 用原 plan 对象恢复确认按钮的绑定。没有实际内容时不建缓存，避免把
   * 「刚被清空的对话」误当成已缓存而跳过后续的磁盘历史重绘。
   */
  function stashLiveConversation(conversationId) {
    const hasContent = Boolean(liveTranscript?.firstChild)
      || pendingPlans.size > 0
      || Boolean(liveResult);
    // 该对话的 hydrate 还没完成就被切走：对话区 DOM 只有半截。
    // 若把它写进 conversationLiveCache，切回时 restore 会假成功并跳过磁盘
    // 完整 hydrate；这里直接丢弃半截 DOM，让 restore 返回 false。
    const discardIncomplete = persistCardsApi?.shouldDiscardIncompleteStash
      ? persistCardsApi.shouldDiscardIncompleteStash(conversationId, hydrateInFlight)
      : Boolean(conversationId)
        && Boolean(hydrateInFlight)
        && conversationId === hydrateInFlight.conversationId;
    if (conversationId && liveTranscript && hasContent) {
      const fragment = document.createDocumentFragment();
      while (liveTranscript.firstChild) {
        fragment.appendChild(liveTranscript.firstChild);
      }
      if (!discardIncomplete) {
        conversationLiveCache.set(conversationId, {
          fragment,
          pendingPlans: new Map(pendingPlans),
          planCounter,
          // 切回要用自己的 liveResult，避免 A 的结果留给 B、对比时串话。
          liveResult: persistCardsApi?.snapshotLiveResult
            ? persistCardsApi.snapshotLiveResult(liveResult)
            : null,
        });
      } else {
        // 丢弃半截 DOM，同时删掉可能残留的旧缓存，保证切回一定走磁盘 hydrate。
        conversationLiveCache.delete(conversationId);
      }
    }
    // 无论是否命中缓存，当前活动流的方案引用都不能带到下一段对话。
    pendingPlans.clear();
    planCounter = 0;
    // 全局结果属于刚切走的对话：清掉引用与对比标志，切回时再从缓存恢复。
    liveResult = null;
    liveCompare = false;
    compareMode = 'split';
    body.dataset.liveResultRetained = '';
    updateLiveResultChrome();
  }

  /**
   * 切回已缓存对话时，把暂存的 DOM 与 pendingPlans 原样恢复。
   * 返回 false 表示没有缓存，调用方应退回 renderConversation 重绘纯文本历史。
   */
  function restoreLiveConversation(conversationId, diskConversation = null) {
    const cached = conversationId ? conversationLiveCache.get(conversationId) : null;
    if (!cached) {
      return false;
    }
    // 取到缓存即移除键：下面会把 fragment 的子节点搬回对话流，若仍保留该键，
    // fragment 就成了空壳；下次切回命中空壳会跳过 renderConversation 而白屏。
    // 成功挂回后键已删除，下次切走时 stashLiveConversation 会重新暂存。
    conversationLiveCache.delete(conversationId);
    // 半截缓存（hydrate 未完成就切走）必须回退到磁盘完整 hydrate。
    if (cached.incomplete === true) {
      return false;
    }
    if (!cached.fragment?.firstChild) {
      // 空壳缓存（子节点已被搬走）没有可恢复内容，回退到磁盘重绘。
      return false;
    }
    if (liveTranscript) {
      liveTranscript.textContent = '';
      liveTranscript.appendChild(cached.fragment);
    }
    pendingPlans.clear();
    for (const [planId, plan] of cached.pendingPlans) {
      pendingPlans.set(planId, plan);
    }
    planCounter = cached.planCounter;
    // 文件夹点选预览会把 previewOnly 置为 true；切回对话后画布属于该对话的
    // 结果，必须清掉，否则 liveCompareAvailable() 永远为 false。
    previewOnly = false;
    body.dataset.previewOnly = '';
    clearPreviewResultInfo();
    // 切回要用自己的 liveResult，避免与另一段对话的对比串话。
    const restoredResult = persistCardsApi?.reattachLiveResult
      ? persistCardsApi.reattachLiveResult(cached.liveResult, pendingPlans)
      : null;
    const diskHasResult = Array.isArray(diskConversation?.cards)
      && diskConversation.cards.some((card) => card?.type === 'result');
    liveResult = restoredResult;
    liveCompare = false;
    compareMode = 'split';
    if (!restoredResult) {
      // 切走时本来就没有结果：明确清空，不能沿用 B 的全局结果。
      body.dataset.liveResultRetained = '';
      // 磁盘 cards 有结果卡、缓存却没有 liveResult（例如缓存里只留下了
      // 半截结果 DOM，或先前只在磁盘落盘）：不能把缓存当成成功，必须
      // 返回 false 让调用方走 hydrateConversationCards 从结果卡恢复。
      return !diskHasResult;
    }
    body.dataset.liveResultRetained = 'true';
    // 恢复该对话自己的结果画布与来源侧，避免 B 的图留在 A 上。
    if (restoredResult.previewDataUrl) {
      sceneResult.src = restoredResult.previewDataUrl;
      sceneResult.alt = `${restoredResult.sourceName || '来源影像'} 的 ${restoredResult.indexName} 计算结果`;
      if (liveResultThumb) {
        liveResultThumb.src = restoredResult.previewDataUrl;
      }
      if (liveOverviewResultImg) {
        liveOverviewResultImg.src = restoredResult.previewDataUrl;
        liveOverviewResultImg.alt = `${restoredResult.sourceName || '来源影像'} 的 ${restoredResult.indexName} 结果总览`;
      }
    }
    if (restoredResult.sourceLayerId) {
      viewingRaster = {
        sourcePath: restoredResult.sourceLayerId,
        fileName: restoredResult.sourceName || baseName(restoredResult.sourceLayerId),
        previewDataUrl: restoredResult.sourcePreviewDataUrl || '',
        scene: planSceneFor(restoredResult.plan, restoredResult.sourceLayerId) || null,
      };
      body.classList.add('has-opened-raster');
      body.dataset.openState = 'opened';
      body.dataset.viewingSourcePath = restoredResult.sourceLayerId;
    }
    if (liveResultName) {
      liveResultName.textContent = baseName(restoredResult.outputPath) || `${restoredResult.indexName} 结果`;
    }
    if (liveResultDesc) {
      liveResultDesc.textContent = (
        restoredResult.previewMode === 'classification' || restoredResult.indexKey === 'hrcfr'
      )
        ? `${restoredResult.indexName}，UInt8 分类结果（0/1/2）`
        : `${restoredResult.indexName}，Float32，NoData = −9999`;
    }
    updateLiveResultChrome();
    applyStateVisibility();
    updateCanvasOverlays(canvasView.getState());
    return true;
  }

  /**
   * 对话流里是否还有活卡。
   *
   * 普通聊天只追加文本气泡，不能整段重绘；失败重载也要先看这里，
   * 有卡时跳过 renderConversation，保住 pendingPlans 与确认按钮绑定。
   */
  function liveConversationHasCards() {
    return Boolean(liveTranscript?.querySelector(
      '[data-live-plan], [data-live-result], [data-live-needs]',
    ));
  }

  function lastAssistantMessageContent(conversation) {
    const messages = Array.isArray(conversation?.messages) ? conversation.messages : [];
    for (let index = messages.length - 1; index >= 0; index -= 1) {
      if (messages[index]?.role === 'assistant') {
        return String(messages[index].content || '');
      }
    }
    return '';
  }

  function makeNode(tag, className, text) {
    const node = document.createElement(tag);
    if (className) {
      node.className = className;
    }
    if (text !== undefined) {
      node.textContent = text;
    }
    return node;
  }

  /**
   * 助手回复按安全 Markdown 子集渲染。
   *
   * 只由 rich-text.js 生成文本节点、粗体、斜体和列表，不把模型输出交给
   * innerHTML；原始 HTML、链接和图片都保持纯文本显示。
   */
  function appendRichProse(turn, text) {
    const holder = makeNode('div', 'prose');
    const rich = window.rsAgentRichText;
    if (rich && typeof rich.appendTo === 'function') {
      rich.appendTo(holder, text);
    } else {
      holder.textContent = text;
    }
    turn.appendChild(holder);
    return holder;
  }

  function appendLiveTurn(className) {
    const turn = makeNode('article', className || 'turn');
    if (liveTranscript) {
      liveTranscript.appendChild(turn);
    }
    return turn;
  }

  function appendLiveProse(turn, text) {
    turn.appendChild(makeNode('p', 'who', '助手'));
    appendRichProse(turn, text);
  }

  /**
   * 对话流里的统一「工作中 · 阶段」节点。
   *
   * 只作为临时占位：准备方案结束换成方案卡，等待模型结束由历史重绘替换，
   * 计算结束换成结果卡或停问。data-live-working / data-stage 供隐藏窗测试观察。
   */
  function appendLiveWorking(stage) {
    const label = WORKING_LABELS[stage] || stage;
    const turn = appendLiveTurn('turn live-turn working-turn');
    turn.dataset.liveWorking = '';
    turn.dataset.stage = stage;
    const line = makeNode('p', 'prose live-working', `工作中 · ${label}`);
    line.dataset.liveWorkingText = '';
    line.dataset.stage = stage;
    turn.appendChild(line);
    turn.scrollIntoView?.({ block: 'nearest' });
    return turn;
  }

  function removeNode(node) {
    if (node?.isConnected) {
      node.remove();
    }
  }

  function formatCount(value) {
    if (value === null || value === undefined) {
      return '—';
    }
    return Number(value).toLocaleString('zh-CN');
  }

  function formatNumber(value, digits = 3) {
    if (value === null || value === undefined || !Number.isFinite(Number(value))) {
      return '—';
    }
    return Number(value).toFixed(digits);
  }

  function baseName(filePath) {
    const parts = String(filePath || '').split(/[\\/]/);
    return parts[parts.length - 1] || filePath || '';
  }

  function planBandText(plan) {
    return intentApi.describeBands(plan);
  }

  function appendDetailRows(table, rows) {
    const bodyEl = document.createElement('tbody');
    for (const [key, value] of rows) {
      const tr = document.createElement('tr');
      const th = document.createElement('th');
      th.textContent = key;
      const td = document.createElement('td');
      td.textContent = value;
      tr.append(th, td);
      bodyEl.appendChild(tr);
    }
    table.appendChild(bodyEl);
  }

  function planRolePath(plan, role) {
    // 路径只认角色自己的字段；多文件混用时不能再用全局 sourcePath 补齐。
    return plan?.bands?.[role]?.path || '';
  }

  /**
   * 本次开算实际使用的主来源。
   *
   * 方案卡声明的 sourcePath 仍是首选；但如果用户把每个角色都换成了别的影像，
   * 旧 sourcePath 已经不在本次计算里，这时必须退到第一个已绑定角色路径，
   * 否则来源快照会绑到一张本次根本没参与计算的影像上。
   */
  function planPrimarySource(plan) {
    const declaredPath = String(plan?.sourcePath || '');
    const rolePaths = [];
    for (const role of plan?.definition?.roles || []) {
      const rolePath = planRolePath(plan, role);
      if (rolePath) {
        rolePaths.push(rolePath);
      }
    }
    const declaredKey = mentionPathKey(declaredPath);
    const declaredUsed = Boolean(declaredKey)
      && rolePaths.some((rolePath) => mentionPathKey(rolePath) === declaredKey);
    const path = declaredPath && (!rolePaths.length || declaredUsed)
      ? declaredPath
      : (rolePaths[0] || declaredPath || '');
    const name = path && mentionPathKey(path) === declaredKey
      ? (plan?.sourceName || baseName(path))
      : baseName(path);
    return { path, name };
  }

  function planRoleBand(plan, role) {
    const band = Number(plan?.bands?.[role]?.band);
    return Number.isFinite(band) && band >= 1 ? band : 0;
  }

  function planFormulaText(plan) {
    if (!plan?.definition || (plan.ambiguous?.length && !plan.indexChosen)) {
      return '尚未选择指数';
    }
    if (plan.index === 'savi') {
      const soil = Number.isFinite(Number(plan.soilL)) ? Number(plan.soilL) : 0.5;
      return `SAVI = ((NIR − Red) / (NIR + Red + L)) × (1 + L)，L = ${soil}`;
    }
    return plan.definition.formula;
  }

  /** 角色级派生状态：缺路径、缺波段或机器猜测都算未就绪。 */
  function updatePlanDerived(plan) {
    if (!plan?.definition) {
      return;
    }
    const missing = [];
    for (const role of plan.definition.roles) {
      const item = plan.bands?.[role];
      if (!item || !item.path || !planRoleBand(plan, role)) {
        missing.push(role);
      }
    }
    plan.missing = missing;
    plan.rolesInferred = plan.definition.roles.some(
      (role) => plan.bands?.[role]?.inferred === true,
    );
  }

  /**
   * 每个角色都必须有影像路径、从 1 算起的波段号，且没有「待确认」的猜测。
   * 歧义意图还没有选定指数时也不能开算；不再要求全局 plan.sourcePath。
   */
  function planIsReady(plan) {
    if (!plan?.definition) {
      return false;
    }
    if (plan.ambiguous?.length && !plan.indexChosen) {
      return false;
    }
    const rolesReady = plan.definition.roles.every((role) => {
      const item = plan.bands?.[role];
      return Boolean(item?.path) && planRoleBand(plan, role) > 0 && item.inferred !== true;
    });
    if (!rolesReady) {
      return false;
    }
    // 网格门禁：元数据没到齐、CRS 不同或同 CRS 但网格不同且未勾选确认时都不能开算。
    const grid = evaluatePlanGrid(plan);
    const gridReady = grid.state === 'consistent'
      || (grid.state === 'needs_confirm' && plan.gridResampleConfirmed === true);
    if (!gridReady) {
      return false;
    }
    // 系数门禁：整数且元数据没有可靠 scale/offset 时，卡上的两个输入框
    // 必须给出有限数字；默认为 0.0001 / 0，用户可改。
    const calibration = evaluatePlanCalibration(plan);
    return calibration.state === 'consistent'
      || (calibration.state === 'needs_confirm' && calibration.confirmed === true);
  }

  /** 方案一旦确认并开算，按钮、指数与角色下拉都锁住，只读回看。 */
  function planIsLocked(plan) {
    return Boolean(plan && (plan.confirmed === true || plan.resultWritten === true));
  }

  /** 高分耕地提取只需要一幅输入影像，不检查指数、网格或 scale/offset。 */
  function hrcfrPlanIsReady(plan) {
    return Boolean(plan && plan.kind === 'hrcfr' && plan.sourcePath);
  }

  /**
   * 高分耕地提取方案卡的状态同步。
   *
   * 与指数卡共用 data-live-confirm / data-live-ask，但只锁一幅影像选择和
   * 一个按钮；不创建指数下拉、角色行或系数输入。
   */
  function syncHrcfrPlan(plan) {
    const card = plan?.card;
    if (!card) {
      return;
    }
    const locked = planIsLocked(plan);
    const ready = hrcfrPlanIsReady(plan);
    const imageSelect = card.querySelector('[data-live-hrcfr-image]');
    if (imageSelect) {
      imageSelect.disabled = locked;
    }
    const button = card.querySelector('[data-live-confirm]');
    if (button) {
      button.disabled = locked || !ready;
      button.setAttribute('aria-disabled', locked || !ready ? 'true' : 'false');
      button.textContent = locked ? '已按高分耕地提取开算' : '按高分耕地提取开算';
      button.title = locked
        ? '这次方案已经点过按钮；方案卡保持只读，结果卡在下方'
        : (ready
          ? '由你点击后在本机 CPU 运行高分耕地提取，结果写入任务 results/'
          : '先选择一幅输入影像，才能按高分耕地提取开算');
      plan.confirmButton = button;
    }
    const ask = card.querySelector('[data-live-ask]');
    if (ask) {
      if (locked) {
        ask.textContent = '已按高分耕地提取开算；分类结果已写入任务 results/。';
      } else if (ready) {
        ask.textContent = '影像已选好。点「按高分耕地提取开算」后在本机运行算法，分类 GeoTIFF 与三色预览图写入任务 results/。';
      } else {
        ask.textContent = '先选择一幅输入影像，再由你点「按高分耕地提取开算」。';
      }
    }
  }

  /** 用户点按钮后的高分耕地提取：真正调用仓库内算法包并把结果写入任务。 */
  async function confirmHrcfrPlan(plan) {
    if (!plan || plan.confirmed === true || plan.computing === true) {
      return probeSnapshot();
    }
    if (!hrcfrPlanIsReady(plan)) {
      syncHrcfrPlan(plan);
      return probeSnapshot();
    }
    if (!bridge?.computeHrcfr) {
      appendNeedsCard({
        reason: 'bridge_unavailable',
        message: '当前窗口没有提供高分耕地提取接口，无法调用本地算法。',
      }, plan);
      return probeSnapshot();
    }
    const scope = taskScope();
    const conversationId = currentConversation?.conversation_id || '';
    const button = plan.confirmButton || plan.card?.querySelector('[data-live-confirm]');
    const working = appendLiveWorking('compute');
    plan.computing = true;
    if (button) {
      button.disabled = true;
      button.textContent = '正在计算 高分耕地提取…';
    }
    try {
      const response = await bridge.computeHrcfr({
        sourcePath: plan.sourcePath,
        confirmed: true,
        // 必须按发起任务落盘，不能在延迟期间改用 currentTask。
        taskRoot: scope.taskRoot,
        taskId: scope.taskId,
      });
      removeNode(working);
      if (!scopeIsCurrent(scope)) {
        if (response?.ok) {
          plan.confirmed = true;
        }
        if (button) {
          button.textContent = response?.ok
            ? '已按高分耕地提取开算'
            : '按高分耕地提取开算';
        }
        notifyScopeStale('高分耕地提取结果', scope);
        return probeSnapshot();
      }
      if (response?.ok) {
        plan.confirmed = true;
        plan.resultWritten = true;
        syncHrcfrPlan(plan);
        const data = {
          type: 'hrcfr-result',
          version: 1,
          kind: 'hrcfr',
          planId: plan.id || '',
          title: '高分耕地提取',
          sourcePath: plan.sourcePath || '',
          sourceName: plan.sourceName || baseName(plan.sourcePath),
          state: 'complete',
          outputPath: response.outputPath || '',
          resultsDir: response.results_dir || '',
          previewPath: response.preview?.previewPath || response.previewPath || '',
          previewPngPath: response.preview?.previewPngPath || response.previewPath || '',
          previewMode: 'classification',
          width: response.result?.width ?? null,
          height: response.result?.height ?? null,
          uniqueClasses: Array.isArray(response.uniqueClasses) ? response.uniqueClasses.slice() : [],
          classCounts: Array.isArray(response.classCounts) ? response.classCounts.slice() : [],
          totalPixels: response.totalPixels || 0,
          completedAt: response.completedAt || '',
        };
        const resultTurn = renderHrcfrResultCardFromData(data, plan);
        await applyLiveResult(response, plan);
        // 来源快照在 applyLiveResult 里才冻结；补进结果卡后立刻落盘。
        updateResultCardSnapshotData(resultTurn, liveResult);
        const outputName = baseName(response.outputPath) || '分类结果';
        await appendMessageToConversation(
          scope,
          conversationId,
          'assistant',
          `已完成本地高分耕地提取：${outputName}`,
        );
        await refreshFolderListing();
        await persistConversationCards({ scope });
      } else {
        appendNeedsCard(response || {}, plan);
        if (response?.outputPath || response?.output_path) {
          plan.resultWritten = true;
        }
        if (response?.reason === 'preview_failed'
          && (response.outputPath || response.output_path)) {
          await refreshFolderListing();
        }
        if (button) {
          button.textContent = '按高分耕地提取开算';
        }
        syncHrcfrPlan(plan);
      }
    } catch (error) {
      removeNode(working);
      if (!scopeIsCurrent(scope)) {
        notifyScopeStale('高分耕地提取结果', scope);
        return probeSnapshot();
      }
      appendNeedsCard({
        reason: 'compute_failed',
        message: error?.message || '本地高分耕地提取请求失败。',
      }, plan);
      if (button) {
        button.textContent = '按高分耕地提取开算';
      }
      syncHrcfrPlan(plan);
    } finally {
      removeNode(working);
      plan.computing = false;
    }
    return probeSnapshot();
  }

  function planRoleFileLabel(plan, role) {
    const filePath = planRolePath(plan, role);
    return filePath ? baseName(filePath) : '未选择文件';
  }

  function planRoleBandLabel(plan, role) {
    const band = planRoleBand(plan, role);
    return band > 0 ? `第 ${band} 波段（B${band}）` : '波段待定';
  }

  function planSceneFor(plan, filePath) {
    if (!plan || !filePath) {
      return null;
    }
    if ((plan.sourcePath && filePath === plan.sourcePath) && plan.scene) {
      return plan.scene;
    }
    return plan.sceneByPath?.[filePath] || null;
  }

  /** 从 /scene/open 缓存里取出该文件的文件头元数据；不读取像元。 */
  function planFileMetadata(plan, filePath) {
    const scene = planSceneFor(plan, filePath);
    if (!scene) {
      return null;
    }
    const key = mentionPathKey(filePath);
    const files = Array.isArray(scene.files) ? scene.files : [];
    const file = files.find((item) => mentionPathKey(item?.path) === key);
    if (file?.metadata) {
      return file.metadata;
    }
    if (scene.metadata) {
      return scene.metadata;
    }
    // 兼容把单文件元数据直接挂在 scene 上的旧缓存。
    if (Number.isFinite(Number(scene.width)) && Array.isArray(scene.transform)) {
      return scene;
    }
    return null;
  }

  function planCrsKey(metadata) {
    if (!metadata) {
      return '';
    }
    if (metadata.crs_epsg !== null && metadata.crs_epsg !== undefined) {
      return `EPSG:${metadata.crs_epsg}`;
    }
    if (metadata.crs_wkt) {
      return String(metadata.crs_wkt).trim();
    }
    return metadata.crs ? String(metadata.crs).trim() : '';
  }

  function planCrsLabel(metadata) {
    if (metadata?.crs_epsg !== null && metadata?.crs_epsg !== undefined) {
      return `EPSG:${metadata.crs_epsg}`;
    }
    if (metadata?.crs) {
      return String(metadata.crs);
    }
    return '未定义 CRS';
  }

  function planGridResolution(metadata) {
    const resolution = Array.isArray(metadata?.resolution) ? metadata.resolution : [];
    const transform = Array.isArray(metadata?.transform) ? metadata.transform : [];
    const x = Math.abs(Number(resolution[0] ?? transform[0]));
    const y = Math.abs(Number(resolution[1] ?? transform[4]));
    // 与 IndexService._pixel_area 一样用仿射行列式，兼容带旋转的 transform。
    const determinant = transform.length >= 5
      ? Math.abs(Number(transform[0]) * Number(transform[4]) - Number(transform[1]) * Number(transform[3]))
      : NaN;
    const area = Number.isFinite(determinant) && determinant > 0
      ? determinant
      : (Number.isFinite(x) && Number.isFinite(y) ? Math.abs(x * y) : Infinity);
    return { x, y, area };
  }

  function planGridResolutionText(metadata) {
    const { x, y } = planGridResolution(metadata);
    if (!Number.isFinite(x) || !Number.isFinite(y)) {
      return '分辨率未知';
    }
    const epsg = Number(metadata?.crs_epsg);
    const projected = Number.isFinite(epsg)
      && ((epsg >= 32601 && epsg <= 32660) || (epsg >= 32701 && epsg <= 32760));
    const unit = projected ? ' m' : '';
    const format = (value) => String(Number(value.toFixed(6)));
    return `${format(x)} × ${format(y)}${unit}`;
  }

  /** 与 IndexService._same_grid 对齐：行列数和仿射变换全等。 */
  function planSameGrid(left, right) {
    if (!left || !right) {
      return false;
    }
    if (Number(left.width) !== Number(right.width)
      || Number(left.height) !== Number(right.height)) {
      return false;
    }
    const a = Array.isArray(left.transform) ? left.transform : [];
    const b = Array.isArray(right.transform) ? right.transform : [];
    if (a.length < 6 || b.length < 6) {
      return false;
    }
    // 与 IndexService._same_grid 一致：仿射变换按数值全等比较。
    return a.slice(0, 6).every((value, index) => Number(value) === Number(b[index]));
  }

  function planGridSignature(plan) {
    return (plan?.definition?.roles || [])
      .map((role) => `${role}:${mentionPathKey(planRolePath(plan, role))}:${planRoleBand(plan, role)}`)
      .join('|');
  }

  /** 与 IndexService 一致：1.0 / 0.0 视为文件没有写可靠的 scale/offset。 */
  function planIdentityScaleOffset(scale, offset) {
    const s = Number(scale);
    const o = Number(offset);
    return Number.isFinite(s) && Number.isFinite(o)
      && Math.abs(s - 1) <= 1e-12
      && Math.abs(o) <= 1e-12;
  }

  /** dtype 只看 kind：uint8/uint16/int16/... 都算整数 DN。 */
  function planDtypeIsInteger(dtype) {
    const value = String(dtype || '').trim().toLowerCase();
    return /^(?:u?int\d*|bool)$/.test(value);
  }

  /**
   * 读取角色波段的 dtype 与 scale/offset。
   *
   * 只看已缓存的文件头/产品元数据，不读取像元，也不根据数值是否落在 0–1
   * 猜测。文件头写成 1/0 的按现有约定视为没有写；产品元数据若已经由
   * /scene/open 解析成逐波段系数，也按同样规则采用。
   */
  function planBandCalibrationMeta(plan, role) {
    const pathValue = planRolePath(plan, role);
    const bandValue = planRoleBand(plan, role);
    if (!pathValue || !bandValue) {
      return null;
    }
    const scene = planSceneFor(plan, pathValue);
    const metadata = planFileMetadata(plan, pathValue);
    const index = bandValue - 1;
    const sceneBand = Array.isArray(scene?.bands)
      ? scene.bands.find((item) => Number(item?.band) === bandValue)
      : null;
    const dtypes = Array.isArray(metadata?.band_dtypes) ? metadata.band_dtypes : [];
    let dtype = sceneBand?.dtype || dtypes[index] || '';
    if (!dtype && metadata?.dtype && metadata.dtype !== 'mixed') {
      dtype = metadata.dtype;
    }
    if (!dtype) {
      return null;
    }
    const presentFlags = Array.isArray(metadata?.band_scale_offset_present)
      ? metadata.band_scale_offset_present
      : [];
    const scaleValues = Array.isArray(metadata?.band_scales) ? metadata.band_scales : [];
    const offsetValues = Array.isArray(metadata?.band_offsets) ? metadata.band_offsets : [];
    const productScales = Array.isArray(metadata?.product_band_scales)
      ? metadata.product_band_scales
      : [];
    const productOffsets = Array.isArray(metadata?.product_band_offsets)
      ? metadata.product_band_offsets
      : [];
    const productScale = Number(productScales[index]);
    const productOffset = Number(productOffsets[index]);
    const productReliable = Number.isFinite(productScale)
      && Number.isFinite(productOffset)
      && !planIdentityScaleOffset(productScale, productOffset);
    let scale = sceneBand?.scale;
    let offset = sceneBand?.offset;
    let present = sceneBand?.scale_offset_present;
    if (scale === undefined || scale === null) {
      scale = scaleValues[index];
    }
    if (offset === undefined || offset === null) {
      offset = offsetValues[index];
    }
    if (present === undefined || present === null) {
      present = presentFlags[index];
    }
    if (present !== true && productReliable) {
      // 产品元数据有可靠系数时优先用它，文件头 1/0 仍按未写处理。
      scale = productScale;
      offset = productOffset;
      present = true;
    } else if (!Number.isFinite(Number(scale)) && productReliable) {
      scale = productScale;
      offset = productOffset;
      present = true;
    }
    if (present === undefined || present === null) {
      // 没有显式标记时按非 identity 数值推断；identity 仍视为缺失。
      present = Number.isFinite(Number(scale)) && Number.isFinite(Number(offset))
        && !planIdentityScaleOffset(scale, offset);
    }
    const hasScale = Number.isFinite(Number(scale));
    const hasOffset = Number.isFinite(Number(offset));
    const reliable = present === true && hasScale && hasOffset
      && !planIdentityScaleOffset(scale, offset);
    return {
      path: pathValue,
      band: bandValue,
      dtype: String(dtype),
      integer: planDtypeIsInteger(dtype),
      hasScale,
      hasOffset,
      scale: hasScale ? Number(scale) : null,
      offset: hasOffset ? Number(offset) : null,
      present: reliable,
    };
  }

  function planCalibrationSignature(plan) {
    return (plan?.definition?.roles || [])
      .map((role) => `${role}:${mentionPathKey(planRolePath(plan, role))}:${planRoleBand(plan, role)}`)
      .join('|');
  }

  function planCalibrationEntry(plan, role) {
    const entry = plan.calibrationEntries?.find((item) => item.role === role);
    return entry || null;
  }

  /**
   * 取整数角色要透传给 IndexService 的 scale/offset。
   * 元数据可靠时用元数据系数；缺少可靠系数时用方案卡上的输入，
   * 初始提示值为 0.0001 / 0，用户可改。
   */
  function planCalibrationCoefficients(plan, role) {
    const entry = planCalibrationEntry(plan, role);
    const input = plan.calibrationInputs?.[role] || {};
    const hasInputScale = input.scale !== undefined && input.scale !== '';
    const hasInputOffset = input.offset !== undefined && input.offset !== '';
    const scale = hasInputScale
      ? Number(input.scale)
      : (entry?.present ? Number(entry.scale) : 0.0001);
    const offset = hasInputOffset
      ? Number(input.offset)
      : (entry?.present ? Number(entry.offset) : 0);
    const valid = Number.isFinite(scale) && Number.isFinite(offset);
    return { scale, offset, valid };
  }

  /**
   * 开算前的系数门禁：逐角色检查 dtype 与文件头/产品元数据。
   *
   * 浮点不显示系数输入框，按 scale=1、offset=0 交给服务层；整数有可靠
   * 元数据时直接用元数据，只有整数缺可靠系数时才在卡上显示两个输入框。
   * 这里仍沿用 needs_confirm 状态表示「需要卡上系数」，但不再有勾选框。
   */
  function evaluatePlanCalibration(plan) {
    const signature = planCalibrationSignature(plan);
    if (plan.calibrationSignature !== signature) {
      // 换影像/换波段后旧输入不再代表当前组合。
      plan.calibrationSignature = signature;
      plan.calibrationInputs = {};
    }
    plan.calibrationInputs = plan.calibrationInputs || {};

    const roles = plan?.definition?.roles || [];
    const result = {
      state: 'incomplete',
      notice: '',
      entries: [],
      neededRoles: [],
      integerRoles: [],
      floatMissingRoles: [],
      confirmed: false,
    };
    const apply = () => {
      plan.calibrationState = result.state;
      plan.calibrationNotice = result.notice;
      plan.calibrationNeededRoles = result.neededRoles.slice();
      plan.calibrationEntries = result.entries.slice();
      plan.calibrationConfirmed = result.confirmed;
      return result;
    };

    if (!roles.length) {
      return apply();
    }
    let missingPath = false;
    let missingBand = false;
    let missingMetadata = false;
    for (const role of roles) {
      const pathValue = planRolePath(plan, role);
      const bandValue = planRoleBand(plan, role);
      if (!pathValue) {
        missingPath = true;
        continue;
      }
      if (!bandValue) {
        missingBand = true;
        continue;
      }
      const meta = planBandCalibrationMeta(plan, role);
      if (!meta) {
        missingMetadata = true;
        continue;
      }
      result.entries.push({ role, ...meta });
    }

    if (missingPath || missingBand) {
      return apply();
    }
    if (missingMetadata || result.entries.length !== roles.length) {
      result.state = 'loading';
      result.notice = '正在读取所选波段的系数信息…';
      return apply();
    }

    for (const entry of result.entries) {
      if (entry.integer) {
        result.integerRoles.push(entry.role);
        if (!entry.present) {
          result.neededRoles.push(entry.role);
        }
      }
    }
    if (!result.neededRoles.length) {
      result.state = 'consistent';
      result.confirmed = true;
      return apply();
    }

    result.state = 'needs_confirm';
    // 先写入本轮条目，供 planCalibrationCoefficients 校验当前角色的输入。
    plan.calibrationEntries = result.entries.slice();
    result.confirmed = result.neededRoles.every(
      (role) => planCalibrationCoefficients(plan, role).valid,
    );
    const roleLabel = (role) => intentApi.ROLE_INFO[role]?.label || role;
    const details = result.entries
      .filter((entry) => result.neededRoles.includes(entry.role))
      .map((entry) => `${roleLabel(entry.role)}为整数 ${entry.dtype}，文件头/产品元数据没有可靠 scale/offset`)
      .join('；');
    result.notice = `${details}。请在方案卡上填写本次计算使用的系数（默认 0.0001 / 0，可按产品调整）；点「按 … 开算」即按此系数计算，不会写回源文件。`;
    return apply();
  }

  function planCalibrationInputValue(plan, entry, key) {
    const input = plan.calibrationInputs?.[entry.role] || {};
    if (input[key] !== undefined && input[key] !== '') {
      return String(input[key]);
    }
    if (entry.present && Number.isFinite(Number(entry[key]))) {
      return String(entry[key]);
    }
    return key === 'scale' ? '0.0001' : '0';
  }

  /**
   * 系数提示放在角色行与网格提示下方。只有整数且缺可靠元数据的角色
   * 才显示 scale/offset 输入框；不放回定标勾选。
   */
  function renderPlanCalibrationNotice(plan) {
    const holder = plan?.calibrationHolder;
    if (!holder) {
      return;
    }
    const calibration = evaluatePlanCalibration(plan);
    holder.textContent = '';
    if (calibration.state === 'consistent' || calibration.state === 'incomplete') {
      return;
    }
    const well = makeNode('div', 'warn-well plan-calibration');
    well.dataset.livePlanCalibration = calibration.state;
    const text = makeNode('p', 'plan-calibration-notice', calibration.notice);
    text.dataset.liveCalibrationNotice = '';
    well.appendChild(text);
    if (calibration.state !== 'needs_confirm') {
      holder.appendChild(well);
      return;
    }

    const locked = planIsLocked(plan);
    for (const entry of calibration.entries) {
      if (!calibration.neededRoles.includes(entry.role)) {
        continue;
      }
      const roleLabel = intentApi.ROLE_INFO[entry.role]?.label || entry.role;
      const row = makeNode('div', 'plan-calibration-role');
      row.dataset.liveCalibrationRole = entry.role;
      row.dataset.dtype = entry.dtype;
      row.dataset.integer = entry.integer ? 'true' : 'false';
      row.dataset.scaleOffsetPresent = entry.present ? 'true' : 'false';
      row.appendChild(makeNode(
        'span',
        'plan-calibration-detail',
        `${roleLabel}（${entry.dtype}）缺少可靠 scale/offset，请填写本次计算使用的系数`,
      ));

      const fields = makeNode('div', 'plan-calibration-fields');
      for (const key of ['scale', 'offset']) {
        const field = makeNode('label', 'plan-calibration-field');
        field.appendChild(makeNode('span', '', key === 'scale' ? 'scale' : 'offset'));
        const input = document.createElement('input');
        input.type = 'number';
        input.step = 'any';
        input.value = planCalibrationInputValue(plan, entry, key);
        input.dataset.liveCalibrationInput = key;
        input.dataset.role = entry.role;
        input.disabled = locked;
        input.setAttribute('aria-label', `${roleLabel} ${key}`);
        const applyValue = () => {
          const scaleInput = row.querySelector('[data-live-calibration-input="scale"]');
          const offsetInput = row.querySelector('[data-live-calibration-input="offset"]');
          plan.calibrationInputs[entry.role] = {
            scale: scaleInput ? scaleInput.value : '',
            offset: offsetInput ? offsetInput.value : '',
          };
          syncPlanConfirm(plan);
          syncPlanAsk(plan);
          schedulePersistConversationCards();
        };
        input.addEventListener('input', applyValue);
        input.addEventListener('change', applyValue);
        field.appendChild(input);
        fields.appendChild(field);
      }
      row.appendChild(fields);
      well.appendChild(row);
    }
    holder.appendChild(well);
  }

  /**
   * 逐角色比较已缓存的文件头网格，不读像元，也不改服务层的重采样策略。
   *
   * 状态：
   * - incomplete：角色路径还没选全；
   * - loading：已选路径但元数据未返回，不能假装网格一致；
   * - consistent：CRS、行列与仿射变换都一致；
   * - needs_confirm：CRS 相同但网格不同，需要人确认 bilinear 重采样；
   * - crs_mismatch：CRS 不同，本工具不偷偷重投影。
   */
  function evaluatePlanGrid(plan) {
    const signature = planGridSignature(plan);
    if (plan.gridSignature !== signature) {
      // 角色换影像或换波段后，旧的「已确认重采样」不再代表当前组合。
      plan.gridSignature = signature;
      plan.gridResampleConfirmed = false;
    }

    const roles = plan?.definition?.roles || [];
    const entries = [];
    let missingPath = false;
    let missingMetadata = false;
    for (const role of roles) {
      const path = planRolePath(plan, role);
      if (!path) {
        missingPath = true;
        continue;
      }
      const metadata = planFileMetadata(plan, path);
      if (!metadata) {
        missingMetadata = true;
        continue;
      }
      entries.push({ role, path, metadata });
    }

    const result = {
      state: 'incomplete',
      notice: '',
      referenceRole: '',
      mismatchRoles: [],
      crsMismatch: false,
    };
    const apply = () => {
      plan.gridState = result.state;
      plan.gridNotice = result.notice;
      plan.gridReferenceRole = result.referenceRole;
      plan.gridMismatchRoles = result.mismatchRoles.slice();
      return result;
    };

    if (missingPath || !roles.length) {
      return apply();
    }
    if (missingMetadata || entries.length !== roles.length) {
      result.state = 'loading';
      result.notice = '正在读取所选影像的网格元数据…';
      return apply();
    }

    const crsKeys = entries.map((entry) => planCrsKey(entry.metadata));
    if (new Set(crsKeys).size > 1) {
      result.state = 'crs_mismatch';
      result.crsMismatch = true;
      const detail = entries
        .map((entry) => {
          const label = intentApi.ROLE_INFO[entry.role]?.label || entry.role;
          return `${label}（${planCrsLabel(entry.metadata)}）`;
        })
        .join('、');
      result.notice = `所选影像 CRS 不一致：${detail}。本工具不会偷偷重投影，请先把各角色换成同一 CRS 的影像。`;
      return apply();
    }

    // 与 IndexService 一致：参考波段选像素面积最小（分辨率最高）者，平局按角色顺序。
    let reference = entries[0];
    for (const entry of entries.slice(1)) {
      if (planGridResolution(entry.metadata).area
        < planGridResolution(reference.metadata).area) {
        reference = entry;
      }
    }
    const differing = entries.filter(
      (entry) => !planSameGrid(entry.metadata, reference.metadata),
    );
    if (!differing.length) {
      result.state = 'consistent';
      result.referenceRole = reference.role;
      return apply();
    }

    result.state = 'needs_confirm';
    result.referenceRole = reference.role;
    result.mismatchRoles = differing.map((entry) => entry.role);
    const refLabel = intentApi.ROLE_INFO[reference.role]?.label || reference.role;
    const refResolution = planGridResolutionText(reference.metadata);
    const refSize = `${reference.metadata.width} × ${reference.metadata.height} 像元`;
    const differingText = differing
      .map((entry) => {
        const label = intentApi.ROLE_INFO[entry.role]?.label || entry.role;
        return `${label}（${planGridResolutionText(entry.metadata)}）`;
      })
      .join('、');
    result.notice = `${differingText}与更高分辨率参考（${refLabel}，${refResolution}，${refSize}）网格不同；将按 bilinear 重采样到参考网格。请勾选下方确认后再开算。`;
    return apply();
  }

  /**
   * 网格提示放在角色行下方；元数据懒加载完成后由 renderPlanRoles 再次调用，
   * 使「正在读取网格…」能及时变成提示或消失。
   */
  function renderPlanGridNotice(plan) {
    const holder = plan?.gridHolder;
    if (!holder) {
      return;
    }
    const grid = evaluatePlanGrid(plan);
    holder.textContent = '';
    if (grid.state === 'consistent' || grid.state === 'incomplete') {
      return;
    }
    const well = makeNode('div', 'warn-well plan-grid');
    well.dataset.livePlanGrid = grid.state;
    const text = makeNode('p', 'plan-grid-notice', grid.notice);
    text.dataset.liveGridNotice = '';
    well.appendChild(text);
    if (grid.state === 'needs_confirm') {
      const label = makeNode('label', 'plan-grid-confirm');
      const checkbox = document.createElement('input');
      checkbox.type = 'checkbox';
      checkbox.checked = plan.gridResampleConfirmed === true;
      checkbox.dataset.liveGridConfirm = '';
      checkbox.setAttribute('aria-label', '确认按 bilinear 重采样到参考网格');
      checkbox.addEventListener('change', () => {
        plan.gridResampleConfirmed = checkbox.checked;
        syncPlanConfirm(plan);
        syncPlanAsk(plan);
        schedulePersistConversationCards();
        showToast(checkbox.checked
          ? '已确认按 bilinear 重采样，可以开算'
          : '已取消重采样确认');
      });
      label.append(
        checkbox,
        document.createTextNode('我确认按 bilinear 重采样到上述参考网格后再开算'),
      );
      well.appendChild(label);
    }
    holder.appendChild(well);
  }

  function planRoleStatusText(plan, role) {
    const item = plan.bands?.[role];
    if (!item?.path) {
      return '未选择影像';
    }
    if (item.inferred === true) {
      return '待确认';
    }
    if (!planRoleBand(plan, role)) {
      return '未选择波段';
    }
    return '';
  }

  /** 已开算的方案卡只读：计算按钮、指数和每个角色的影像/波段下拉全部锁住。 */
  function lockPlanControls(plan) {
    const card = plan?.card;
    if (!card) {
      return;
    }
    const locked = planIsLocked(plan);
    const indexSelect = card.querySelector('[data-live-index]');
    if (indexSelect) {
      indexSelect.disabled = locked;
    }
    for (const select of card.querySelectorAll('[data-plan-role-image]')) {
      select.disabled = locked;
    }
    for (const select of card.querySelectorAll('[data-plan-role-band]')) {
      const role = select.dataset.planRoleBand;
      select.disabled = locked || !plan?.bands?.[role]?.path;
    }
    for (const input of card.querySelectorAll('[data-live-calibration-input]')) {
      input.disabled = locked;
    }
  }

  function syncPlanConfirm(plan) {
    const button = plan?.card?.querySelector('[data-live-confirm]');
    if (!button) {
      return;
    }
    const locked = planIsLocked(plan);
    const ready = planIsReady(plan);
    const grid = evaluatePlanGrid(plan);
    const calibration = evaluatePlanCalibration(plan);
    button.disabled = locked || !ready;
    button.setAttribute('aria-disabled', locked || !ready ? 'true' : 'false');
    const name = plan?.definition?.name || '指数';
    if (locked) {
      button.textContent = `已按 ${name} 开算`;
      button.title = '这次方案已经确认并开算过；结果卡在下方，方案卡保持只读';
    } else if (plan?.ambiguous?.length && !plan.indexChosen) {
      button.textContent = '请先选择指数';
      button.title = '先在卡上选定要计算的指数，再补齐每个角色的影像和波段';
    } else {
      button.textContent = `按 ${name} 开算`;
      if (grid.state === 'loading') {
        button.title = '正在读取所选影像的网格元数据，读取完成前不能开算';
      } else if (grid.state === 'crs_mismatch') {
        button.title = '所选影像 CRS 不一致；本工具不会偷偷重投影，请先换成同一 CRS 的影像';
      } else if (grid.state === 'needs_confirm' && plan.gridResampleConfirmed !== true) {
        button.title = '所选影像网格不一致；请先勾选确认按 bilinear 重采样到参考网格';
      } else if (calibration.state === 'loading') {
        button.title = '正在读取所选波段的系数信息，读取完成前不能开算';
      } else if (calibration.state === 'needs_confirm' && calibration.confirmed !== true) {
        button.title = '整数 DN 缺少可靠 scale/offset；请先在方案卡上填写有限数字';
      } else {
        button.title = ready ? '由你点击后才开始计算，不会自动开算' : '每个角色都要选择影像和波段，并确认机器猜测的波段后才能开算';
      }
    }
    plan.confirmButton = button;
    lockPlanControls(plan);
  }

  function syncPlanAsk(plan) {
    const ask = plan?.card?.querySelector('[data-live-ask]');
    if (!ask) {
      return;
    }
    const name = plan?.definition?.name || '指数';
    const grid = evaluatePlanGrid(plan);
    const calibration = evaluatePlanCalibration(plan);
    if (planIsLocked(plan)) {
      ask.textContent = `已按 ${name} 开算，方案卡保持只读，结果卡在下方。`;
    } else if (plan?.ambiguous?.length && !plan.indexChosen) {
      ask.textContent = '先选择要计算的指数，再为每个角色指定影像和波段。';
    } else if (grid.state === 'loading') {
      ask.textContent = '正在读取所选影像的网格元数据…';
    } else if (grid.state === 'crs_mismatch') {
      ask.textContent = '所选影像 CRS 不一致；本工具不会偷偷重投影，请先换成同一 CRS 的影像。';
    } else if (grid.state === 'needs_confirm' && plan.gridResampleConfirmed !== true) {
      ask.textContent = `所选影像网格不一致；勾选确认重采样后才能按 ${name} 开算。`;
    } else if (calibration.state === 'loading') {
      ask.textContent = '正在读取所选波段的系数信息…';
    } else if (calibration.state === 'needs_confirm' && calibration.confirmed !== true) {
      ask.textContent = '整数 DN 缺少可靠的 scale/offset；请在卡上填写有限数字后再开算。';
    } else if (planIsReady(plan)) {
      ask.textContent = `角色和来源已确定，点「按 ${name} 开算」才会开始计算。`;
    } else if (plan.rolesInferred) {
      const uncertain = plan.definition.roles
        .filter((role) => plan.bands?.[role]?.inferred === true)
        .map((role) => intentApi.ROLE_INFO[role]?.label || role)
        .join('、');
      ask.textContent = `无法确认${uncertain || '波段'}对应哪一条波段，请在角色行补选后再开算。`;
    } else {
      const missing = (plan.missing || [])
        .map((role) => intentApi.ROLE_INFO[role]?.label || role)
        .join('、');
      ask.textContent = missing
        ? `缺少${missing}，请在角色行补选影像和波段后再开算。`
        : '补齐每个角色的影像和波段后才能开算。';
    }
  }

  /**
   * 为每个角色重建「影像」+「波段」两个选择器。
   *
   * 影像候选在 plan.imageCandidates 里（已打开影像、任务已登记图层、本轮 @ 与
   * 任务内 tif 的去重合并）；波段随所选影像的 scene.bands 重建。旧波段号越界
   * 时回到待选，机器猜出的波段保留 inferred 并标「待确认」。
   */
  function renderPlanRoles(plan, holder) {
    if (!holder) {
      return;
    }
    holder.textContent = '';
    plan.bands = plan.bands || {};
    plan.missing = [];
    for (const role of plan.definition.roles) {
      const info = intentApi.ROLE_INFO[role] || { label: role };
      if (!plan.bands[role]) {
        plan.bands[role] = { path: '', band: '', inferred: false };
      }
      const item = plan.bands[role];
      const scene = planSceneFor(plan, item.path);
      const sceneBands = Array.isArray(scene?.bands) ? scene.bands : [];
      if (item.band && sceneBands.length && Number(item.band) > sceneBands.length) {
        item.band = '';
        item.inferred = false;
      }

      const row = makeNode('div', 'plan-role');
      row.dataset.liveRole = '';
      row.dataset.role = role;
      row.dataset.path = item.path || '';
      row.dataset.band = planRoleBand(plan, role) ? String(item.band) : '';
      row.dataset.inferred = item.inferred === true ? 'true' : 'false';

      row.appendChild(makeNode('span', 'plan-role-label', info.label || role));

      const imageField = makeNode('label', 'plan-role-field');
      imageField.appendChild(makeNode('span', '', '影像'));
      const imageSelect = document.createElement('select');
      imageSelect.dataset.planRoleImage = role;
      imageSelect.setAttribute('aria-label', `${info.label || role}影像`);
      const emptyImage = document.createElement('option');
      emptyImage.value = '';
      emptyImage.textContent = '选择影像';
      imageSelect.appendChild(emptyImage);
      const candidates = Array.isArray(plan.imageCandidates) ? plan.imageCandidates.slice() : [];
      if (item.path && !candidates.some((file) => file.path === item.path)) {
        candidates.push({ path: item.path, name: baseName(item.path) });
      }
      for (const file of candidates) {
        const option = document.createElement('option');
        option.value = file.path;
        option.textContent = file.name || baseName(file.path);
        imageSelect.appendChild(option);
      }
      imageSelect.value = item.path || '';
      imageSelect.disabled = planIsLocked(plan);
      imageSelect.addEventListener('change', () => {
        const nextPath = imageSelect.value;
        item.path = nextPath;
        // 用户亲手换影像，角色不再算机器猜测。
        item.inferred = false;
        if (!nextPath) {
          item.band = '';
        } else {
          if (!plan.sourcePath) {
            plan.sourcePath = nextPath;
            plan.sourceName = baseName(nextPath);
          }
          const known = planSceneFor(plan, nextPath);
          const bands = Array.isArray(known?.bands) ? known.bands : [];
          if (item.band && bands.length && Number(item.band) > bands.length) {
            item.band = '';
          }
        }
        updatePlanDerived(plan);
        renderPlanRoles(plan, holder);
        syncPlanAsk(plan);
        schedulePersistConversationCards();
        if (nextPath) {
          ensurePlanScene(plan, nextPath);
        }
      });
      imageField.appendChild(imageSelect);
      row.appendChild(imageField);

      const bandField = makeNode('label', 'plan-role-field');
      bandField.appendChild(makeNode('span', '', '波段'));
      const bandSelect = document.createElement('select');
      bandSelect.dataset.planRoleBand = role;
      bandSelect.setAttribute('aria-label', `${info.label || role}波段`);
      bandSelect.disabled = planIsLocked(plan) || !item.path;
      const emptyBand = document.createElement('option');
      emptyBand.value = '';
      emptyBand.textContent = !item.path
        ? '先选择影像'
        : (sceneBands.length ? '选择波段' : '读取波段中…');
      bandSelect.appendChild(emptyBand);
      for (const entry of sceneBands) {
        const option = document.createElement('option');
        option.value = String(entry.band);
        option.textContent = `B${entry.band}（第 ${entry.band} 波段）`;
        bandSelect.appendChild(option);
      }
      bandSelect.value = planRoleBand(plan, role) ? String(item.band) : '';
      bandSelect.addEventListener('change', () => {
        const nextBand = Number(bandSelect.value);
        item.band = Number.isFinite(nextBand) && nextBand >= 1 ? nextBand : '';
        // 人亲手选波段后，该角色不再标「待确认」。
        item.inferred = false;
        updatePlanDerived(plan);
        renderPlanRoles(plan, holder);
        syncPlanAsk(plan);
        schedulePersistConversationCards();
        showToast(`${info.label || role}：${item.band ? `已选第 ${item.band} 波段` : '波段已清空'}`);
      });
      bandField.appendChild(bandSelect);
      row.appendChild(bandField);

      const statusText = planRoleStatusText(plan, role);
      row.appendChild(makeNode(
        'span',
        `plan-role-status${item.inferred === true ? ' is-pending' : ''}`,
        statusText,
      ));
      holder.appendChild(row);

      if (item.path && !scene) {
        // 缺元数据时懒加载；inspect 返回后如果已切任务，ensurePlanScene 不会写回。
        Promise.resolve().then(() => ensurePlanScene(plan, item.path));
      }
      if (!item.path || !planRoleBand(plan, role)) {
        plan.missing.push(role);
      }
    }
    if (plan.missing.length) {
      const roleText = plan.missing
        .map((role) => intentApi.ROLE_INFO[role]?.label || role)
        .join('、');
      holder.appendChild(makeNode('p', 'plan-missing', `缺少角色：${roleText}`));
    }
    renderPlanGridNotice(plan);
    renderPlanCalibrationNotice(plan);
    syncPlanConfirm(plan);
    syncPlanAsk(plan);
  }

  function planAmbiguousPrompt(plan) {
    const choices = (plan?.ambiguous || [])
      .map((key) => intentApi.INDEXES[key]?.name || key.toUpperCase())
      .filter(Boolean);
    return choices.length ? `请选择指数（${choices.join('、')}）` : '请选择指数';
  }

  function planLeadText(plan) {
    const name = plan.definition.name;
    const sourceName = plan.sourceName || openedRaster?.fileName || baseName(plan.sourcePath);
    const hasSource = Boolean(plan.sourcePath);
    if (plan.ambiguous?.length && !plan.indexChosen) {
      return '已识别计算指数的意图，但还没有替你选定指数。先在卡上选择 NDVI、NDWI、EVI 或 SAVI，再为每个角色指定影像和波段；最后由你点「按 … 开算」。';
    }
    if (hasSource) {
      return `将按当前对话里指定的 ${sourceName} 处理。${plan.definition.summary} 已按 ${name} 给出方案；检查角色和波段后，由你点「按 ${name} 开算」。`;
    }
    return `已识别 ${name} 意图。${plan.definition.summary} 已按 ${name} 给出方案；选好来源与波段后，由你点「按 ${name} 开算」。`;
  }

  function addPlanImageCandidate(plan, filePath, name) {
    const key = mentionPathKey(filePath);
    if (!key) {
      return;
    }
    plan.imageCandidates = Array.isArray(plan.imageCandidates) ? plan.imageCandidates : [];
    if (plan.imageCandidates.some((file) => mentionPathKey(file.path) === key)) {
      return;
    }
    plan.imageCandidates.push({ path: filePath, name: name || baseName(filePath) });
  }

  async function loadPlanImageCandidates(plan) {
    const scope = taskScope();
    const map = new Map();
    const add = (filePath, name) => {
      const key = mentionPathKey(filePath);
      if (!key || !/\.tiff?$/i.test(String(filePath || ''))) {
        return;
      }
      if (!map.has(key)) {
        map.set(key, { path: filePath, name: name || baseName(filePath) });
      }
    };
    add(openedRaster?.sourcePath, openedRaster?.fileName);
    add(plan?.sourcePath, plan?.sourceName);
    for (const filePath of mentionPaths) {
      add(filePath);
    }
    for (const role of plan?.definition?.roles || []) {
      add(plan?.bands?.[role]?.path);
    }
    if (bridge && currentTask?.root) {
      const candidates = await loadMentionCandidates();
      if (scopeIsStale(scope)) {
        return plan?.imageCandidates || [];
      }
      for (const file of candidates) {
        if (file.isRaster || /\.tiff?$/i.test(String(file.path || ''))) {
          add(file.path, file.name);
        }
      }
    }
    if (scopeIsStale(scope)) {
      return plan?.imageCandidates || [];
    }
    plan.imageCandidates = [...map.values()];
    return plan.imageCandidates;
  }

  /**
   * 懒读取所选影像的 scene.bands 并写进本方案卡缓存。
   *
   * P0-4：inspect 返回时若已切任务或这张卡已不在原任务，只能丢弃结果，
   * 不能把波段元数据写到新任务卡上。
   */
  async function ensurePlanScene(plan, filePath) {
    if (!plan || !filePath) {
      return null;
    }
    const known = planSceneFor(plan, filePath);
    if (known) {
      return known;
    }
    if (!bridge) {
      return null;
    }
    plan.sceneByPath = plan.sceneByPath || {};
    plan.sceneLoading = plan.sceneLoading || {};
    if (plan.sceneLoading[filePath]) {
      return plan.sceneLoading[filePath];
    }
    const scope = taskScope();
    const promise = (async () => {
      const inspected = await bridge.inspectRaster(filePath);
      if (scopeIsStale(scope) || pendingPlans.get(plan.id) !== plan) {
        return null;
      }
      if (!inspected?.ok) {
        showToast(inspected?.message || `读取影像元数据失败：${baseName(filePath)}`);
        return null;
      }
      plan.sceneByPath[filePath] = inspected.scene;
      plan.sceneNames = plan.sceneNames || {};
      plan.sceneNames[filePath] = inspected.fileName || baseName(filePath);
      const bandCount = Array.isArray(inspected.scene?.bands) ? inspected.scene.bands.length : 0;
      for (const role of plan.definition.roles) {
        const item = plan.bands?.[role];
        if (item?.path === filePath && item.band && bandCount && Number(item.band) > bandCount) {
          item.band = '';
          item.inferred = false;
        }
      }
      updatePlanDerived(plan);
      if (plan.card?.isConnected) {
        renderPlanRoles(plan, plan.bandsHolder);
      }
      return inspected.scene;
    })();
    plan.sceneLoading[filePath] = promise;
    try {
      return await promise;
    } finally {
      delete plan.sceneLoading[filePath];
    }
  }

  function planSourcePaths(plan) {
    const paths = [];
    const add = (filePath) => {
      const key = mentionPathKey(filePath);
      if (key && !paths.some((item) => mentionPathKey(item) === key)) {
        paths.push(filePath);
      }
    };
    add(plan.sourcePath);
    for (const file of plan.imageCandidates || []) {
      add(file.path);
    }
    for (const role of plan.definition.roles) {
      add(plan.bands?.[role]?.path);
    }
    return paths;
  }

  /** 换指数：保留同角色已有选择，新角色从已缓存 scene 重新推导。 */
  function switchPlanIndex(plan, indexKey) {
    const definition = intentApi.INDEXES[indexKey];
    if (!plan || !definition) {
      return;
    }
    const previous = plan.bands || {};
    const bands = {};
    for (const role of definition.roles) {
      let item = previous[role] ? { ...previous[role] } : null;
      if (!item || !item.path || !(Number(item.band) >= 1)) {
        let derivedItem = null;
        for (const filePath of planSourcePaths(plan)) {
          const scene = planSceneFor(plan, filePath);
          if (!scene) {
            continue;
          }
          const derived = intentApi.deriveBandRoles(scene)[role];
          if (derived) {
            derivedItem = {
              path: filePath,
              band: derived.band,
              inferred: Boolean(derived.inferred),
            };
            break;
          }
        }
        item = derivedItem || item || { path: '', band: '', inferred: false };
      }
      bands[role] = item;
    }
    plan.index = indexKey;
    plan.definition = definition;
    plan.bands = bands;
    plan.indexChosen = true;
    plan.ambiguous = [];
    updatePlanDerived(plan);
    if (!plan.sourcePath) {
      const first = definition.roles.map((role) => plan.bands[role]?.path).find(Boolean);
      if (first) {
        plan.sourcePath = first;
        plan.sourceName = baseName(first);
      }
    }
    if (plan.turn) {
      renderPlanCardInto(plan, plan.turn);
    }
  }

  function reservePlanId(planId) {
    const match = /^live-plan-(\d+)$/.exec(String(planId || ''));
    if (match) {
      planCounter = Math.max(planCounter, Number(match[1]));
    }
  }

  function appendPlanCard(plan) {
    const turn = appendLiveTurn('turn live-turn');
    turn.dataset.livePlan = '';
    turn.dataset.index = plan.indexChosen === false ? '' : (plan.index || '');
    turn.dataset.sourcePath = plan.sourcePath || '';
    if (plan.id) {
      // hydrate 时沿用落盘 id，结果卡里的 planId 才能重新绑定同一份 plan。
      reservePlanId(plan.id);
    } else {
      plan.id = `live-plan-${++planCounter}`;
    }
    turn.dataset.planId = plan.id;
    plan.turn = turn;
    pendingPlans.set(plan.id, plan);
    renderPlanCardInto(plan, turn);
    turn.scrollIntoView?.({ block: 'nearest' });
    return plan;
  }

  /**
   * 高分耕地提取方案卡：只有一幅输入影像、算法说明和一个开算按钮。
   *
   * 刻意不生成指数下拉、波段角色行和 scale/offset 输入；这些属于指数方案卡，
   * 混进来会让用户误以为 HRCFR 是另一种指数。
   */
  function renderHrcfrPlanCardInto(plan, turn) {
    const sourcePath = plan.sourcePath || '';
    const sourceName = plan.sourceName || baseName(sourcePath);
    turn.textContent = '';
    turn.dataset.index = '';
    turn.dataset.sourcePath = sourcePath;

    turn.appendChild(makeNode('p', 'who', '助手'));
    turn.appendChild(makeNode('p', 'prose', sourcePath
      ? `高分耕地提取：将使用 ${sourceName} 的前 4 个波段做深度学习分割。检查影像后，由你点「按高分耕地提取开算」。`
      : '高分耕地提取：深度学习分割，使用该影像的前 4 个波段。先选择一幅输入影像，再由你点「按高分耕地提取开算」。'));

    const card = makeNode('div', 'plan hrcfr-plan');
    const list = makeNode('dl', 'plan-lead');
    const addRow = (label) => {
      const dt = makeNode('dt', '', label);
      const dd = makeNode('dd', '');
      list.append(dt, dd);
      return dd;
    };
    addRow('算法').textContent = '深度学习分割（HRCFR）';
    addRow('波段').textContent = '使用该影像的前 4 个波段。';

    const sourceDd = addRow('数据');
    sourceDd.classList.add('plan-hrcfr-image-field');
    const imageSelect = document.createElement('select');
    imageSelect.dataset.liveHrcfrImage = '';
    imageSelect.setAttribute('aria-label', '选择高分耕地提取影像');
    const emptyImage = document.createElement('option');
    emptyImage.value = '';
    emptyImage.textContent = '选择影像';
    imageSelect.appendChild(emptyImage);
    const candidates = Array.isArray(plan.imageCandidates) ? plan.imageCandidates.slice() : [];
    if (sourcePath && !candidates.some((file) => file.path === sourcePath)) {
      candidates.unshift({ path: sourcePath, name: sourceName || baseName(sourcePath) });
    }
    for (const file of candidates) {
      const option = document.createElement('option');
      option.value = file.path;
      option.textContent = file.name || baseName(file.path);
      imageSelect.appendChild(option);
    }
    imageSelect.value = sourcePath;
    imageSelect.disabled = planIsLocked(plan);
    imageSelect.addEventListener('change', () => {
      if (planIsLocked(plan)) {
        return;
      }
      const nextPath = imageSelect.value;
      plan.sourcePath = nextPath;
      plan.sourceName = nextPath ? baseName(nextPath) : '';
      syncHrcfrPlan(plan);
      schedulePersistConversationCards();
      if (nextPath) {
        ensurePlanScene(plan, nextPath);
      }
    });
    sourceDd.appendChild(imageSelect);
    card.appendChild(list);
    card.appendChild(makeNode(
      'p',
      'plan-hrcfr-note',
      '本方案只选择一幅输入影像；不设指数、波段角色和 scale/offset。',
    ));

    const ask = makeNode('p', 'plan-ask', '');
    ask.dataset.liveAsk = '';
    plan.ask = ask;
    card.appendChild(ask);

    const actions = makeNode('div', 'actions');
    const confirm = makeNode('button', 'btn-primary', '按高分耕地提取开算');
    confirm.type = 'button';
    confirm.dataset.liveConfirm = '';
    actions.append(confirm);
    card.appendChild(actions);
    card.appendChild(makeNode('p', 'hint', '点按钮后在本机 CPU 运行高分耕地提取，分类 GeoTIFF 与三色预览图写入任务 results/。'));
    turn.appendChild(card);

    plan.card = card;
    plan.bandsHolder = null;
    plan.gridHolder = null;
    plan.calibrationHolder = null;
    syncHrcfrPlan(plan);
    return plan;
  }

  /**
   * 把方案卡画进 turn。换指数 / 歧义选定后也走这里整卡重绘，
   * 使公式、角色行、按钮文案和 SAVI 的 L 同步更新。
   */
  function renderPlanCardInto(plan, turn) {
    if (plan?.kind === 'hrcfr') {
      renderHrcfrPlanCardInto(plan, turn);
      return;
    }
    const name = plan.definition?.name || '指数';
    const hasSource = Boolean(plan.sourcePath);
    const sourceName = plan.sourceName || openedRaster?.fileName || baseName(plan.sourcePath);
    turn.textContent = '';
    turn.dataset.index = plan.indexChosen === false ? '' : (plan.index || '');
    turn.dataset.sourcePath = plan.sourcePath || '';

    turn.appendChild(makeNode('p', 'who', '助手'));
    turn.appendChild(makeNode('p', 'prose', planLeadText(plan)));

    const card = makeNode('div', 'plan');
    const list = makeNode('dl', 'plan-lead');
    const addRow = (label, value, dataName) => {
      const dt = makeNode('dt', '', label);
      const dd = makeNode('dd', '', value);
      if (dataName) {
        dd.dataset[dataName] = '';
      }
      list.append(dt, dd);
      return dd;
    };
    addRow(
      '数据',
      hasSource ? `${sourceName}，当前对话指定的来源` : '尚未选择影像；下面每个角色先留空。',
      'liveData',
    );

    const indexDd = makeNode('dd', 'plan-index-field');
    const indexSelect = document.createElement('select');
    indexSelect.dataset.liveIndex = '';
    indexSelect.setAttribute('aria-label', '选择指数');
    if (plan.ambiguous?.length && !plan.indexChosen) {
      const prompt = document.createElement('option');
      prompt.value = '';
      prompt.textContent = planAmbiguousPrompt(plan);
      indexSelect.appendChild(prompt);
    }
    for (const key of intentApi.INDEX_ORDER || ['ndvi', 'ndwi', 'evi', 'savi']) {
      const definition = intentApi.INDEXES[key];
      const option = document.createElement('option');
      option.value = key;
      option.textContent = definition.name;
      indexSelect.appendChild(option);
    }
    indexSelect.value = plan.indexChosen === false ? '' : (plan.index || 'ndvi');
    indexSelect.disabled = planIsLocked(plan);
    indexSelect.addEventListener('change', () => {
      if (indexSelect.value) {
        switchPlanIndex(plan, indexSelect.value);
        schedulePersistConversationCards();
      }
    });
    indexDd.appendChild(indexSelect);
    if (plan.ambiguous?.length && !plan.indexChosen) {
      indexDd.appendChild(makeNode('span', 'plan-index-hint', '不替你预选，请自己选一种指数'));
    }
    list.append(makeNode('dt', '', '指数'), indexDd);

    const formulaDd = addRow('公式', planFormulaText(plan), 'liveFormula');
    addRow('云掩膜', '本次不做云掩膜');
    if (plan.index === 'savi') {
      const soilDd = makeNode('dd', 'plan-soil-field');
      const soilInput = document.createElement('input');
      soilInput.type = 'number';
      soilInput.min = '0';
      soilInput.step = '0.05';
      soilInput.value = String(Number.isFinite(Number(plan.soilL)) ? Number(plan.soilL) : 0.5);
      soilInput.dataset.liveSoilL = '';
      soilInput.setAttribute('aria-label', 'SAVI 土壤调节系数 L');
      const applySoil = () => {
        const value = Number(soilInput.value);
        if (Number.isFinite(value) && value >= 0) {
          plan.soilL = value;
          formulaDd.textContent = planFormulaText(plan);
          schedulePersistConversationCards();
        }
      };
      soilInput.addEventListener('input', applySoil);
      soilInput.addEventListener('change', applySoil);
      soilDd.appendChild(soilInput);
      soilDd.appendChild(makeNode('span', 'plan-index-hint', '默认 0.5，可按影像调整'));
      list.append(makeNode('dt', '', '土壤调节 L'), soilDd);
    }
    card.appendChild(list);

    // 每个角色自带「影像 + 波段」选择器；data-live-bands 保留给既有探针。
    // 角色区必须独立成块，不能复用方案摘要的 dl.plan-lead（两列会把角色行挤成并排）。
    const roles = makeNode('div', 'plan-roles');
    roles.dataset.liveBands = '';
    const gridHolder = makeNode('div', 'plan-grid-holder');
    const calibrationHolder = makeNode('div', 'plan-calibration-holder');
    plan.card = card;
    plan.bandsHolder = roles;
    plan.gridHolder = gridHolder;
    plan.calibrationHolder = calibrationHolder;
    plan.formulaDd = formulaDd;
    renderPlanRoles(plan, roles);
    card.appendChild(roles);
    card.appendChild(gridHolder);
    card.appendChild(calibrationHolder);

    const details = makeNode('details', 'folds');
    details.appendChild(makeNode('summary', '', '计算细节'));
    const table = makeNode('table', 'detail-table');
    const inferredText = plan.rolesInferred
      ? '机器按波段顺序猜出的角色仍标「待确认」，需要人工改选后才能开算。'
      : '每个角色都按你选择的影像和波段计算。';
    appendDetailRows(table, [
      ['公式', planFormulaText(plan)],
      ['反射率', '浮点按文件当前数值计算；整数优先用文件头/产品元数据里的可靠系数，缺少时用卡上的 scale/offset，绝不写回源文件。'],
      ['波段来源', !hasSource && !plan.rolesInferred
        ? '尚未选择影像；角色行先留空，补齐文件和波段后才可开算。'
        : inferredText],
      ['NoData', 'Float32 GeoTIFF，NoData = −9999'],
      ['输出', '写入本次会话的新 results_dir，不覆盖源影像。'],
    ]);
    details.appendChild(table);
    card.appendChild(details);

    const ask = makeNode('p', 'plan-ask', '');
    ask.dataset.liveAsk = '';
    plan.ask = ask;
    card.appendChild(ask);

    const actions = makeNode('div', 'actions');
    const confirm = makeNode('button', 'btn-primary', '');
    confirm.type = 'button';
    confirm.dataset.liveConfirm = '';
    actions.append(confirm);
    card.appendChild(actions);
    card.appendChild(makeNode('p', 'hint', '若要换一种算法，直接在下面说即可。'));
    turn.appendChild(card);

    syncPlanConfirm(plan);
    syncPlanAsk(plan);
    return plan;
  }

  function appendNeedsCard(response, plan) {
    const turn = appendLiveTurn('turn live-turn');
    turn.dataset.liveNeeds = '';
    turn.dataset.reason = response.reason || 'needs_input';
    turn.appendChild(makeNode('p', 'who', '助手'));
    const name = plan?.definition?.name || response.index || '指数';
    // 主进程在 /index/compute 已写出结果后才可能停问快视图；此时绝不能否认落盘。
    const outputPath = response.outputPath || response.output_path || '';
    const outputDisplay = response.outputDisplayPath || outputPath;
    const wroteResult = Boolean(outputPath);
    const defaultMessage = wroteResult
      ? `本次计算已写出结果（${outputDisplay}），但后续快视图/预览失败。`
      : '这次计算需要先补充确认，已停止，没有写出结果。';
    const message = response.message || defaultMessage;
    turn.appendChild(makeNode(
      'p',
      'prose',
      `按 ${name} 计算时停问：${message}`,
    ));
    const missing = Array.isArray(response.missing) ? response.missing : [];
    if (missing.length) {
      const roleText = missing
        .map((role) => intentApi.ROLE_INFO[role]?.label || role)
        .join('、');
      turn.appendChild(makeNode('p', 'warn-well', `需要补充：${roleText}。本次没有暗降为其他指数，也没有写出假结果。`));
    } else if (wroteResult) {
      turn.appendChild(makeNode(
        'p',
        'warn-well',
        `结果文件已保留：${outputDisplay}。快视图/预览失败不影响已写出的计算结果，可稍后重试预览。`,
      ));
    } else {
      turn.appendChild(makeNode('p', 'warn-well', '本次没有写出结果；请补充确认后再开算。'));
    }
    turn.scrollIntoView?.({ block: 'nearest' });
    return turn;
  }

  function appendLiveGuidance(text, userText) {
    if (userText) {
      const userTurn = appendLiveTurn('turn live-turn');
      userTurn.appendChild(makeNode('p', 'who', '你'));
      const bubble = makeNode('div', 'bubble', userText);
      userTurn.appendChild(bubble);
    }
    const turn = appendLiveTurn('turn live-turn');
    appendLiveProse(turn, text);
    turn.scrollIntoView?.({ block: 'nearest' });
    return turn;
  }

  /**
   * 把一次真实计算结果压成可落盘 / 可恢复的结果卡描述。
   *
   * 只保存结果 GeoTIFF、预览 PNG 等路径与统计摘要，不保存 dataURL；
   * 来源快照字段由 applyLiveResult 生成后再补进来。
   */
  function resultCardDataFromResponse(response, plan) {
    const reflectance = response.result?.reflectance || {};
    const reflectanceText = Object.entries(reflectance)
      .map(([role, item]) => `${role}: ${item.source}（scale=${item.scale}, offset=${item.offset}）`)
      .join('；') || '见本次计算记录';
    const sceneMeta = plan?.scene?.files?.[0]?.metadata
      || plan?.scene?.metadata
      || {};
    const crsText = sceneMeta.crs_epsg
      ? `EPSG:${sceneMeta.crs_epsg}`
      : (sceneMeta.crs || '坐标系见计算记录');
    const primarySource = plan ? planPrimarySource(plan) : { name: '' };
    return {
      type: 'result',
      version: 1,
      planId: plan?.id || '',
      indexKey: response.indexKey || plan?.index || '',
      indexName: response.index || plan?.definition?.name || '指数',
      outputPath: response.outputPath || '',
      resultsDir: response.results_dir || '',
      previewPath: response.preview?.previewPath || '',
      previewPngPath: response.preview?.previewPngPath || '',
      previewMode: response.preview?.mode || '',
      previewRamp: response.preview?.ramp || '',
      previewVmin: response.preview?.vmin ?? null,
      previewVmax: response.preview?.vmax ?? null,
      previewStretchLimits: response.preview?.stretchLimits || null,
      previewWidth: response.preview?.width ?? null,
      previewHeight: response.preview?.height ?? null,
      previewSourceWidth: response.preview?.sourceWidth ?? null,
      previewSourceHeight: response.preview?.sourceHeight ?? null,
      statistics: response.statistics || null,
      // 结果文件标签里已经有 CLOUD_MASK；落进结果卡，切换/重启后结果说明仍能读到。
      cloudMask: response.result?.cloud_mask || '',
      completedAt: response.completedAt || '',
      reflectanceText,
      crsText,
      width: response.result?.width ?? null,
      height: response.result?.height ?? null,
      bandText: plan ? planBandText(plan) : '',
      inputName: primarySource.name || openedRaster?.fileName || '',
      disclaimer: plan?.definition?.disclaimer || '',
      sourceLayerId: '',
      sourceName: '',
      sourcePreviewPath: '',
    };
  }

  /**
   * 高分耕地提取结果卡。
   *
   * 展示标题、分类结果路径和固定三类图例；没有统计假数据，也不改类别颜色。
   * 真实计算和整窗重启后的 hydrate 共用这一入口，卡片描述随对话落盘。
   */
  function renderHrcfrResultCardFromData(data, plan) {
    const turn = appendLiveTurn('turn live-turn');
    turn.dataset.liveResult = '';
    turn.dataset.index = 'hrcfr';
    turn.dataset.outputPath = data?.outputPath || '';
    turn.dataset.card = JSON.stringify(data);
    if (plan?.id || data?.planId) {
      turn.dataset.planId = plan?.id || data.planId;
    }

    const panel = makeNode('div', 'result-panel hrcfr-result-panel');
    const head = makeNode('div', 'result-head');
    head.appendChild(makeNode('h2', '', data.title || '高分耕地提取'));
    const completedAt = data?.completedAt ? new Date(data.completedAt) : new Date();
    head.appendChild(makeNode('p', 'result-when', `${completedAt.toLocaleString('zh-CN')}，本地`));
    panel.appendChild(head);
    panel.appendChild(makeNode(
      'p',
      'prose result-lead',
      data?.outputPath
        ? '已按高分耕地提取算完，分类结果已写入当前任务的 results/。'
        : '高分耕地提取结果。',
    ));

    // 图例固定三行色块，名称固定对应：0 背景色、1 水稻、2 玉米。
    const classNames = { 0: '背景色', 1: '水稻', 2: '玉米' };
    const className = (value) => classNames[value] ?? `类别 ${value}`;
    const legend = makeNode('ul', 'hrcfr-legend');
    legend.dataset.hrcfrLegend = '';
    const rows = [
      { id: '0', color: '#000000' },
      { id: '1', color: 'rgb(143, 209, 50)' },
      { id: '2', color: 'rgb(182, 140, 16)' },
    ];
    for (const row of rows) {
      const item = makeNode('li', 'hrcfr-legend-item');
      item.dataset.hrcfrClass = row.id;
      const swatch = makeNode('span', 'hrcfr-swatch');
      swatch.style.background = row.color;
      swatch.dataset.hrcfrColor = row.color;
      swatch.setAttribute('aria-hidden', 'true');
      item.append(swatch, makeNode('span', 'hrcfr-legend-label', className(row.id)));
      legend.appendChild(item);
    }
    panel.appendChild(legend);

    if (data?.outputPath) {
      const statBlock = makeNode('dl', 'stat-block');
      statBlock.dataset.liveStats = '';
      const sizeText = Number.isFinite(Number(data.width)) && Number.isFinite(Number(data.height))
        ? `${data.width} × ${data.height}`
        : '—';
      // sidecar 的 class_counts 来自 np.unique，缺类时没有对应项；这里固定按
      // 0/1/2 补齐，并统一换算成占总像元的百分比。
      const countsByClass = new Map();
      if (Array.isArray(data.classCounts)) {
        for (const item of data.classCounts) {
          const value = Number(item?.value);
          if (Number.isInteger(value) && value >= 0 && value <= 2) {
            countsByClass.set(value, Math.max(0, Number(item?.count) || 0));
          }
        }
      }
      let totalPixels = Number(data.totalPixels);
      if (!Number.isFinite(totalPixels) || totalPixels <= 0) {
        const width = Number(data.width);
        const height = Number(data.height);
        totalPixels = width > 0 && height > 0 ? width * height : 0;
      }
      if (!Number.isFinite(totalPixels) || totalPixels <= 0) {
        totalPixels = [0, 1, 2]
          .reduce((sum, value) => sum + (countsByClass.get(value) || 0), 0);
      }
      const percentText = (value) => {
        if (totalPixels <= 0) {
          return '0.0%';
        }
        const count = countsByClass.get(value) || 0;
        return `${formatNumber((count / totalPixels) * 100, 1)}%`;
      };
      const counts = [0, 1, 2]
        .map((value) => `${className(value)} ${percentText(value)}`)
        .join('；');
      const statRows = [
        ['分类 GeoTIFF', baseName(data.outputPath) || data.outputPath],
        ['尺寸', sizeText],
        ['像元统计', counts],
      ];
      for (const [label, value] of statRows) {
        const item = makeNode('div');
        if (label === '像元统计') {
          item.classList.add('stat-span');
        }
        item.appendChild(makeNode('dt', '', label));
        item.appendChild(makeNode('dd', '', value));
        statBlock.appendChild(item);
      }
      panel.appendChild(statBlock);
      panel.appendChild(makeNode(
        'p',
        'prose result-file-note',
        `分类结果：${data.outputPath}`,
      ));
    }
    panel.appendChild(makeNode(
      'p',
      'warn-well',
      '分类 GeoTIFF 为单波段，像元值 0、1、2，分别对应背景色、水稻、玉米。',
    ));

    const actions = makeNode('div', 'actions');
    const compare = makeNode('button', 'btn-primary', '与来源对比');
    compare.type = 'button';
    compare.dataset.liveCompare = '';
    actions.append(compare);
    panel.appendChild(actions);
    turn.appendChild(panel);
    turn.scrollIntoView?.({ block: 'nearest' });
    return turn;
  }

  /**
   * 按结果卡描述重画一张卡。真实计算和整窗重启后的 hydrate 共用同一入口，
   * 保证统计、公式、来源说明与「与来源对比」按钮不会两套。
   */
  function renderResultCardFromData(data, plan) {
    const name = data.indexName || plan?.definition?.name || '指数';
    const stats = data.statistics || {};
    const turn = appendLiveTurn('turn live-turn');
    turn.dataset.liveResult = '';
    turn.dataset.index = data.indexKey || plan?.index || '';
    turn.dataset.outputPath = data.outputPath || '';
    // 卡片自带的恢复描述；persist 时直接读它，避免再从 DOM 文本反推。
    turn.dataset.card = JSON.stringify(data);

    const panel = makeNode('div', 'result-panel');
    const head = makeNode('div', 'result-head');
    head.appendChild(makeNode('h2', '', name));
    const when = data.completedAt ? new Date(data.completedAt) : new Date();
    head.appendChild(makeNode('p', 'result-when', `${when.toLocaleString('zh-CN')}，本地`));
    panel.appendChild(head);
    panel.appendChild(makeNode(
      'p',
      'prose result-lead',
      `已按确认的方案算完 ${name}，结果已写入右侧核对画布。`,
    ));

    const statBlock = makeNode('dl', 'stat-block');
    statBlock.dataset.liveStats = '';
    const validText = stats.valid_pixels === undefined
      ? '—'
      : `${formatCount(stats.valid_pixels)}（${formatNumber((stats.valid_ratio || 0) * 100, 1)}%）`;
    const sizeText = Number.isFinite(Number(data.width)) && Number.isFinite(Number(data.height))
      ? `${formatCount(data.width)} × ${formatCount(data.height)}`
      : '—';
    const statRows = [
      ['尺寸', sizeText],
      ['有效像元', validText],
      ['最小 / 最大', `${formatNumber(stats.min)} / ${formatNumber(stats.max)}`],
      ['均值', formatNumber(stats.mean)],
      ['标准差', formatNumber(stats.std)],
    ];
    for (const [label, value] of statRows) {
      const item = makeNode('div');
      item.appendChild(makeNode('dt', '', label));
      item.appendChild(makeNode('dd', '', value));
      statBlock.appendChild(item);
    }
    panel.appendChild(statBlock);

    panel.appendChild(makeNode(
      'p',
      'warn-well',
      '未做云掩膜。云、阴影和填充值没有单独剔除，解读时请结合真彩核对。',
    ));
    panel.appendChild(makeNode('p', 'disclaimer', data.disclaimer || '结果仅用于辅助判读。'));

    const actions = makeNode('div', 'actions');
    const compare = makeNode('button', 'btn-primary', '与来源对比');
    compare.type = 'button';
    compare.dataset.liveCompare = '';
    actions.append(compare);
    panel.appendChild(actions);

    const details = makeNode('details', 'folds');
    details.appendChild(makeNode('summary', '', '这次用了什么'));
    const table = makeNode('table', 'detail-table');
    appendDetailRows(table, [
      ['输入', data.inputName || '—'],
      ['波段', data.bandText || '—'],
      ['还原', data.reflectanceText || '见本次计算记录'],
      ['网格', `${data.crsText || '坐标系见计算记录'}，${data.width || '?'} × ${data.height || '?'}`],
      ['输出', data.outputPath || '—'],
    ]);
    details.appendChild(table);
    panel.appendChild(details);
    turn.appendChild(panel);
    turn.scrollIntoView?.({ block: 'nearest' });
    return turn;
  }

  function appendResultCard(response, plan) {
    return renderResultCardFromData(resultCardDataFromResponse(response, plan), plan);
  }

  /** 结果真正写入后，把只在内存里的来源快照路径补进对应结果卡的恢复描述。 */
  function updateResultCardSnapshotData(turn, live) {
    if (!turn?.dataset || !live) {
      return;
    }
    let data;
    try {
      data = JSON.parse(turn.dataset.card || '{}');
    } catch {
      data = {};
    }
    data.sourceLayerId = live.sourceLayerId || '';
    data.sourceName = live.sourceName || '';
    data.sourcePreviewPath = live.sourcePreviewPath || '';
    turn.dataset.card = JSON.stringify(data);
  }

  /**
   * 在结果写入这一刻冻结本次主来源的身份与快视图。
   *
   * 只接受路径等于主来源的预览；内存里没有该路径的预览时，用已有
   * previewRaster 桥为该来源生成一次。取不到就留空，绝不拿本次结果
   * 的预览顶替来源，后续打开别的图层也不能改写这份快照。
   */
  async function sourceSnapshotAtResult(plan) {
    const primary = planPrimarySource(plan);
    const sourcePath = primary.path || openedRaster?.sourcePath || '';
    const sourceKey = mentionPathKey(sourcePath);
    const candidates = [openedRaster, viewingRaster].filter(Boolean);
    let matched = candidates.find((item) => {
      const itemKey = mentionPathKey(item.sourcePath);
      return Boolean(itemKey) && itemKey === sourceKey && item.previewDataUrl;
    });
    if (!matched && sourcePath && bridge) {
      try {
        const response = await bridge.previewRaster(sourcePath);
        if (response?.ok
          && response.previewDataUrl
          && mentionPathKey(response.sourcePath) === sourceKey) {
          matched = response;
        }
      } catch {
        // 来源预览取不到时按不可对比处理，不能让结果预览冒充来源侧。
      }
    }
    return {
      sourceLayerId: sourcePath || '',
      sourceName: primary.name || baseName(sourcePath),
      sourcePreviewDataUrl: matched?.previewDataUrl || '',
      sourcePreviewPath: matched?.preview?.previewPngPath
        || matched?.preview?.previewPath
        || matched?.previewPngPath
        || '',
    };
  }

  async function applyLiveResult(response, plan) {
    clearPreviewResultInfo();
    const name = response.index || plan.definition.name;
    const classification = response.preview?.mode === 'classification'
      || response.indexKey === 'hrcfr';
    const primary = planPrimarySource(plan);
    const sourceName = primary.name || openedRaster?.fileName || baseName(primary.path);
    const sourceSnapshot = await sourceSnapshotAtResult(plan);
    liveResult = {
      indexKey: response.indexKey || plan.index,
      indexName: name,
      outputPath: response.outputPath || '',
      resultsDir: response.results_dir || '',
      previewPath: response.preview?.previewPath || '',
      previewPngPath: response.preview?.previewPngPath || '',
      previewMode: response.preview?.mode || '',
      previewRamp: response.preview?.ramp || '',
      previewVmin: response.preview?.vmin ?? null,
      previewVmax: response.preview?.vmax ?? null,
      previewStretchLimits: response.preview?.stretchLimits || null,
      previewWidth: response.preview?.width ?? null,
      previewHeight: response.preview?.height ?? null,
      previewSourceWidth: response.preview?.sourceWidth ?? null,
      previewSourceHeight: response.preview?.sourceHeight ?? null,
      previewDataUrl: response.previewDataUrl || '',
      // A+B 快照：对比来源只读这一份，不读当前 openedRaster / viewingRaster。
      sourceLayerId: sourceSnapshot.sourceLayerId,
      sourceName: sourceSnapshot.sourceName || sourceName,
      sourcePreviewDataUrl: sourceSnapshot.sourcePreviewDataUrl,
      sourcePreviewPath: sourceSnapshot.sourcePreviewPath,
      statistics: response.statistics || null,
      completedAt: response.completedAt || '',
      plan,
    };
    liveCompare = false;
    compareMode = 'split';
    previewOnly = false;
    body.dataset.previewOnly = '';
    body.dataset.liveResultRetained = 'true';
    if (openedRaster
      && mentionPathKey(openedRaster.sourcePath) === mentionPathKey(sourceSnapshot.sourceLayerId)) {
      viewingRaster = openedRaster;
      body.dataset.viewingSourcePath = openedRaster.sourcePath || '';
    } else if (sourceSnapshot.sourceLayerId) {
      viewingRaster = {
        sourcePath: sourceSnapshot.sourceLayerId,
        fileName: sourceSnapshot.sourceName || sourceName,
        // 只使用为本次来源路径冻结的快照；没有就留空，
        // 绝不能再把 response.previewDataUrl（结果图）写进来源侧。
        previewDataUrl: sourceSnapshot.sourcePreviewDataUrl || '',
        scene: planSceneFor(plan, sourceSnapshot.sourceLayerId) || plan.scene || null,
      };
      body.classList.add('has-opened-raster');
      body.dataset.openState = 'opened';
      body.dataset.viewingSourcePath = sourceSnapshot.sourceLayerId;
    }
    if (response.previewDataUrl) {
      sceneResult.src = response.previewDataUrl;
      sceneResult.alt = `${sourceName} 的 ${name} 计算结果`;
      if (liveResultThumb) {
        liveResultThumb.src = response.previewDataUrl;
      }
      if (liveOverviewResultImg) {
        liveOverviewResultImg.src = response.previewDataUrl;
        liveOverviewResultImg.alt = `${sourceName} 的 ${name} 结果总览`;
      }
    }
    if (liveResultName) {
      liveResultName.textContent = baseName(response.outputPath) || `${name} 结果`;
    }
    if (liveResultDesc) {
      liveResultDesc.textContent = classification
        ? `${name}，UInt8 分类结果（0/1/2）`
        : `${name}，Float32，NoData = −9999`;
    }
    if (classification) {
      // 分类图已经是固定三色像素，不能再套指数色带或 2%–98% 拉伸。
      if (liveRamp) {
        liveRamp.hidden = true;
      }
      if (liveRampTicks) {
        liveRampTicks.textContent = '';
      }
    } else {
      const stats = response.statistics || {};
      const tickValues = rampTickValues(
        stats,
        response.preview?.vmin,
        response.preview?.vmax,
        response.preview?.stretchLimits,
      );
      if (liveRampImg) {
        liveRampImg.src = rampColorbarSrc(response.preview?.ramp || '');
      }
      if (liveRampTicks && tickValues.length) {
        liveRampTicks.textContent = '';
        for (const value of tickValues) {
          liveRampTicks.appendChild(makeNode('span', '', formatNumber(value, 2)));
        }
      }
    }
    updateLiveResultChrome();
    updatePreviewNotice(response);
    fitCanvas();
    canvasView.refresh();
    updateStatusLine();
    // 写出真实结果后，右栏自动切到核对画布。
    setRightPaneMode('canvas', { refresh: false });
  }

  /**
   * 兼容旧的「调整波段」入口：现在角色行本身就是影像 + 波段双选择器，
   * 不再另开只改单图波段的面板。若还有旧按钮触发，只把焦点带回角色行。
   */
  function appendBandPanel(plan) {
    if (!plan?.card) {
      return;
    }
    const select = plan.card.querySelector('[data-live-role] [data-plan-role-image]');
    if (select) {
      select.focus();
    }
    showToast('每个角色的影像与波段选择器已在方案卡上');
  }

  function selectedRasterPath(selectedPaths) {
    return (selectedPaths || []).find((item) => /\.tiff?$/i.test(String(item || '')));
  }

  async function resolvePlanSource(selectedPaths) {
    const scope = taskScope();
    const chosen = selectedRasterPath(selectedPaths);
    if (!chosen) {
      return openedRaster
        ? {
          sourcePath: openedRaster.sourcePath,
          sourceName: openedRaster.fileName,
          scene: openedRaster.scene,
        }
        : null;
    }
    if (openedRaster && openedRaster.sourcePath === chosen) {
      return {
        sourcePath: openedRaster.sourcePath,
        sourceName: openedRaster.fileName,
        scene: openedRaster.scene,
      };
    }
    if (!bridge) {
      return null;
    }
    const inspected = await bridge.inspectRaster(chosen);
    if (scopeIsStale(scope)) {
      // inspect 返回时已切任务：不要用它的结果准备当前任务的方案卡。
      return { stale: true };
    }
    if (!inspected?.ok) {
      showToast(inspected?.message || '读取 @ 影像元数据失败');
      return null;
    }
    return {
      sourcePath: inspected.sourcePath,
      sourceName: inspected.fileName,
      scene: inspected.scene,
    };
  }

  async function requestLiveIntent(text, options = {}) {
    const raw = typeof text === 'string' ? text.trim() : '';
    const working = options.working || null;
    // 方案准备（尤其 inspectRaster）可能较慢；先记下发起任务。
    const scope = taskScope();
    // 没有打开影像也没有 @ 文件时，target 为空；仍要给出角色全空的活方案卡。
    const target = raw ? await resolvePlanSource(options.selectedPaths) : null;
    if (scopeIsStale(scope)) {
      removeNode(working);
      notifyScopeStale('方案结果', scope);
      return null;
    }
    const plan = raw ? intentApi.planForIndex(raw, target?.scene || null) : null;
    if (!plan) {
      removeNode(working);
      appendLiveGuidance(
        '这次只按关键词识别「看看植被情况」「看看水体」以及 EVI / SAVI；请换一种说法。',
        raw,
      );
      return null;
    }
    plan.sceneByPath = {};
    plan.imageCandidates = [];
    plan.sceneNames = {};
    plan.soilL = Number.isFinite(Number(plan.soilL)) ? Number(plan.soilL) : 0.5;
    if (target) {
      plan.sourcePath = target.sourcePath;
      plan.sourceName = target.sourceName;
      plan.scene = target.scene;
      if (target.scene) {
        plan.sceneByPath[target.sourcePath] = target.scene;
      }
      // 方案卡里的每个角色都先指向主来源；用户可再逐角色换影像/波段。
      // 确认时按角色自己的 path 交给 sidecar，不再用全局 sourcePath 补齐。
      // 高分耕地提取没有角色，只有一幅主来源影像。
      for (const role of Object.keys(plan.bands || {})) {
        plan.bands[role].path = target.sourcePath;
      }
    } else {
      plan.sourcePath = '';
      plan.sourceName = '';
      plan.scene = null;
    }
    updatePlanDerived(plan);
    await loadPlanImageCandidates(plan);
    if (scopeIsStale(scope)) {
      removeNode(working);
      notifyScopeStale('方案结果', scope);
      return null;
    }
    // 准备阶段结束：占位的「工作中 · 准备方案」被用户气泡和方案卡替换。
    removeNode(working);
    const userTurn = appendLiveTurn('turn live-turn');
    userTurn.appendChild(makeNode('p', 'who', '你'));
    userTurn.appendChild(makeNode('div', 'bubble', raw));
    const card = appendPlanCard(plan);
    if (options.persist) {
      // 方案卡固定先于模型；这里只把可见输入和方案摘要写入发起任务的真实历史。
      await appendHistoryMessage('user', raw, { scope });
      await appendHistoryMessage(
        'assistant',
        `已给出 ${plan.definition.name} 方案卡（来源：${plan.sourceName || '尚未选择影像'}），等待你在本地确认后开算。`,
        { scope },
      );
    }
    if (options.persist || currentConversation?.conversation_id) {
      // 方案卡本身也要能跨整窗重启恢复，而不只是纯文本摘要。
      await persistConversationCards({ scope });
    }
    // 方案卡只负责公式与波段记录；是否开算完全由用户点「按 … 开算」决定。
    return card;
  }

  async function confirmPlan(planId) {
    const plan = planId ? pendingPlans.get(planId) : [...pendingPlans.values()].pop();
    if (!plan) {
      return probeSnapshot();
    }
    // 高分耕地提取走独立入口：真正调用 HRCFR 算法包，不伪装成指数计算。
    if (plan.kind === 'hrcfr') {
      return confirmHrcfrPlan(plan);
    }
    if (plan.confirmed || plan.computing || plan.resultWritten) {
      return probeSnapshot();
    }
    const scope = taskScope();
    // 计算可能持续很久；先记住发起对话，完成消息只写这一段真实历史。
    const conversationId = currentConversation?.conversation_id || '';
    const card = plan.card;
    const button = card?.querySelector('[data-live-confirm]');
    const name = plan.definition.name;
    // 角色未选全时按钮应保持 disabled；这里再兜一层，避免程序化调用绕过门禁。
    if (!planIsReady(plan)) {
      syncPlanConfirm(plan);
      const grid = evaluatePlanGrid(plan);
      let reason = 'plan_incomplete';
      let message = '角色还没有选全：每个角色都要选择影像和波段，机器猜测的波段也要人工确认后才能开算。';
      if (plan.ambiguous?.length && !plan.indexChosen) {
        message = '请先在方案卡上选定要计算的指数，再补齐每个角色的影像和波段。';
      } else if (grid.state === 'loading') {
        reason = 'plan_grid_loading';
        message = '正在读取所选影像的网格元数据；读取完成前不会开算。';
      } else if (grid.state === 'crs_mismatch') {
        reason = 'plan_grid_crs_mismatch';
        message = '所选影像 CRS 不一致；本工具不会偷偷重投影，请先换成同一 CRS 的影像。';
      } else if (grid.state === 'needs_confirm' && plan.gridResampleConfirmed !== true) {
        reason = 'plan_grid_unconfirmed';
        message = '所选影像来自不同网格；先勾选确认按 bilinear 重采样到参考网格，才会开算。';
      }
      appendNeedsCard({ reason, message }, plan);
      return probeSnapshot();
    }
    if (!bridge) {
      appendNeedsCard({
        reason: 'bridge_unavailable',
        message: '当前不在 Electron 窗口中，无法调用本地计算服务。',
      }, plan);
      return probeSnapshot();
    }
    const working = appendLiveWorking('compute');
    plan.computing = true;
    if (button) {
      button.disabled = true;
      button.textContent = `正在计算 ${name}…`;
    }
    // 先把确认后的方案状态落盘；即使计算中途退出，重启后也能看到同一组波段。
    await persistConversationCards({ scope });
    try {
      const rolePaths = plan.definition.roles.map((role) => planRolePath(plan, role)).filter(Boolean);
      const primarySource = planPrimarySource(plan);
      const params = plan.index === 'savi'
        ? { soil_l: Number.isFinite(Number(plan.soilL)) ? Number(plan.soilL) : 0.5 }
        : undefined;
      // 浮点不传系数，服务层按 1/0 计算；整数把本次实际系数显式传给
      // IndexService，并用这次点击作为 calibration_confirmed，避免服务层
      // 把界面上的 0.0001/0 又退回 integer_dn_scale_one 的 1/0。
      const calibration = evaluatePlanCalibration(plan);
      const calibrationNeeded = calibration.state === 'needs_confirm';
      let explicitInteger = false;
      const bands = {};
      for (const role of plan.definition.roles) {
        const item = plan.bands?.[role] || {};
        const entry = planCalibrationEntry(plan, role);
        const band = { path: item.path, band: item.band };
        if (entry?.integer) {
          const coefficients = planCalibrationCoefficients(plan, role);
          if (coefficients.valid) {
            band.scale = coefficients.scale;
            band.offset = coefficients.offset;
            explicitInteger = true;
          }
        }
        bands[role] = band;
      }
      const response = await bridge.computeIndex({
        index: plan.index,
        // sourcePath 只是主来源（预览/记录）；计算以每角色 bands[role].path 为准。
        sourcePath: primarySource.path || rolePaths[0] || '',
        bands,
        params,
        confirmed: true,
        calibrationConfirmed: calibrationNeeded || explicitInteger,
        // 主进程必须按发起任务落盘，不能在延迟期间改用 currentTask。
        taskRoot: scope.taskRoot,
        taskId: scope.taskId,
      });
      removeNode(working);
      if (!scopeIsCurrent(scope)) {
        // 结果仍属于发起任务；不把结果卡或画布写到新任务上。
        if (response?.ok) {
          plan.confirmed = true;
        }
        if (button) {
          button.textContent = response?.ok
            ? `已按 ${name} 开算`
            : `按 ${name} 开算`;
        }
        notifyScopeStale('计算结果', scope);
        return probeSnapshot();
      }
      if (response?.ok) {
        plan.confirmed = true;
        if (button) {
          button.textContent = `已按 ${name} 开算`;
        }
        syncPlanConfirm(plan);
        syncPlanAsk(plan);
        const resultTurn = appendResultCard(response, plan);
        await applyLiveResult(response, plan);
        // 来源快照在 applyLiveResult 里才冻结；补进结果卡后立刻落盘。
        updateResultCardSnapshotData(resultTurn, liveResult);
        // 追加一条完成消息，让这段对话即使切走再切回也不像「还没开算」。
        // 只追加，不改写旧的「等待你在本地确认后开算」。
        const outputName = baseName(response.outputPath) || '结果文件';
        await appendMessageToConversation(
          scope,
          conversationId,
          'assistant',
          `已完成本地 ${name} 计算：${outputName}`,
        );
        // 真结果写进任务 results/ 后刷新文件夹，使右栏「结果」分组立刻列出新文件；
        // 右栏仍停在刚切过去的核对画布。
        await refreshFolderListing();
        await persistConversationCards({ scope });
      } else {
        appendNeedsCard(response || {}, plan);
        // 结果已经落盘但快视图失败时，不能因为再点一次确认又写第二份结果。
        if (response?.outputPath || response?.output_path) {
          plan.resultWritten = true;
        }
        // 快视图失败但结果已写出时，刷新右栏让它仍能看到 results/ 里的新文件。
        if (response?.reason === 'preview_failed'
          && (response.outputPath || response.output_path)) {
          await refreshFolderListing();
        }
        if (button) {
          button.textContent = `按 ${name} 开算`;
        }
        syncPlanConfirm(plan);
      }
    } catch (error) {
      removeNode(working);
      if (!scopeIsCurrent(scope)) {
        notifyScopeStale('计算结果', scope);
        return probeSnapshot();
      }
      appendNeedsCard({
        reason: 'compute_failed',
        message: error?.message || '本地计算请求失败。',
      }, plan);
      if (button) {
        button.textContent = `按 ${name} 开算`;
      }
      syncPlanConfirm(plan);
    } finally {
      removeNode(working);
      plan.computing = false;
    }
    return probeSnapshot();
  }

  async function handleIntentText(text, options = {}) {
    const raw = typeof text === 'string' ? text.trim() : '';
    if (!raw) {
      return false;
    }
    const parsed = intentApi.parseIntent(raw);
    // 高分耕地提取没有评审示意静态卡，任何状态都直接走真实活卡。
    if (parsed?.kind === 'hrcfr') {
      await requestLiveIntent(raw, options);
      return true;
    }
    const hasSource = Boolean(openedRaster) || Boolean(selectedRasterPath(options.selectedPaths));
    // 真实产品路径（空态或已打开影像）必须出活卡；空卡也不拿静态示意顶替。
    if (parsed && (hasSource || currentState === 'empty')) {
      // 关键词方案卡先于大模型：有配置时也不能先打 /agent/chat。
      await requestLiveIntent(raw, options);
      return true;
    }
    if (parsed && currentState !== 'empty') {
      // 评审示意态继续保留静态方案卡，不误切产品空态。
      const fallbackIndex = parsed.index || parsed.ambiguous?.[0] || 'ndvi';
      if (fallbackIndex === 'ndwi') {
        setIndexMode('ndwi');
      } else {
        setIndexMode(fallbackIndex);
      }
      setState('plan', { announce: false });
      const fallbackName = parsed.definition?.name || intentApi.INDEXES[fallbackIndex]?.name || '指数';
      showToast(`已切换到 ${fallbackName} 评审方案`);
      return true;
    }
    return false;
  }

  function probeSnapshot() {
    const visible = (node) => Boolean(node)
      && node.getClientRects().length > 0
      && !node.closest('[hidden]');
    const plans = [...document.querySelectorAll('[data-live-plan]')].filter(visible);
    const results = [...document.querySelectorAll('[data-live-result]')].filter(visible);
    const needs = [...document.querySelectorAll('[data-live-needs]')].filter(visible);
    const workings = [...document.querySelectorAll('[data-live-working]')].filter(visible);
    const plan = plans[plans.length - 1] || null;
    const planModel = plan ? pendingPlans.get(plan.dataset.planId) : null;
    const planGrid = planModel ? evaluatePlanGrid(planModel) : null;
    const planCalibration = planModel ? evaluatePlanCalibration(planModel) : null;
    const result = results[results.length - 1] || null;
    const need = needs[needs.length - 1] || null;
    const working = workings[workings.length - 1] || null;
    const reviewFlag = document.querySelector('.review-flag');
    const compareActive = compareIsActive();
    const folderCompareCandidatesNow = folderCompareCandidates();
    const folderGridNow = folderCompare?.grid || folderComparePending?.grid || null;
    const folderLeft = folderCompare?.left || folderComparePending?.left || null;
    const folderRight = folderCompare?.right || folderComparePending?.right || null;
    const paneRect = (node) => {
      if (!node) {
        return null;
      }
      const rect = node.getBoundingClientRect();
      return {
        left: Math.round(rect.left * 100) / 100,
        top: Math.round(rect.top * 100) / 100,
        width: Math.round(rect.width * 100) / 100,
        height: Math.round(rect.height * 100) / 100,
      };
    };
    // 角色行实量：用于验收「每角色独占一行、控件不重叠」。
    const layoutRect = (node) => {
      if (!node) {
        return null;
      }
      const rect = node.getBoundingClientRect();
      return {
        left: Math.round(rect.left * 100) / 100,
        top: Math.round(rect.top * 100) / 100,
        right: Math.round(rect.right * 100) / 100,
        bottom: Math.round(rect.bottom * 100) / 100,
        width: Math.round(rect.width * 100) / 100,
        height: Math.round(rect.height * 100) / 100,
      };
    };
    const rolesContainer = plan?.querySelector('[data-live-bands]');
    return {
      openState: body.dataset.openState || '',
      hasLiveResult: body.classList.contains('has-live-result'),
      planVisible: Boolean(plan),
      planIndex: plan?.dataset.index || '',
      planIndexChosen: planModel ? planModel.indexChosen !== false : false,
      planAmbiguous: planModel?.ambiguous ? planModel.ambiguous.slice() : [],
      planIndexOptions: Object.keys(intentApi.INDEXES),
      planSoilL: planModel?.soilL ?? null,
      planImageCandidates: (planModel?.imageCandidates || []).map((file) => file.path),
      planButton: plan?.querySelector('[data-live-confirm]')?.textContent || '',
      planConfirmDisabled: Boolean(plan?.querySelector('[data-live-confirm]')?.disabled),
      planGridState: planGrid?.state || '',
      planGridMismatch: Boolean(planGrid
        && (planGrid.state === 'needs_confirm' || planGrid.state === 'crs_mismatch')),
      planGridResampleConfirmed: Boolean(
        planGrid?.state === 'needs_confirm' && planModel?.gridResampleConfirmed === true,
      ),
      planGridNotice: planGrid?.notice || '',
      planGridReferenceRole: planGrid?.referenceRole || '',
      planGridMismatchRoles: planGrid?.mismatchRoles ? planGrid.mismatchRoles.slice() : [],
      planGridConfirmVisible: Boolean(plan?.querySelector('[data-live-grid-confirm]')),
      planCalibrationState: planCalibration?.state || '',
      planCalibrationNeeded: Boolean(planCalibration && planCalibration.state === 'needs_confirm'),
      planCalibrationConfirmed: Boolean(
        planCalibration?.state === 'needs_confirm' && planCalibration.confirmed === true,
      ),
      planCalibrationNotice: planCalibration?.notice || '',
      planCalibrationRoles: (planCalibration?.entries || []).map((entry) => ({
        role: entry.role,
        dtype: entry.dtype,
        integer: entry.integer,
        scale: entry.scale,
        offset: entry.offset,
        scaleOffsetPresent: entry.present,
        needed: planCalibration?.neededRoles?.includes(entry.role) === true,
        inputScale: planModel?.calibrationInputs?.[entry.role]?.scale ?? '',
        inputOffset: planModel?.calibrationInputs?.[entry.role]?.offset ?? '',
      })),
      planCalibrationInputVisible: Boolean(plan?.querySelector('[data-live-calibration-input]')),
      planCalibrationInputs: [...(plan?.querySelectorAll('[data-live-calibration-input]') || [])]
        .map((input) => ({
          role: input.dataset.role || '',
          key: input.dataset.liveCalibrationInput || '',
          value: input.value,
          disabled: Boolean(input.disabled),
        })),
      planCalibrationConfirmVisible: false,
      planLocked: planModel ? planIsLocked(planModel) : false,
      planKind: planModel?.kind || 'index',
      planIndexDisabled: Boolean(plan?.querySelector('[data-live-index]')?.disabled),
      planRoleSelectsDisabled: [...(plan?.querySelectorAll(
        '[data-plan-role-image], [data-plan-role-band]',
      ) || [])].map((select) => Boolean(select.disabled)),
      hrcfrImageVisible: Boolean(plan?.querySelector('[data-live-hrcfr-image]')),
      hrcfrImageDisabled: Boolean(plan?.querySelector('[data-live-hrcfr-image]')?.disabled),
      hrcfrImageValue: plan?.querySelector('[data-live-hrcfr-image]')?.value || '',
      hrcfrRoleRowCount: (plan?.querySelectorAll('[data-live-role]') || []).length,
      hrcfrIndexSelectVisible: Boolean(plan?.querySelector('[data-live-index]')),
      hrcfrCalibrationInputVisible: Boolean(plan?.querySelector('[data-live-calibration-input]')),
      hrcfrLegendRows: [...(result?.querySelectorAll('[data-hrcfr-legend] [data-hrcfr-class]') || [])]
        .map((node) => ({
          classId: node.dataset.hrcfrClass || '',
          color: node.querySelector('[data-hrcfr-color]')?.dataset.hrcfrColor || '',
          text: node.textContent || '',
        })),
      resultKind: result
        ? (result.querySelector('[data-hrcfr-legend]') ? 'hrcfr' : 'index')
        : '',
      planText: plan?.textContent || '',
      planBands: plan?.querySelector('[data-live-bands]')?.textContent || '',
      planFormula: plan?.querySelector('[data-live-formula]')?.textContent || '',
      planRoles: [...(plan?.querySelectorAll('[data-live-role]') || [])].map((node) => ({
        role: node.dataset.role || '',
        path: node.dataset.path || '',
        band: node.dataset.band || '',
        inferred: node.dataset.inferred === 'true',
        text: node.textContent || '',
      })),
      // 角色容器与每行的布局实量，供隐藏窗测试断言角色区修复不回归。
      planRolesContainer: rolesContainer ? {
        tag: rolesContainer.tagName.toLowerCase(),
        className: rolesContainer.className,
        rect: layoutRect(rolesContainer),
      } : null,
      planRoleLayout: [...(plan?.querySelectorAll('[data-live-role]') || [])].map((node) => ({
        role: node.dataset.role || '',
        rect: layoutRect(node),
        label: layoutRect(node.querySelector('.plan-role-label')),
        status: layoutRect(node.querySelector('.plan-role-status')),
        fields: [...node.querySelectorAll('.plan-role-field')].map((field) => layoutRect(field)),
        selects: [...node.querySelectorAll('select')].map((select) => ({
          label: select.getAttribute('aria-label') || '',
          rect: layoutRect(select),
        })),
      })),
      resultVisible: Boolean(result),
      resultIndex: result?.dataset.index || '',
      resultText: result?.textContent || '',
      resultStatsText: result?.querySelector('[data-live-stats]')?.textContent || '',
      resultStatsLabels: [...(result?.querySelectorAll('[data-live-stats] dt') || [])]
        .map((node) => node.textContent || ''),
      resultOutputPath: result?.dataset.outputPath || '',
      hrcfrCompareVisible: Boolean(result?.querySelector('[data-live-compare]')),
      hrcfrCompareText: result?.querySelector('[data-live-compare]')?.textContent || '',
      hrcfrCompareClass: result?.querySelector('[data-live-compare]')?.className || '',
      // 同一对话允许追加多张结果卡；result* 仍表示最新一张，这里另外暴露全部可见卡。
      resultCount: results.length,
      resultCards: results.map((node, index) => ({
        index,
        indexKey: node.dataset.index || '',
        outputPath: node.dataset.outputPath || '',
        text: (node.textContent || '').slice(0, 120),
      })),
      resultResultsDir: liveResult?.resultsDir || '',
      resultPreviewPath: liveResult?.previewPath || '',
      resultPreviewPngPath: liveResult?.previewPngPath || '',
      resultPreviewMode: liveResult?.previewMode || '',
      resultPreviewRamp: liveResult?.previewRamp || '',
      resultPreviewVmin: liveResult?.previewVmin ?? null,
      resultPreviewVmax: liveResult?.previewVmax ?? null,
      resultPreviewStretchLimits: liveResult?.previewStretchLimits || null,
      resultPreviewWidth: liveResult?.previewWidth ?? null,
      resultPreviewSourceWidth: liveResult?.previewSourceWidth ?? null,
      needsVisible: Boolean(need),
      needsReason: need?.dataset.reason || '',
      needsText: need?.textContent || '',
      workingVisible: Boolean(working),
      workingStage: working?.dataset.stage || '',
      workingText: working?.querySelector('[data-live-working-text]')?.textContent || '',
      workingCount: workings.length,
      liveText: liveTranscript?.textContent || '',
      reviewFlagVisible: visible(reviewFlag),
      reviewFlagText: reviewFlag?.textContent || '',
      statusText: statusModel?.textContent || '',
      modelConfigured,
      sendDisabled: Boolean(sendBtn?.disabled),
      modelDialogVisible: visible(modelModal),
      modelFormError: modelFormError?.textContent || '',
      modelKeyState: modelKeyState?.textContent || '',
      modelApiKeyEmpty: !(modelApiKeyInput?.value || ''),
      modelKeyPlaceholder: modelApiKeyInput?.placeholder || '',
      modelConfigPath: modelConfigPath?.textContent || '',
      sceneSrcKind: String(scenePlan.getAttribute('src') || '').startsWith('data:image/')
        ? 'data-url' : 'other',
      sceneSrcIsSample: /assets\/(scene-truecolor)\.png/.test(scenePlan.getAttribute('src') || ''),
      resultSrcKind: String(sceneResult.getAttribute('src') || '').startsWith('data:image/')
        ? 'data-url' : 'other',
      resultSrcIsSample: /assets\/(scene-ndvi)\.png/.test(sceneResult.getAttribute('src') || ''),
      emptyVisible: visible(document.querySelector('.well-empty')),
      sourcePaneVisible: visible(sourcePane),
      resultPaneVisible: visible(resultPane),
      liveLayerVisible: visible(liveLayerLabel),
      liveLayerLabel: liveLayerLabel?.textContent || '',
      liveShelfVisible: visible(liveResultShelf),
      liveShelfName: liveResultName?.textContent || '',
      split: viewport?.classList.contains('is-split') || false,
      compareActive,
      compareMode: compareActive
        ? (folderCompareActive() ? folderCompare.mode : compareMode)
        : '',
      swipe: viewport?.classList.contains('is-swipe') || false,
      swipeRatio: Math.round(swipeRatio * 10000) / 10000,
      swipeDividerVisible: visible(swipeDivider),
      swipeHandleVisible: visible(swipeHandle),
      swipeDividerCursor: swipeDivider ? getComputedStyle(swipeDivider).cursor : '',
      swipeDividerNow: swipeDivider?.getAttribute('aria-valuenow') || '',
      swipeLabelsVisible: visible(swipeLabels),
      sourcePaneClip: sourcePane ? getComputedStyle(sourcePane).clipPath : '',
      compareBtnDisabled: Boolean(compareBtn?.disabled),
      splitBtnDisabled: Boolean(splitBtn?.disabled),
      compareBtnText: compareBtn?.textContent || '',
      splitBtnText: splitBtn?.textContent || '',
      compareBtnTitle: compareBtn?.getAttribute('title') || '',
      splitBtnTitle: splitBtn?.getAttribute('title') || '',
      toastText: toastEl?.textContent || '',
      sourcePaneName: sourcePaneName?.textContent || '',
      sourcePaneSrcKind: String(scenePlan.getAttribute('src') || '').startsWith('data:image/')
        ? 'data-url' : 'other',
      sourcePaneUsesSnapshot: scenePlan.dataset.compareSource === 'snapshot',
      sourceSnapshotAvailable: Boolean(liveResult?.sourcePreviewDataUrl),
      sourceSnapshotName: liveResult?.sourceName || '',
      sourceSnapshotPath: liveResult?.sourceLayerId || '',
      sourceSnapshotPreviewPath: liveResult?.sourcePreviewPath || '',
      sourcePaneMatchesOpened: Boolean(openedRaster?.previewDataUrl)
        && scenePlan.getAttribute('src') === openedRaster.previewDataUrl,
      sourcePaneMatchesResult: Boolean(scenePlan.getAttribute('src'))
        && scenePlan.getAttribute('src') === sceneResult.getAttribute('src'),
      comparePaneRects: compareActive
        ? { source: paneRect(sourcePane), result: paneRect(resultPane) }
        : null,
      canvas: canvasView.getState(),
      zoomLabel: zoomLabel?.textContent || '',
      scaleText: scaleText?.textContent || '',
      scaleGeoref: scaleReadout?.dataset.georef || '',
      scaleBarWidth: scaleBar
        ? Math.round(scaleBar.getBoundingClientRect().width * 100) / 100
        : 0,
      overviewBox: overviewBox
        ? {
          hidden: Boolean(overviewBox.hidden),
          left: overviewBox.style.left || '',
          top: overviewBox.style.top || '',
          width: overviewBox.style.width || '',
          height: overviewBox.style.height || '',
          rect: paneRect(overviewBox),
        }
        : null,
      compareBtnVisible: visible(compareBtn),
      compareBtnRect: paneRect(compareBtn),
      toolbarRect: paneRect(document.getElementById('canvasToolbar')),
      instrLayerSourceVisible: visible(instrLayerSource),
      instrLayerSourceText: instrLayerSource?.textContent || '',
      displayChipText: document.getElementById('displayChip')?.textContent || '',
      sourceLayerNameText: document.getElementById('sourceLayerName')?.textContent || '',
      sourceLayerDescText: document.getElementById('sourceLayerDesc')?.textContent || '',
      canvasFootVisible: visible(canvasFoot),
      canvasFootText: canvasFoot?.textContent || '',
      previewNoticeVisible: Boolean(previewFlag && !previewFlag.hidden),
      previewNoticeText: previewFlag?.textContent || '',
      previewNoticeTitle: previewFlag?.getAttribute('title') || '',
      canvasResultInfoVisible: Boolean(canvasResultInfo && !canvasResultInfo.hidden),
      canvasResultInfoText: canvasResultInfoTable?.textContent || '',
      workspaceRoot,
      currentTaskId: taskIdOf(currentTask),
      currentTaskName: currentTask?.name || '',
      currentTaskRoot: currentTask?.root || '',
      currentTaskResultsDir: currentTask?.results_dir || '',
      currentConversationId: currentConversation?.conversation_id || '',
      currentConversationTitle: currentConversation?.title || '',
      currentConversationMessages: Array.isArray(currentConversation?.messages)
        ? currentConversation.messages.map((message) => ({
          role: message.role,
          content: message.content,
        }))
        : [],
      mentionPaths: mentionPaths.slice(),
      mentionChips: [...document.querySelectorAll('#mentionChips [data-mention-path]')]
        .map((node) => node.dataset.mentionPath || ''),
      mentionMenuVisible: Boolean(mentionMenu && !mentionMenu.hidden),
      mentionCandidates: mentionCandidates.map((file) => file.path),
      mentionCandidateNames: mentionCandidates.map((file) => file.name),
      chatSending,
      taskRowCount: document.querySelectorAll('#taskList .task-item').length,
      taskNames: [...document.querySelectorAll('#taskList .task-name')]
        .map((node) => node.textContent || ''),
      taskDeleteIds: [...document.querySelectorAll('#taskList [data-task-command="delete-task"]')]
        .map((node) => node.dataset.taskId || ''),
      taskDeleteTitles: [...document.querySelectorAll('#taskList [data-task-command="delete-task"]')]
        .map((node) => node.title || ''),
      currentTaskRowName: document.querySelector('#taskList .task-row.is-current .task-name')
        ?.textContent || '',
      conversationItems: [...document.querySelectorAll('#taskList [data-conversation-id]')]
        .map((node) => ({
          id: node.dataset.conversationId || '',
          title: node.querySelector('.conversation-name')?.textContent || '',
          taskId: node.dataset.taskId || '',
        })),
      taskListText: document.getElementById('taskList')?.textContent || '',
      taskRailEmptyVisible: visible(railTasksEmpty),
      newChatDisabled: Boolean(newChatBtn?.disabled),
      openedRasterPath: openedRaster?.sourcePath || '',
      openedRasterName: openedRaster?.fileName || '',
      viewingRasterPath: viewingRaster?.sourcePath || '',
      viewingRasterName: viewingRaster?.fileName || '',
      viewingPreviewMode: viewingRaster?.preview?.mode || '',
      viewingPreviewPath: viewingRaster?.preview?.previewPath
        || viewingRaster?.preview?.previewPngPath || '',
      previewOnly,
      canvasLoadingVisible: folderPreviewLoading,
      canvasLoadingPath: folderPreviewLoadingPath,
      canvasLoadingText: canvasLoadingText?.textContent || '',
      liveResultRetained: Boolean(liveResult),
      rightPaneMode,
      folderPaneVisible: visible(folderPane),
      canvasPaneVisible: visible(canvasPane),
      folderEmptyVisible: visible(folderEmpty),
      folderTaskLabel: folderTaskLabel?.textContent || '',
      folderRefreshInHead: Boolean(folderRefreshBtn?.closest('.instr-head')),
      folderRefreshInResults: Boolean(folderRefreshBtn?.closest('#folderGroups')),
      folderRefreshText: folderRefreshBtn?.textContent || '',
      folderListing: folderListing
        ? (() => {
          const merged = mergedFolderEntries();
          return {
            input: merged.input.map((file) => file.path),
            results: merged.results.map((file) => file.path),
            reports: merged.reports.map((file) => file.path),
            registered: ['input', 'results', 'reports'].flatMap(
              (kind) => merged[kind].filter((file) => file.registered).map((file) => file.path),
            ),
          };
        })()
        : null,
      folderItemCount: document.querySelectorAll('#folderGroups [data-folder-file]').length,
      folderGroupCount: document.querySelectorAll('#folderGroups .folder-group').length,
      folderCheckboxCount: document.querySelectorAll('#folderGroups [data-folder-select]').length,
      folderCompareDockVisible: visible(folderCompareDock),
      folderCompareSelection: folderCompareSelection.map((item) => item.path),
      folderCompareCandidates: folderCompareCandidatesNow.map((item) => item.path),
      folderCompareCanEnter: folderCompareCandidatesNow.length >= 2,
      folderCompareActive: folderCompareActive(),
      folderCompareMode: folderCompare?.mode || '',
      folderCompareLeftPath: folderLeft?.path || '',
      folderCompareLeftName: folderLeft?.name || '',
      folderCompareRightPath: folderRight?.path || '',
      folderCompareRightName: folderRight?.name || '',
      folderCompareLeftSrcKind: String(folderLeft?.previewDataUrl || '').startsWith('data:image/')
        ? 'data-url' : 'other',
      folderCompareRightSrcKind: String(folderRight?.previewDataUrl || '').startsWith('data:image/')
        ? 'data-url' : 'other',
      folderCompareLeftUsesCanvas: folderLeft?.fromCanvas === true,
      folderCompareRightUsesCanvas: folderRight?.fromCanvas === true,
      folderCompareLeftPreview: scenePlan.getAttribute('src') || '',
      folderCompareRightPreview: sceneResult.getAttribute('src') || '',
      folderCompareGridState: folderGridNow?.state || '',
      folderCompareGridNotice: folderGridNow?.notice || '',
      folderComparePending: Boolean(folderComparePending),
      folderCompareNeedsConfirm: folderComparePending?.requiresConfirm === true,
      folderCompareConfirmVisible: visible(folderCompareConfirmBtn),
      folderCompareBtnDisabled: Boolean(folderCompareBtn?.disabled),
      folderCompareBtnText: folderCompareBtn?.textContent || '',
      folderCompareDockExitVisible: visible(folderCompareDockExitBtn),
      folderCompareModeBtnVisible: visible(folderCompareModeBtn),
      folderCompareModeBtnText: folderCompareModeBtn?.textContent || '',
      folderCompareExitVisible: visible(folderCompareExitBtn),
      swipeLabelLeft: swipeLabelLeft?.textContent || '',
      swipeLabelRight: swipeLabelRight?.textContent || '',
      taskModalVisible: Boolean(taskModal && !taskModal.hidden),
      taskWorkspaceHint: taskWorkspaceHint?.textContent || '',
    };
  }

  function applyCanvasRaster(result) {
    const details = describeOpenedScene(result);
    scenePlan.src = result.previewDataUrl;
    scenePlan.alt = `${result.fileName} 的快视图`;
    const overviewSource = document.getElementById('overviewSourceImg');
    if (overviewSource) {
      overviewSource.src = result.previewDataUrl;
      overviewSource.alt = `${result.fileName} 总览`;
    }
    const thumb = document.getElementById('sourceLayerThumb');
    if (thumb) {
      thumb.src = result.previewDataUrl;
    }
    const name = document.getElementById('sourceLayerName');
    if (name) {
      name.textContent = result.fileName;
    }
    const desc = document.getElementById('sourceLayerDesc');
    if (desc) {
      desc.textContent = details.layerDesc;
    }
    const instr = document.getElementById('instrLayerSource');
    if (instr) {
      instr.textContent = details.isResult ? '结果 · 结果图层' : '快视图 · 源影像';
    }
    const chip = document.getElementById('displayChip');
    if (chip) {
      // 结果图层不再在工具栏右侧重复「伪彩色」芯片；显示说明留在色带和结果卡。
      chip.hidden = details.isResult;
      if (!details.isResult) {
        chip.textContent = details.bandText;
      }
    }
    const crs = document.getElementById('statusCrs');
    if (crs) {
      crs.textContent = details.crsText;
    }
    const resolution = document.getElementById('statusResolution');
    if (resolution) {
      resolution.textContent = details.resolution || '—';
    }
    const size = document.getElementById('statusSize');
    if (size) {
      size.textContent = details.sizeText;
    }
    updatePreviewNotice(result);
    fitCanvas();
    canvasView.refresh();
  }

  function clearPreviewResultInfo() {
    if (canvasResultInfo) {
      canvasResultInfo.hidden = true;
      canvasResultInfo.open = false;
    }
    if (canvasResultInfoTable) {
      canvasResultInfoTable.textContent = '';
    }
  }

  /**
   * 文件夹里点开已算结果的说明：指数、公式、角色文件/波段、定标、云掩膜、
   * 统计与输出路径。全部来自结果卡 / 结果文件标签，缺项写「无记录」。
   */
  function renderPreviewResultInfo(result) {
    const info = result?.resultInfo;
    if (!info?.isResult) {
      clearPreviewResultInfo();
      return;
    }
    const stats = info.statistics || {};
    const roleText = Array.isArray(info.roles) && info.roles.length
      ? info.roles
        .map((item) => `${item.label || item.role} B${item.band || 1}（${item.file || '无记录'}）`)
        .join('；')
      : '无记录';
    const validText = stats.valid_pixels === undefined
      ? '无记录'
      : `${formatCount(stats.valid_pixels)}（${formatNumber((stats.valid_ratio || 0) * 100, 1)}%），`
        + `最小/最大 ${formatNumber(stats.min)} / ${formatNumber(stats.max)}，`
        + `均值 ${formatNumber(stats.mean)}，标准差 ${formatNumber(stats.std)}`;
    if (canvasResultInfoTable) {
      canvasResultInfoTable.textContent = '';
      appendDetailRows(canvasResultInfoTable, [
        ['指数', info.indexName || info.indexKey || '无记录'],
        ['公式', info.formula || '无记录'],
        ['角色与波段', roleText],
        ['反射率 scale/offset', info.reflectanceText || '无记录'],
        ['云掩膜', info.cloudMask || '无记录'],
        ['统计', validText],
        ['输出', info.outputPath || '无记录'],
        ['记录来源', info.recordSource || '无记录'],
      ]);
    }
    if (canvasResultInfo) {
      canvasResultInfo.hidden = false;
    }
    // 结果预览沿用开算时的色带与 2%–98% 拉伸；来源单波段保持灰度、不显示色带。
    const preview = result?.preview || {};
    const ramp = preview.ramp || '';
    if (ramp && liveRamp) {
      liveRamp.hidden = false;
      if (liveRampImg) {
        liveRampImg.src = rampColorbarSrc(ramp);
        liveRampImg.alt = `${info.indexName || info.indexKey || '指数'} 色带`;
      }
      const tickValues = rampTickValues(
        stats,
        preview.vmin,
        preview.vmax,
        preview.stretchLimits,
      );
      if (liveRampTicks && tickValues.length) {
        liveRampTicks.textContent = '';
        for (const value of tickValues) {
          liveRampTicks.appendChild(makeNode('span', '', formatNumber(value, 2)));
        }
      }
    }
  }

  /**
   * 文件夹点选：只更新画布预览与显示态，不写 openedRaster、不登记计算来源。
   */
  function renderPreviewRaster(result) {
    if (!result || result.ok !== true) {
      showToast(result?.message || '预览影像失败');
      return;
    }
    // 点文件名预览会重写画布：先退出两景对比（勾选保留），避免对比态和新预览串图。
    if (folderCompareActive()) {
      folderCompare = null;
      folderComparePending = null;
      body.classList.remove('folder-compare-active');
    }
    previewOnly = true;
    body.dataset.previewOnly = 'true';
    viewingRaster = result;
    openFailure = null;
    setState('empty', { keepOpened: true, updateUrl: false });
    body.classList.add('has-opened-raster');
    body.classList.remove('has-open-failure');
    body.dataset.openState = openedRaster ? 'opened' : 'preview';
    body.dataset.openSourcePath = openedRaster?.sourcePath || '';
    body.dataset.viewingSourcePath = result.sourcePath || '';
    applyCanvasRaster(result);
    applyStateVisibility();
    setRightPaneMode('canvas', { refresh: false });
    renderPreviewResultInfo(result);
    showToast(`正在预览 ${result.fileName}（只更新画布，不改动开算来源）`);
  }

  function renderOpenedRaster(result) {
    if (!result || result.ok !== true) {
      showOpenFailure(result?.message, result?.sourcePath);
      return;
    }
    cancelPendingFolderPreview();
    const previousTaskId = taskIdOf(currentTask);
    // 同一任务下打开影像（含已有任务本会话的首景）都保留该任务已有的真结果与对话；
    // 只有换任务或新建任务时才清空。
    const isAppend = Boolean(result.task?.task_id)
      && previousTaskId === result.task.task_id;
    openedRaster = result;
    viewingRaster = result;
    previewOnly = false;
    body.dataset.previewOnly = '';
    openFailure = null;
    if (!isAppend) {
      clearLiveResult();
      // 换任务 / 新任务时对话流缓存也必须一起丢弃，避免卡串到新任务。
      conversationLiveCache.clear();
      clearLiveConversation();
    }
    setState('empty', { keepOpened: true, updateUrl: false });
    body.classList.add('has-opened-raster');
    body.classList.remove('has-open-failure');
    body.dataset.openState = 'opened';
    body.dataset.openSourcePath = result.sourcePath || '';
    body.dataset.viewingSourcePath = result.sourcePath || '';
    if (result.task) {
      // 主进程在没有任务时经 sidecar 建了「未命名任务」；这里只消费 DTO。
      const isNewTask = previousTaskId !== result.task.task_id;
      upsertTask(result.task);
      currentTask = result.task;
      expandedTaskIds.add(result.task.task_id);
      if (!taskConversations.has(result.task.task_id)) {
        taskConversations.set(result.task.task_id, []);
      }
      if (isNewTask) {
        currentConversation = null;
      }
      renderTaskList();
    }

    applyCanvasRaster(result);
    homeTitle.textContent = result.fileName;
    composerInput.placeholder = composerInput.dataset.scenePlaceholder || '询问这景影像';
    applyStateVisibility();
    setRightPaneMode('canvas', { refresh: false });
    // 打开影像会把外部绝对路径登记进当前任务 layers.json；这里失效 @ 候选
    // 缓存与飞行中请求，下一次打开 @ 菜单必须重新读取，不能返回打开前的旧列表。
    invalidateMentionCandidates();
    refreshFolderListing();
    showToast(`已打开 ${result.fileName}（仅预览，尚未开算）`);
  }

  function showOpenFailure(message, sourcePath) {
    cancelPendingFolderPreview();
    openedRaster = null;
    viewingRaster = null;
    previewOnly = false;
    body.dataset.previewOnly = '';
    clearLiveResult();
    clearLiveConversation();
    openFailure = {
      message: message || '打开影像失败',
      sourcePath: sourcePath || '',
    };
    setState('empty', { keepOpened: true, updateUrl: false });
    body.classList.remove('has-opened-raster');
    body.classList.add('has-open-failure');
    body.dataset.openState = 'failed';
    body.dataset.openSourcePath = sourcePath || '';
    body.dataset.viewingSourcePath = '';
    // 失败时清掉可能残留的真实预览与示意静帧，避免被误认为刚打开的那一景。
    scenePlan.removeAttribute('src');
    scenePlan.alt = '尚未打开影像';
    const overviewSource = document.getElementById('overviewSourceImg');
    overviewSource?.removeAttribute('src');
    const thumb = document.getElementById('sourceLayerThumb');
    thumb?.removeAttribute('src');
    const name = document.getElementById('sourceLayerName');
    if (name) {
      name.textContent = '未打开影像';
    }
    const desc = document.getElementById('sourceLayerDesc');
    if (desc) {
      desc.textContent = '打开失败，没有可展示的图层';
    }
    const failureText = document.getElementById('openFailureText');
    if (failureText) {
      failureText.textContent = openFailure.sourcePath
        ? `${openFailure.message}（${openFailure.sourcePath}）`
        : openFailure.message;
    }
    homeTitle.textContent = '打开影像失败';
    composerInput.placeholder = '也可以先问我能做什么';
    updatePreviewNotice(null);
    fitCanvas();
    setRightPaneMode('canvas', { refresh: false });
    applyStateVisibility();
    showToast(`打开影像失败：${openFailure.message}`);
  }

  function runCommand(command) {
    switch (command) {
      case 'run-ndvi':
        if (openedRaster) {
          showToast('请在对话里的方案卡上点「按 NDVI 开算」后再计算');
          break;
        }
        if (indexMode === 'ndwi') {
          showToast('NDWI 计算尚未接入；当前停留在 NDWI 方案，未生成结果');
          break;
        }
        setState('result', { announce: true });
        showToast('已按 NDVI 展示评审示意结果；不是真实计算');
        break;
      case 'run-ndwi':
        // 不进入 NDVI 结果态，也不伪造 NDWI 统计。
        if (openedRaster) {
          showToast('请在对话里的 NDWI 方案卡上点「按 NDWI 开算」后再计算');
        } else {
          showToast('NDWI 真实计算需先打开影像；当前评审示意尚未接入计算');
        }
        break;
      case 'adjust-bands':
        if (openedRaster) {
          showToast('请在对话里的方案卡上点「调整波段」');
          break;
        }
        setState('plan-bands', { announce: true });
        break;
      case 'compare-source':
      case 'compare':
        if (liveCompareAvailable() || (liveResult && previewOnly)) {
          toggleCompare(compareMode);
          break;
        }
        if (liveResult && !previewOnly) {
          showToast('当前显示的不是本次结果的来源画布；回到核对画布后再对比');
          break;
        }
        if (reviewCompareAvailable()) {
          toggleCompare(compareMode);
          break;
        }
        if (openedRaster) {
          showToast('还没有计算结果；先确认方案并开算后再对比');
          break;
        }
        setState('compare', { announce: true });
        break;
      case 'select-layer':
        if (openedRaster && liveResult) {
          showToast(liveCompare ? '当前分屏展示来源与本次结果' : `当前展示 ${liveResult.indexName} 计算结果`);
        } else if (openedRaster) {
          showToast(`当前展示 ${openedRaster.fileName} 的真实快视图`);
        } else if (currentState === 'result' || currentState === 'compare') {
          setState('result');
          showToast('已回到 NDVI 评审示意图层');
        } else {
          showToast('已选中的是来源影像；当前为评审示意预览');
        }
        break;
      case 'intent-vegetation':
        handleIntentText('看看植被情况');
        break;
      case 'intent-water':
        handleIntentText('看看水体');
        break;
      case 'mention':
        composerInput.focus();
        if (!composerInput.value) {
          composerInput.value = '@';
        }
        openMentionMenu('');
        break;
      case 'new-task':
        createTaskDialogThroughUi();
        break;
      case 'open-task':
        if (!requireBridge('打开任务')) {
          break;
        }
        bridge
          .openTaskDialog()
          .then(async (response) => {
            if (response?.canceled) {
              return;
            }
            if (!response?.ok) {
              showToast(response?.message || '打开任务失败');
              return;
            }
            await applyOpenedTask(response, taskIdOf(currentTask));
            const label = response.task?.name || response.task?.task_id;
            showToast(`已打开任务「${label}」`);
          })
          .catch((error) => {
            showToast(error?.message || '打开任务失败');
          });
        break;
      case 'new-chat':
        startNewConversation();
        break;
      case 'open-image':
        if (!requireBridge('打开真实影像')) {
          break;
        }
        bridge.openRasterDialog().catch((error) => {
          showOpenFailure(error?.message || '打开影像失败');
        });
        break;
      case 'fit':
        fitCanvas();
        showToast('已适应画布');
        break;
      case 'reset-width':
        document.documentElement.style.removeProperty('--canvas-w');
        try {
          window.localStorage.removeItem('rs-agent.canvas-width');
        } catch {
          // 忽略不可用的本地存储。
        }
        showToast('已重置核对画布宽度');
        break;
      case 'model-config':
        return openModelConfig();
      case 'about':
      case 'about-sidecar':
        openAbout();
        break;
      case 'quit':
        if (requireBridge('退出应用')) {
          bridge.quit();
        }
        break;
      default:
        break;
    }
  }

  async function sendChatThroughSidecar(text, selectedPaths = []) {
    if (!bridge) {
      showToast('当前不在 Electron 窗口中，无法发送对话');
      return false;
    }
    const scope = taskScope();
    if (!scope.taskId || !scope.taskRoot) {
      showToast('当前还没有任务；请先新建任务或打开一景影像。');
      return false;
    }
    let conversation = await ensureCurrentConversation(scope);
    if (!conversation) {
      return false;
    }
    if (isDraftConversation(conversation)) {
      // 普通聊天的第一句话才把草稿落盘；模型请求必须带真实对话 id。
      conversation = await persistDraftConversation(scope);
      if (!conversation || isDraftConversation(conversation)) {
        return false;
      }
    }
    if (!scopeIsCurrent(scope)) {
      // 建对话期间已经切走：不再把用户气泡或请求写到新任务。
      notifyScopeStale('对话', scope);
      return false;
    }
    // 先显示用户气泡；成功后用 sidecar 返回的完整历史重绘，避免本地重复。
    const userTurn = appendLiveTurn('turn live-turn');
    userTurn.appendChild(makeNode('p', 'who', '你'));
    userTurn.appendChild(makeNode('div', 'bubble', text));
    // 统一的「工作中 · 等待模型」；成功后 renderConversation 会整段替换。
    const working = appendLiveWorking('model');

    chatSending = true;
    syncSendAvailability();
    try {
      const response = await bridge.sendChat({
        // 发送时记录的 taskRoot/taskId 才是这一轮对话的归属。
        taskRoot: scope.taskRoot,
        taskId: scope.taskId,
        conversationId: conversation.conversation_id,
        message: text,
        selectedPaths,
      });
      if (!scopeIsCurrent(scope)) {
        // 回复已经写入发起任务的 conversations/；当前任务保持原样。
        removeNode(working);
        notifyScopeStale('回复', scope);
        return true;
      }
      if (!response?.ok) {
        showToast(response?.message || '对话请求失败');
        removeNode(working);
        // 失败时仍以磁盘历史为准（用户消息已由 sidecar 先写入）。
        try {
          const reloaded = await bridge.getConversation(
            scope.taskRoot,
            conversation.conversation_id,
          );
          if (!scopeIsCurrent(scope)) {
            return false;
          }
          if (reloaded?.ok) {
            // 整段重绘会清掉活卡和 pendingPlans；对话流里还有卡时只更新
            // 文本气泡的历史摘要，不动卡与确认按钮的绑定。
            const hasLiveCards = liveConversationHasCards();
            updateConversationSummary(reloaded.conversation);
            if (!hasLiveCards) {
              renderConversation(reloaded.conversation);
            }
          }
        } catch {
          // 重载失败也保留已插入的用户气泡与活卡。
        }
        return false;
      }
      // 普通聊天只追加这一问一答，不整段重绘：已有方案卡 / 结果卡 / 停问卡
      // 必须留在对话流里，pendingPlans 也保持原样，确认仍绑定原方案。
      removeNode(working);
      const reply = (typeof response.reply === 'string' ? response.reply.trim() : '')
        || lastAssistantMessageContent(response.conversation);
      updateConversationSummary(response.conversation);
      if (reply) {
        appendLiveGuidance(reply);
      }
      return true;
    } catch (error) {
      removeNode(working);
      if (!scopeIsCurrent(scope)) {
        notifyScopeStale('回复', scope);
        return false;
      }
      showToast(error?.message || '对话请求失败');
      return false;
    } finally {
      chatSending = false;
      syncSendAvailability();
    }
  }

  /**
   * 回车和发送按钮的唯一入口。
   *
   * 指数意图必须在模型门禁之前分流：即使未配置 MODEL，也要立刻出方案卡；
   * 方案卡不调用 /agent/chat，确认前也不调用 /index/compute。普通聊天在
   * 未配置模型时仍保持不发网络请求。
   */
  async function sendComposer() {
    if (chatSending) {
      return;
    }
    const value = composerInput.value.trim();
    if (!value) {
      showToast('先输入要询问的内容');
      composerInput.focus();
      return;
    }
    const selectedPaths = mentionPaths.slice();
    const parsed = intentApi.parseIntent(value);
    if (parsed) {
      composerInput.value = '';
      closeMentionMenu();
      syncSendAvailability();
      // 真实产品路径（空态 / 已打开 / @ 了影像）出活卡；评审示意态保持静态卡。
      const liveIntent = currentState === 'empty'
        || Boolean(openedRaster)
        || Boolean(selectedRasterPath(selectedPaths));
      const working = liveIntent ? appendLiveWorking('plan') : null;
      try {
        await handleIntentText(value, { selectedPaths, persist: true, working });
      } finally {
        removeNode(working);
        resetMentions();
        syncSendAvailability();
      }
      return;
    }
    if (!modelConfigured) {
      showToast('未配置模型，发送已禁用；仍可使用离线指令与本地指数计算');
      syncSendAvailability();
      return;
    }
    composerInput.value = '';
    closeMentionMenu();
    syncSendAvailability();
    try {
      await sendChatThroughSidecar(value, selectedPaths);
    } finally {
      resetMentions();
      syncSendAvailability();
    }
  }

  // ---------- 初始化状态 ----------
  indexMode = readInitialIndex();
  setState(readInitialState(), { updateUrl: false });
  fitCanvas();
  setRightPaneMode(currentState === 'empty' ? 'folder' : 'canvas');
  renderTaskList();
  window.rsAgentWorkspaceReady = initWorkspace();

  // ---------- 窗口控制 ----------
  const winMin = document.getElementById('winMin');
  const winMax = document.getElementById('winMax');
  const winClose = document.getElementById('winClose');

  winMin?.addEventListener('click', () => {
    if (requireBridge('最小化窗口')) {
      bridge.minimize();
    }
  });
  winMax?.addEventListener('click', () => {
    if (requireBridge('最大化窗口')) {
      bridge.toggleMaximize().then((maximized) => {
        body.classList.toggle('window-maximized', Boolean(maximized));
      });
    }
  });
  winClose?.addEventListener('click', () => {
    if (requireBridge('关闭窗口')) {
      bridge.close();
    }
  });

  document.getElementById('titlebar')?.addEventListener('dblclick', (event) => {
    if (event.target.closest('.win-btns')) {
      return;
    }
    if (requireBridge('最大化窗口')) {
      bridge.toggleMaximize().then((maximized) => {
        body.classList.toggle('window-maximized', Boolean(maximized));
      });
    }
  });

  bridge?.isMaximized?.().then((maximized) => {
    body.classList.toggle('window-maximized', Boolean(maximized));
  });
  bridge?.onMaximized?.((maximized) => {
    body.classList.toggle('window-maximized', Boolean(maximized));
  });

  // ---------- 菜单 ----------
  let lastCommandPromise = Promise.resolve();
  document.querySelectorAll('.menu-trigger').forEach((trigger) => {
    trigger.addEventListener('click', (event) => {
      event.stopPropagation();
      const wrap = trigger.closest('.menu-wrap');
      const wasOpen = wrap.classList.contains('open');
      closeMenus();
      if (!wasOpen) {
        wrap.classList.add('open');
        trigger.setAttribute('aria-expanded', 'true');
      }
    });
  });

  document.addEventListener('click', (event) => {
    if (!event.target.closest('.menu-wrap')) {
      closeMenus();
    }
  });

  document.querySelectorAll('[data-command]').forEach((node) => {
    node.addEventListener('click', (event) => {
      event.stopPropagation();
      closeMenus();
      lastCommandPromise = Promise.resolve(runCommand(node.dataset.command));
    });
  });

  // ---------- 工具栏 / 画布 ----------
  document.getElementById('zoomOut')?.addEventListener('click', () => canvasView.zoomBy(1 / ZOOM_STEP));
  document.getElementById('zoomIn')?.addEventListener('click', () => canvasView.zoomBy(ZOOM_STEP));
  document.getElementById('fitBtn')?.addEventListener('click', () => {
    fitCanvas();
    showToast('已适应画布');
  });
  compareBtn?.addEventListener('click', () => {
    if (!compareBtn.disabled) {
      toggleCompare(compareMode);
      return;
    }
    showToast('开算之后才能与来源快照对比');
  });
  splitBtn?.addEventListener('click', () => {
    if (!splitBtn.disabled) {
      toggleCompareMode();
      return;
    }
    showToast('开算之后才能分屏或滑动核对来源与结果');
  });
  swipeDivider?.addEventListener('pointerdown', startSwipeDrag);
  swipeDivider?.addEventListener('pointermove', moveSwipeDrag);
  swipeDivider?.addEventListener('pointerup', endSwipeDrag);
  swipeDivider?.addEventListener('pointercancel', endSwipeDrag);
  swipeDivider?.addEventListener('lostpointercapture', endSwipeDrag);
  swipeDivider?.addEventListener('keydown', (event) => {
    if (event.key === 'ArrowLeft') {
      event.preventDefault();
      nudgeSwipe(-0.02);
    } else if (event.key === 'ArrowRight') {
      event.preventDefault();
      nudgeSwipe(0.02);
    } else if (event.key === 'Home') {
      event.preventDefault();
      applySwipeRatio(SWIPE_MIN);
    } else if (event.key === 'End') {
      event.preventDefault();
      applySwipeRatio(SWIPE_MAX);
    }
  });

  for (const select of [
    document.getElementById('bandRed'),
    document.getElementById('bandNir'),
    document.getElementById('bandGreen'),
    document.getElementById('bandNirNdwi'),
  ]) {
    select?.addEventListener('change', () => {
      showToast('波段选择已记录为示意；真实重算将在接入影像后启用');
    });
  }

  // ---------- 核对画布宽度拖曳 ----------
  try {
    const savedWidth = Number(window.localStorage.getItem('rs-agent.canvas-width'));
    if (Number.isFinite(savedWidth) && savedWidth >= 380 && savedWidth <= 760) {
      document.documentElement.style.setProperty('--canvas-w', `${savedWidth}px`);
    }
  } catch {
    // 忽略不可用的本地存储。
  }

  resizer?.addEventListener('pointerdown', (event) => {
    event.preventDefault();
    dragStart = {
      x: event.clientX,
      width: inspect.getBoundingClientRect().width,
    };
    resizer.classList.add('dragging');
    resizer.setPointerCapture?.(event.pointerId);
    body.style.cursor = 'col-resize';
  });

  resizer?.addEventListener('pointermove', (event) => {
    if (!dragStart) {
      return;
    }
    const delta = dragStart.x - event.clientX;
    const maxWidth = Math.min(760, Math.max(460, window.innerWidth * 0.6));
    const next = clamp(dragStart.width + delta, 380, maxWidth);
    document.documentElement.style.setProperty('--canvas-w', `${Math.round(next)}px`);
  });

  function endResize(event) {
    if (!dragStart) {
      return;
    }
    dragStart = null;
    resizer.classList.remove('dragging');
    body.style.cursor = '';
    resizer.releasePointerCapture?.(event.pointerId);
    const width = Math.round(inspect.getBoundingClientRect().width);
    try {
      window.localStorage.setItem('rs-agent.canvas-width', String(width));
    } catch {
      // 忽略不可用的本地存储。
    }
  }

  resizer?.addEventListener('pointerup', endResize);
  resizer?.addEventListener('pointercancel', endResize);

  // ---------- 实况对话里的方案确认 / 调整 / 结果操作 ----------
  liveTranscript?.addEventListener('click', (event) => {
    const confirm = event.target.closest('[data-live-confirm]');
    if (confirm) {
      const turn = confirm.closest('[data-live-plan]');
      liveActionPromise = confirmPlan(turn?.dataset.planId);
      return;
    }
    const adjust = event.target.closest('[data-live-adjust]');
    if (adjust) {
      const turn = adjust.closest('[data-live-plan]');
      const plan = pendingPlans.get(turn?.dataset.planId);
      if (plan) {
        appendBandPanel(plan);
      }
      return;
    }
    const compare = event.target.closest('[data-live-compare]');
    if (compare) {
      if (liveResult) {
        toggleCompare(compareMode);
      }
      return;
    }
  });

  // ---------- 隐藏窗验收钩子（页面内，不需要向 DISPLAY 发键鼠） ----------
  window.rsAgentProbe = {
    snapshot() {
      return probeSnapshot();
    },
    async modelInfo() {
      if (!bridge) {
        return { info: null, snapshot: probeSnapshot() };
      }
      const info = await bridge.getInfo();
      applyModelSummary(info?.model);
      return { info, snapshot: probeSnapshot() };
    },
    async getModelConfig() {
      if (!bridge) {
        return { response: { ok: false, message: 'bridge_unavailable' }, snapshot: probeSnapshot() };
      }
      const response = await bridge.getModelConfig();
      if (response?.ok) {
        fillModelForm(response.config, response.configPath, response.warning);
        applyModelSummary(response.config);
      }
      return { response, snapshot: probeSnapshot() };
    },
    async saveModelConfig(config) {
      if (!bridge) {
        return { response: { ok: false, message: 'bridge_unavailable' }, snapshot: probeSnapshot() };
      }
      const response = await bridge.saveModelConfig(config || {});
      if (response?.ok) {
        fillModelForm(response.config, response.configPath, '');
        applyModelSummary(response.config);
      }
      return { response, snapshot: probeSnapshot() };
    },
    async openModelDialog() {
      const item = document.querySelector('[data-menu="settings"] [data-command="model-config"]');
      if (!item) {
        return { ...probeSnapshot(), openedFromMenu: '', menuError: '未找到设置菜单中的模型配置项' };
      }
      item.click();
      await lastCommandPromise;
      return { ...probeSnapshot(), openedFromMenu: 'settings' };
    },
    async saveModelDialog(config) {
      const next = config || {};
      if (modelInput) {
        modelInput.value = next.model || '';
      }
      if (modelBaseUrlInput) {
        modelBaseUrlInput.value = next.baseUrl || '';
      }
      if (modelApiKeyInput) {
        modelApiKeyInput.value = next.apiKey || '';
      }
      if (modelProxyCheck) {
        modelProxyCheck.checked = Boolean(next.useSystemProxy);
      }
      await saveModelConfigFromForm();
      return probeSnapshot();
    },
    async submitIntent(text) {
      await handleIntentText(text);
      return probeSnapshot();
    },
    async submitComposer(text) {
      // 走真实输入框与回车事件，和用户发送同一路径，不再直接调用内部函数。
      if (composerInput) {
        composerInput.value = typeof text === 'string' ? text : '';
        composerInput.dispatchEvent(new Event('input', { bubbles: true }));
        composerInput.dispatchEvent(new KeyboardEvent('keydown', {
          key: 'Enter',
          bubbles: true,
          cancelable: true,
        }));
        await liveActionPromise;
      } else {
        await sendComposer();
      }
      return probeSnapshot();
    },
    async startComposer(text, options = {}) {
      if (!composerInput) {
        return probeSnapshot();
      }
      composerInput.value = typeof text === 'string' ? text : '';
      composerInput.dispatchEvent(new Event('input', { bubbles: true }));
      composerInput.dispatchEvent(new KeyboardEvent('keydown', {
        key: 'Enter',
        bubbles: true,
        cancelable: true,
      }));
      const settle = Math.max(0, Number(options.settleMs) || 0);
      if (settle > 0) {
        await new Promise((resolve) => setTimeout(resolve, settle));
      }
      return probeSnapshot();
    },
    async startConfirm(options = {}) {
      // 真实点击方案卡上的「按 … 开算」，未选全时 disabled 会自然拦住。
      const plan = options.planId
        ? pendingPlans.get(options.planId)
        : [...pendingPlans.values()].pop();
      const button = plan?.card?.querySelector('[data-live-confirm]');
      if (button && !button.disabled) {
        button.click();
      }
      const settle = Math.max(0, Number(options.settleMs) || 0);
      if (settle > 0) {
        await new Promise((resolve) => setTimeout(resolve, settle));
      }
      return probeSnapshot();
    },
    async finishAction() {
      const pending = liveActionPromise;
      if (pending) {
        await pending;
      }
      return probeSnapshot();
    },
    async listMentions(query) {
      await openMentionMenu(typeof query === 'string' ? query : '');
      return probeSnapshot();
    },
    addMention(filePath) {
      addMention(filePath);
      return probeSnapshot();
    },
    removeMention(filePath) {
      removeMention(filePath);
      return probeSnapshot();
    },
    async appendMessage(role, content) {
      const conversation = await appendHistoryMessage(role, content);
      return { conversation, snapshot: probeSnapshot() };
    },
    async inspectRaster(filePath) {
      if (!bridge) {
        return { ok: false, message: 'bridge_unavailable', snapshot: probeSnapshot() };
      }
      const response = await bridge.inspectRaster(filePath);
      return { response, snapshot: probeSnapshot() };
    },
    confirmPlan(planId) {
      return confirmPlan(planId);
    },
    async setPlanRole(options = {}) {
      const plan = options.planId
        ? pendingPlans.get(options.planId)
        : [...pendingPlans.values()].pop();
      const role = options.role;
      if (!plan || !intentApi.ROLE_INFO[role]) {
        return probeSnapshot();
      }
      if (!plan.bands[role]) {
        plan.bands[role] = { path: '', band: '', inferred: false };
      }
      const item = plan.bands[role];
      if (Object.prototype.hasOwnProperty.call(options, 'path')) {
        const nextPath = String(options.path || '');
        item.path = nextPath;
        // 用户亲手选了影像，就不再是机器猜测；旧波段等 scene 回来再校验范围。
        item.inferred = false;
        if (!nextPath) {
          item.band = '';
        } else {
          addPlanImageCandidate(plan, nextPath);
          if (!plan.sourcePath) {
            plan.sourcePath = nextPath;
            plan.sourceName = baseName(nextPath);
          }
        }
      }
      if (Object.prototype.hasOwnProperty.call(options, 'band')) {
        const nextBand = Number(options.band);
        item.band = Number.isFinite(nextBand) && nextBand >= 1 ? nextBand : '';
        item.inferred = false;
      }
      updatePlanDerived(plan);
      if (item.path && !planSceneFor(plan, item.path)) {
        await ensurePlanScene(plan, item.path);
      }
      const scene = planSceneFor(plan, item.path);
      const bandCount = Array.isArray(scene?.bands) ? scene.bands.length : 0;
      if (item.band && bandCount && Number(item.band) > bandCount) {
        item.band = '';
      }
      updatePlanDerived(plan);
      if (plan.card?.isConnected) {
        renderPlanRoles(plan, plan.bandsHolder);
      }
      await persistConversationCards();
      return probeSnapshot();
    },
    async setHrcfrImage(options = {}) {
      const plan = options.planId
        ? pendingPlans.get(options.planId)
        : [...pendingPlans.values()].pop();
      if (!plan || plan.kind !== 'hrcfr' || planIsLocked(plan)) {
        return probeSnapshot();
      }
      const nextPath = String(options.path ?? options.filePath ?? '');
      if (nextPath) {
        addPlanImageCandidate(plan, nextPath, baseName(nextPath));
      }
      plan.sourcePath = nextPath;
      plan.sourceName = nextPath ? baseName(nextPath) : '';
      if (plan.turn) {
        renderPlanCardInto(plan, plan.turn);
      }
      if (nextPath) {
        await ensurePlanScene(plan, nextPath);
      }
      await persistConversationCards();
      return probeSnapshot();
    },
    async setPlanIndex(options = {}) {
      const plan = options.planId
        ? pendingPlans.get(options.planId)
        : [...pendingPlans.values()].pop();
      const indexKey = String(options.index || '').toLowerCase();
      if (!plan || !intentApi.INDEXES[indexKey]) {
        return probeSnapshot();
      }
      switchPlanIndex(plan, indexKey);
      await persistConversationCards();
      return probeSnapshot();
    },
    async setPlanSoilL(options = {}) {
      const plan = options.planId
        ? pendingPlans.get(options.planId)
        : [...pendingPlans.values()].pop();
      const value = Number(options.value ?? options.soilL);
      if (!plan || !Number.isFinite(value) || value < 0) {
        return probeSnapshot();
      }
      plan.soilL = value;
      if (plan.formulaDd) {
        plan.formulaDd.textContent = planFormulaText(plan);
      }
      const input = plan.card?.querySelector('[data-live-soil-l]');
      if (input) {
        input.value = String(value);
      }
      await persistConversationCards();
      return probeSnapshot();
    },
    async setPlanGridConfirm(options = {}) {
      const plan = options.planId
        ? pendingPlans.get(options.planId)
        : [...pendingPlans.values()].pop();
      if (!plan) {
        return probeSnapshot();
      }
      const grid = evaluatePlanGrid(plan);
      if (grid.state !== 'needs_confirm') {
        return probeSnapshot();
      }
      const confirmed = options.confirmed !== false;
      plan.gridResampleConfirmed = confirmed;
      if (plan.card?.isConnected) {
        renderPlanGridNotice(plan);
      }
      syncPlanConfirm(plan);
      syncPlanAsk(plan);
      await persistConversationCards();
      return probeSnapshot();
    },
    // 兼容旧隐藏窗探针：不再有定标勾选，只允许设置整数角色的 scale/offset 输入。
    async setPlanCalibration(options = {}) {
      const plan = options.planId
        ? pendingPlans.get(options.planId)
        : [...pendingPlans.values()].pop();
      if (!plan) {
        return probeSnapshot();
      }
      const calibration = evaluatePlanCalibration(plan);
      const bands = options.bands && typeof options.bands === 'object' ? options.bands : {};
      const wantedRoles = Array.isArray(options.roles)
        ? options.roles.map((role) => String(role))
        : calibration.neededRoles;
      let changed = false;
      for (const role of wantedRoles) {
        const entry = planCalibrationEntry(plan, role);
        if (!entry?.integer || entry.present) {
          continue;
        }
        const supplied = bands[role] && typeof bands[role] === 'object' ? bands[role] : {};
        const current = plan.calibrationInputs?.[role] || {};
        const nextScale = Object.prototype.hasOwnProperty.call(supplied, 'scale')
          ? supplied.scale
          : (options.scale !== undefined ? options.scale : current.scale);
        const nextOffset = Object.prototype.hasOwnProperty.call(supplied, 'offset')
          ? supplied.offset
          : (options.offset !== undefined ? options.offset : current.offset);
        if (nextScale !== undefined || nextOffset !== undefined) {
          plan.calibrationInputs[role] = {
            scale: nextScale === undefined ? '' : String(nextScale),
            offset: nextOffset === undefined ? '' : String(nextOffset),
          };
          changed = true;
        }
      }
      if (changed && plan.card?.isConnected) {
        renderPlanCalibrationNotice(plan);
      }
      syncPlanConfirm(plan);
      syncPlanAsk(plan);
      if (changed) {
        await persistConversationCards();
      }
      return probeSnapshot();
    },
    async computeDirect(request) {
      if (!bridge) {
        return {
          response: {
            ok: false,
            needs_input: true,
            reason: 'bridge_unavailable',
            message: '当前不在 Electron 窗口中。',
          },
          snapshot: probeSnapshot(),
        };
      }
      const response = await bridge.computeIndex(request || {});
      if (response?.ok) {
        // 任何成功开算都应让文件夹结果分组读到新文件。
        await refreshFolderListing();
      }
      return { response, snapshot: probeSnapshot() };
    },
    runCommand(command) {
      runCommand(command);
      return probeSnapshot();
    },
    canvasWheel(options = {}) {
      if (!viewport) {
        return probeSnapshot();
      }
      const rect = viewport.getBoundingClientRect();
      const offsetX = Number.isFinite(Number(options.x)) ? Number(options.x) : rect.width / 2;
      const offsetY = Number.isFinite(Number(options.y)) ? Number(options.y) : rect.height / 2;
      viewport.dispatchEvent(new WheelEvent('wheel', {
        deltaY: Number(options.deltaY) || 0,
        deltaMode: Number(options.deltaMode) || 0,
        clientX: rect.left + offsetX,
        clientY: rect.top + offsetY,
        bubbles: true,
        cancelable: true,
      }));
      return probeSnapshot();
    },
    canvasDrag(options = {}) {
      if (!viewport) {
        return probeSnapshot();
      }
      const rect = viewport.getBoundingClientRect();
      const startX = rect.left + (Number.isFinite(Number(options.startX))
        ? Number(options.startX) : rect.width / 2);
      const startY = rect.top + (Number.isFinite(Number(options.startY))
        ? Number(options.startY) : rect.height / 2);
      const dx = Number(options.dx) || 0;
      const dy = Number(options.dy) || 0;
      const pointerId = 41;
      const base = {
        pointerId,
        pointerType: 'mouse',
        isPrimary: true,
        bubbles: true,
        cancelable: true,
        clientX: startX,
        clientY: startY,
      };
      viewport.dispatchEvent(new PointerEvent('pointerdown', {
        ...base,
        button: 0,
        buttons: 1,
      }));
      viewport.dispatchEvent(new PointerEvent('pointermove', {
        ...base,
        button: 0,
        buttons: 1,
        clientX: startX + dx,
        clientY: startY + dy,
      }));
      viewport.dispatchEvent(new PointerEvent('pointerup', {
        ...base,
        button: 0,
        buttons: 0,
        clientX: startX + dx,
        clientY: startY + dy,
      }));
      return probeSnapshot();
    },
    swipeDrag(options = {}) {
      if (!viewport || !swipeDivider) {
        return probeSnapshot();
      }
      const rect = viewport.getBoundingClientRect();
      const ratio = Number.isFinite(Number(options.ratio)) ? Number(options.ratio) : 0.5;
      const startX = rect.left + rect.width * swipeRatio;
      const startY = rect.top + rect.height / 2;
      const targetX = rect.left + rect.width * clamp(ratio, 0, 1);
      const pointerId = 43;
      const base = {
        pointerId,
        pointerType: 'mouse',
        isPrimary: true,
        bubbles: true,
        cancelable: true,
        clientY: startY,
      };
      swipeDivider.dispatchEvent(new PointerEvent('pointerdown', {
        ...base,
        button: 0,
        buttons: 1,
        clientX: startX,
      }));
      swipeDivider.dispatchEvent(new PointerEvent('pointermove', {
        ...base,
        button: 0,
        buttons: 1,
        clientX: targetX,
      }));
      swipeDivider.dispatchEvent(new PointerEvent('pointerup', {
        ...base,
        button: 0,
        buttons: 0,
        clientX: targetX,
      }));
      return probeSnapshot();
    },
    canvasClick(buttonId) {
      document.getElementById(buttonId)?.click();
      return probeSnapshot();
    },
    canvasFit() {
      fitCanvas();
      return probeSnapshot();
    },
    canvasState() {
      return canvasView.getState();
    },
    showReview(state, index) {
      openedRaster = null;
      clearLiveResult();
      clearLiveConversation();
      body.classList.remove('has-opened-raster', 'has-open-failure');
      body.dataset.openState = '';
      body.dataset.openSourcePath = '';
      setIndexMode(index || 'ndvi');
      setState(STATES.includes(state) ? state : 'result', { updateUrl: false });
      return probeSnapshot();
    },
    async createTask(name) {
      const response = await createTaskThroughUi(name);
      return { response, snapshot: probeSnapshot() };
    },
    async createTaskInFolder(folderPath) {
      const response = await createTaskInFolderThroughUi(folderPath);
      return { response, snapshot: probeSnapshot() };
    },
    async openTask(taskRoot) {
      const response = await openTaskThroughUi(taskRoot);
      return { response, snapshot: probeSnapshot() };
    },
    async importFolder(folderPath) {
      const response = await importFolderThroughUi(folderPath);
      return { response, snapshot: probeSnapshot() };
    },
    async selectTask(taskId) {
      const response = await selectTaskById(taskId);
      return { response, snapshot: probeSnapshot() };
    },
    async newChat(title) {
      const response = await startNewConversation(title);
      return { response, snapshot: probeSnapshot() };
    },
    async listConversations() {
      if (!bridge || !currentTask) {
        return { response: { ok: false, conversations: [] }, snapshot: probeSnapshot() };
      }
      const response = await bridge.listConversations(currentTask.root);
      return { response, snapshot: probeSnapshot() };
    },
    async deleteConversation(conversationId, title, options = {}) {
      let targetId = conversationId;
      if (!targetId && title) {
        const list = taskConversations.get(currentTask?.task_id) || [];
        targetId = list.find((item) => item.title === title)?.conversation_id || '';
      }
      // 隐藏窗测试不弹系统确认框；用 options.confirm=false 验证取消分支。
      const original = window.confirm;
      window.confirm = () => options && options.confirm === false ? false : true;
      try {
        const response = await deleteConversationById(targetId, title);
        return { response, snapshot: probeSnapshot() };
      } finally {
        window.confirm = original;
      }
    },
    async deleteTask(taskId, options = {}) {
      const original = window.confirm;
      window.confirm = () => options && options.confirm === false ? false : true;
      try {
        const response = await deleteTaskById(taskId);
        return { response, snapshot: probeSnapshot() };
      } finally {
        window.confirm = original;
      }
    },
    async openConversation(conversationId) {
      const response = await openConversationById(conversationId);
      return { response, snapshot: probeSnapshot() };
    },
    async openFirstConversation() {
      const conversations = taskConversations.get(currentTask?.task_id) || [];
      const first = conversations[0];
      const response = first
        ? await openConversationById(first.conversation_id)
        : { ok: false, message: '当前任务还没有对话' };
      return { response, snapshot: probeSnapshot() };
    },
    // 测试用极小钩子：按标题找到任务列表里的对话，仍走 openConversationById，
    // 与点击 [data-conversation-id] 是同一函数；不改变产品行为。
    async openConversationByTitle(title) {
      const wanted = String(title || '').trim();
      const conversations = taskConversations.get(currentTask?.task_id) || [];
      const match = conversations.find((item) => String(item.title || '') === wanted);
      const response = match
        ? await openConversationById(match.conversation_id)
        : { ok: false, message: `找不到标题为「${wanted}」的对话` };
      return { response, snapshot: probeSnapshot() };
    },
    async listFolder() {
      const listing = await refreshFolderListing();
      return { listing, snapshot: probeSnapshot() };
    },
    async selectFolderFile(filePath) {
      const response = await selectFolderFile(filePath);
      return { response, snapshot: probeSnapshot() };
    },
    async folderClick(filePath) {
      const button = [...document.querySelectorAll('[data-folder-file]')]
        .find((node) => node.dataset.folderFile === filePath);
      if (!button) {
        return { ok: false, message: `找不到文件夹条目：${filePath}`, snapshot: probeSnapshot() };
      }
      button.click();
      // 点击处理是异步的；等到画布切到目标文件或最多 3 秒。
      for (let index = 0; index < 30; index += 1) {
        await new Promise((resolve) => setTimeout(resolve, 100));
        if (viewingRaster?.sourcePath === filePath) {
          break;
        }
      }
      return { ok: true, snapshot: probeSnapshot() };
    },
    // 只点击、不等待预览：用于断言点击后立刻切画布并显示加载动画。
    folderClickPending(filePath) {
      const button = [...document.querySelectorAll('[data-folder-file]')]
        .find((node) => node.dataset.folderFile === filePath);
      if (!button) {
        return { ok: false, message: `找不到文件夹条目：${filePath}`, snapshot: probeSnapshot() };
      }
      button.click();
      return { ok: true, snapshot: probeSnapshot() };
    },
    // 等文件夹点选预览收尾（成功、失败或被下一次点击取代）。
    async waitFolderIdle() {
      for (let index = 0; index < 200; index += 1) {
        if (!folderPreviewLoading) {
          break;
        }
        await new Promise((resolve) => setTimeout(resolve, 50));
      }
      return probeSnapshot();
    },
    toggleFolderCompare(filePath) {
      toggleFolderCompareSelection(filePath, !folderCompareSelectionHas(filePath));
      return probeSnapshot();
    },
    async enterFolderCompare() {
      const ok = await enterFolderCompare();
      return { ok, snapshot: probeSnapshot() };
    },
    async confirmFolderCompareGrid() {
      const ok = await confirmFolderCompareGrid();
      return { ok, snapshot: probeSnapshot() };
    },
    exitFolderCompare() {
      const ok = exitFolderCompare();
      return { ok, snapshot: probeSnapshot() };
    },
    toggleFolderCompareMode() {
      const ok = toggleFolderCompareMode();
      return { ok, snapshot: probeSnapshot() };
    },
    clearFolderCompareSelection() {
      clearFolderCompareSelection();
      return probeSnapshot();
    },
    setRightPane(mode) {
      setRightPaneMode(mode);
      return probeSnapshot();
    },
    async previewRaster(filePath) {
      if (!bridge) {
        return { ok: false, message: 'bridge_unavailable', snapshot: probeSnapshot() };
      }
      const response = await bridge.previewRaster(filePath);
      if (response?.ok) {
        renderPreviewRaster(response);
      }
      return { response, snapshot: probeSnapshot() };
    },
    async listWorkspace() {
      if (!bridge) {
        return { ok: false, message: 'bridge_unavailable', snapshot: probeSnapshot() };
      }
      const listing = await bridge.listWorkspace({ workspaceRoot });
      if (listing?.ok) {
        workspaceRoot = listing.workspace_root || workspaceRoot;
        tasks = Array.isArray(listing.tasks) ? listing.tasks : [];
        workspaceLoaded = true;
        renderTaskList();
      }
      return { listing, snapshot: probeSnapshot() };
    },
    async workspaceInfo() {
      if (!bridge) {
        return { ok: false, message: 'bridge_unavailable', snapshot: probeSnapshot() };
      }
      const info = await bridge.getWorkspaceRoot();
      const listing = await bridge.listWorkspace({ workspaceRoot: info?.workspace_root });
      return { info, listing, snapshot: probeSnapshot() };
    },
    snapshot: probeSnapshot,
  };

  // ---------- 作曲框：始终可用 ----------
  document.getElementById('sendBtn')?.addEventListener('click', () => {
    liveActionPromise = sendComposer();
  });
  composerInput?.addEventListener('keydown', (event) => {
    if (event.key === 'Escape' && mentionMenu && !mentionMenu.hidden) {
      event.preventDefault();
      closeMentionMenu();
      return;
    }
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault();
      liveActionPromise = sendComposer();
    }
  });
  composerInput?.addEventListener('input', () => {
    syncSendAvailability();
    handleComposerInput();
  });

  mentionMenu?.addEventListener('click', (event) => {
    const item = event.target.closest('[data-mention-path]');
    if (!item) {
      return;
    }
    addMention(item.dataset.mentionPath);
    const marker = mentionQueryFromInput();
    removeMentionTokenFromInput(marker);
    composerInput?.focus();
  });

  mentionChips?.addEventListener('click', (event) => {
    const remove = event.target.closest('[data-mention-remove]');
    if (!remove) {
      return;
    }
    removeMention(remove.dataset.mentionRemove);
  });

  // ---------- 拖放：把绝对路径交给主进程，走与菜单相同的打开路径 ----------
  window.addEventListener('dragover', (event) => {
    event.preventDefault();
  });
  window.addEventListener('drop', (event) => {
    event.preventDefault();
    const file = event.dataTransfer?.files?.[0];
    if (!file) {
      return;
    }
    if (!requireBridge('打开拖入的影像')) {
      return;
    }
    const absolutePath = bridge.getPathForFile(file);
    if (!absolutePath) {
      showOpenFailure('无法读取拖入文件的绝对路径', file.name);
      return;
    }
    bridge.openRaster(absolutePath).catch((error) => {
      showOpenFailure(error?.message || '打开拖入的影像失败', absolutePath);
    });
  });

  // ---------- 弹窗 ----------
  document.getElementById('aboutClose')?.addEventListener('click', closeAbout);
  aboutModal?.addEventListener('click', (event) => {
    if (event.target === aboutModal) {
      closeAbout();
    }
  });
  document.getElementById('modelClose')?.addEventListener('click', closeModelConfig);
  document.getElementById('modelCancel')?.addEventListener('click', closeModelConfig);
  modelForm?.addEventListener('submit', (event) => {
    event.preventDefault();
    saveModelConfigFromForm();
  });
  modelModal?.addEventListener('click', (event) => {
    if (event.target === modelModal) {
      closeModelConfig();
    }
  });
  taskModalClose?.addEventListener('click', closeTaskModal);
  taskCancel?.addEventListener('click', closeTaskModal);
  taskForm?.addEventListener('submit', submitTaskForm);
  taskModal?.addEventListener('click', (event) => {
    if (event.target === taskModal) {
      closeTaskModal();
    }
  });

  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape') {
      closeMenus();
      closeAbout();
      closeModelConfig();
      closeTaskModal();
    }
    // 产品窗不再用 Ctrl/Cmd+1..6 切换评审状态；评审态只从启动参数和 URL query/hash 进入。
  });

  window.addEventListener('hashchange', () => {
    const rawHash = window.location.hash.replace(/^#/, '');
    const hashState = rawHash.startsWith('state=')
      ? new URLSearchParams(rawHash).get('state')
      : rawHash;
    if (STATES.includes(hashState)) {
      setState(hashState, { updateUrl: false });
    }
  });

  // ---------- sidecar 状态 ----------
  if (bridge) {
    bridge
      .getInfo()
      .then((info) => {
        applyModelSummary(info?.model);
      })
      .catch(() => {
        // 读不到模型摘要时保持“未配置模型”，不冒充已可对话。
        applyModelSummary({ configured: false, apiKeyConfigured: false });
      });
    bridge
      .getSidecarStatus()
      .then((status) => renderSidecar(status))
      .catch(() => {
        renderSidecar({
          state: 'failed',
          ok: false,
          detail: '无法读取本地计算服务状态，界面继续以静态预览运行',
        });
      });
    bridge.onSidecarStatus?.((status) => renderSidecar(status));
    // 菜单对话框、拖放和隐藏窗测试钩子都经主进程广播同一条打开结果。
    bridge.onSceneOpened?.((payload) => renderOpenedRaster(payload));
    bridge.onSceneOpenFailed?.((payload) => {
      showOpenFailure(payload?.message, payload?.sourcePath);
    });
    bridge.onSceneCleared?.((payload) => {
      // 主进程已清掉上一个任务的开算来源；任务未变的事件不误清当前画布。
      if (payload?.taskId && taskIdOf(currentTask) === payload.taskId) {
        return;
      }
      clearTaskCanvas();
    });
    initWorkspace();
  } else {
    renderSidecar({
      state: 'unavailable',
      ok: false,
      detail: '浏览器静态预览：未启动 Electron sidecar',
    });
  }
})();
