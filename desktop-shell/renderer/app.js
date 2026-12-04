'use strict';

(() => {
  const bridge = window.rsAgent || null;
  const stateApi = window.rsAgentStates;
  const STATES = stateApi.STATES;
  const LABELS = stateApi.LABELS;

  const body = document.body;
  const inspect = document.getElementById('inspect');
  const resizer = document.getElementById('resizer');
  const viewport = document.getElementById('viewport');
  const toastEl = document.getElementById('toast');
  const composerInput = document.getElementById('composerInput');
  const homeTitle = document.getElementById('homeTitle');
  const statusbar = document.getElementById('statusbar');
  const zoomLabel = document.getElementById('zoomLabel');
  const scenePlan = document.getElementById('scenePlan');
  const sceneResult = document.getElementById('sceneResult');
  const splitBtn = document.getElementById('splitBtn');
  const compareBtn = document.getElementById('compareBtn');
  const aboutModal = document.getElementById('aboutModal');
  const aboutSidecar = document.getElementById('aboutSidecar');
  const aboutState = document.getElementById('aboutState');
  const aboutEnv = document.getElementById('aboutEnv');
  const chatScroll = document.getElementById('chatScroll');

  let currentState = stateApi.DEFAULT_STATE;
  // NDVI / NDWI 共用 plan / plan-bands 状态，用指数模式决定展示哪张方案卡。
  let indexMode = 'ndvi';
  let zoom = 100;
  let toastTimer = null;
  let sidecarStatus = null;
  let dragStart = null;

  function clamp(value, min, max) {
    return Math.min(max, Math.max(min, value));
  }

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

  function matchesState(node) {
    return stateApi.stateMatches(node.dataset.states, currentState);
  }

  function matchesIndex(node) {
    return !node.dataset.index || node.dataset.index === indexMode;
  }

  function applyStateVisibility() {
    document.querySelectorAll('[data-states], [data-index]').forEach((node) => {
      const stateOk = !node.dataset.states || matchesState(node);
      node.hidden = !stateOk || !matchesIndex(node);
    });
  }

  function revealPlanBands() {
    if (currentState !== 'plan-bands' || !chatScroll) {
      return;
    }
    // 默认窗口 1480×900 下方案卡整体高于对话区，滚到底才能完整露出波段行。
    requestAnimationFrame(() => {
      chatScroll.scrollTop = chatScroll.scrollHeight;
    });
  }

  function setIndexMode(next, options = {}) {
    indexMode = next === 'ndwi' ? 'ndwi' : 'ndvi';
    applyStateVisibility();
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
    currentState = stateApi.normalizeState(next);
    for (const state of STATES) {
      body.classList.toggle(`state-${state}`, state === currentState);
    }

    applyStateVisibility();

    const isScene = currentState !== 'empty';
    const isCompare = currentState === 'compare';
    homeTitle.textContent = isScene
      ? indexMode === 'ndwi' ? '长春水体情况' : '长春植被情况'
      : '新对话';
    composerInput.placeholder = isScene
      ? composerInput.dataset.scenePlaceholder
      : '也可以先问我能做什么';
    aboutState.textContent = LABELS[currentState];
    viewport.classList.toggle('is-split', isCompare);
    splitBtn.textContent = isCompare ? '退出分屏' : '分屏';
    splitBtn.setAttribute('aria-pressed', String(isCompare));
    compareBtn.setAttribute('aria-pressed', String(isCompare));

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
    revealPlanBands();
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
  }

  function setZoom(value) {
    zoom = clamp(Math.round(value), 50, 200);
    const scale = zoom / 100;
    for (const image of [scenePlan, sceneResult]) {
      if (image) {
        image.style.transform = `scale(${scale})`;
      }
    }
    if (zoomLabel) {
      zoomLabel.textContent = String(zoom);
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

  function loadSampleScene(message) {
    if (currentState === 'empty' || currentState === 'nomodel') {
      setState('plan');
    }
    showToast(message || '已载入示意影像 S2L2A_20260918_Changchun.tif；真实文件解析将在接入后启用');
  }

  function runCommand(command) {
    switch (command) {
      case 'run-ndvi':
        if (indexMode === 'ndwi') {
          showToast('NDWI 计算尚未接入；当前停留在 NDWI 方案，未生成结果');
          break;
        }
        setState('result', { announce: true });
        showToast('已按 NDVI 展示算完结果；本步为示意数据，尚未执行真实计算');
        break;
      case 'run-ndwi':
        // 不进入 NDVI 结果态，也不伪造 NDWI 统计。
        showToast('NDWI 计算尚未接入；当前停留在 NDWI 方案，未生成结果');
        break;
      case 'adjust-bands':
        setState('plan-bands', { announce: true });
        break;
      case 'compare-source':
      case 'compare':
        setState('compare', { announce: true });
        break;
      case 'make-report':
        showToast('本步只在对话里说明结果，报告生成将在接入真实计算后启用');
        break;
      case 'select-layer':
        if (currentState === 'result' || currentState === 'compare') {
          setState('result');
          showToast('已回到 NDVI 结果图层');
        } else {
          showToast('已选中的是来源影像；本步保持当前示意预览');
        }
        break;
      case 'intent-vegetation':
        setIndexMode('ndvi');
        setState('plan', { announce: false });
        showToast('已切换到 NDVI 植被方案');
        break;
      case 'intent-water':
        setIndexMode('ndwi');
        setState('plan', { announce: false });
        showToast('已切换到 NDWI 水体方案');
        break;
      case 'mention':
        composerInput.focus();
        if (!composerInput.value) {
          composerInput.value = '@';
        }
        break;
      case 'new-chat':
        composerInput.value = '';
        setState('empty', { announce: true });
        break;
      case 'open-image':
        loadSampleScene('已载入示意影像 S2L2A_20260918_Changchun.tif；真实文件解析将在接入后启用');
        break;
      case 'fit':
        setZoom(100);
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
      case 'about':
      case 'about-sidecar':
        openAbout();
        break;
      case 'quit':
        if (requireBridge('退出应用')) {
          bridge.quit();
        }
        break;
      case 'placeholder':
      default:
        showToast('该菜单项为静态占位，本步不执行操作');
        break;
    }
  }

  function sendComposer() {
    const value = composerInput.value.trim();
    if (!value) {
      showToast('先输入要询问的内容');
      composerInput.focus();
      return;
    }
    composerInput.value = '';
    if (currentState === 'empty') {
      setState('plan', { announce: false });
      showToast('已先给出方案；本步为静态壳，确认后再接真实计算');
    } else {
      showToast('本步为静态壳，消息未发送；可用「按 NDVI 开算」查看结果状态');
    }
  }

  // ---------- 初始化状态 ----------
  indexMode = readInitialIndex();
  setState(readInitialState(), { updateUrl: false });
  setZoom(100);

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
      runCommand(node.dataset.command);
    });
  });

  // ---------- 工具栏 / 画布 ----------
  document.getElementById('zoomOut')?.addEventListener('click', () => setZoom(zoom - 10));
  document.getElementById('zoomIn')?.addEventListener('click', () => setZoom(zoom + 10));
  document.getElementById('fitBtn')?.addEventListener('click', () => {
    setZoom(100);
    showToast('已适应画布');
  });
  compareBtn?.addEventListener('click', () => {
    if (currentState === 'result' || currentState === 'compare') {
      setState(currentState === 'compare' ? 'result' : 'compare');
    } else {
      showToast('开算之后可以在这里与来源影像对比');
    }
  });
  splitBtn?.addEventListener('click', () => {
    if (currentState === 'result' || currentState === 'compare') {
      setState(currentState === 'compare' ? 'result' : 'compare');
      showToast(currentState === 'compare' ? '已进入分屏核对' : '已退出分屏');
    } else {
      showToast('开算之后可以分屏核对来源与结果');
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

  // ---------- 作曲框：始终可用 ----------
  document.getElementById('sendBtn')?.addEventListener('click', sendComposer);
  composerInput?.addEventListener('keydown', (event) => {
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault();
      sendComposer();
    }
  });

  // ---------- 拖放：暂以长春示意静帧代替真实文件解析 ----------
  window.addEventListener('dragover', (event) => {
    event.preventDefault();
  });
  window.addEventListener('drop', (event) => {
    event.preventDefault();
    const files = event.dataTransfer?.files;
    const name = files && files.length ? files[0].name : '';
    loadSampleScene(
      name
        ? `已收到 ${name}；本步先载入长春示意影像，真实文件解析将在接入后启用`
        : '已载入示意影像 S2L2A_20260918_Changchun.tif',
    );
  });

  // ---------- 弹窗 ----------
  document.getElementById('aboutClose')?.addEventListener('click', closeAbout);
  aboutModal?.addEventListener('click', (event) => {
    if (event.target === aboutModal) {
      closeAbout();
    }
  });

  document.addEventListener('keydown', (event) => {
    if (event.key === 'Escape') {
      closeMenus();
      closeAbout();
    }
    // 评审用快捷键，不在产品界面显示切换栏。
    if ((event.ctrlKey || event.metaKey) && /^[1-6]$/.test(event.key)) {
      event.preventDefault();
      const index = Number(event.key) - 1;
      setState(STATES[index], { announce: true });
    }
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
  } else {
    renderSidecar({
      state: 'unavailable',
      ok: false,
      detail: '浏览器静态预览：未启动 Electron sidecar',
    });
  }
})();
