'use strict';

(() => {
  const bridge = window.rsAgent || null;
  const body = document.body;
  const inspect = document.getElementById('inspect');
  const resizer = document.getElementById('resizer');
  const toastEl = document.getElementById('toast');
  const composerInput = document.getElementById('composerInput');
  const statusZoom = document.getElementById('statusZoom');
  const scenePlan = document.getElementById('scenePlan');
  const sceneResult = document.getElementById('sceneResult');
  const sidecarText = document.getElementById('sidecarText');
  const sidecarDot = document.getElementById('sidecarDot');
  const sidecarFoot = document.getElementById('sidecarFoot');
  const modelPill = document.getElementById('modelPill');
  const modelPillText = document.getElementById('modelPillText');
  const aboutModal = document.getElementById('aboutModal');
  const aboutSidecar = document.getElementById('aboutSidecar');
  const aboutState = document.getElementById('aboutState');
  const aboutEnv = document.getElementById('aboutEnv');

  let currentState = 'plan';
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
    if (queryState === 'plan' || queryState === 'result') {
      return queryState;
    }
    const hashState = window.location.hash.replace(/^#/, '');
    if (hashState === 'plan' || hashState === 'result') {
      return hashState;
    }
    return 'plan';
  }

  function setState(next, options = {}) {
    currentState = next === 'result' ? 'result' : 'plan';
    body.classList.toggle('state-plan', currentState === 'plan');
    body.classList.toggle('state-result', currentState === 'result');

    document.querySelectorAll('[data-check]').forEach((node) => {
      node.textContent = node.dataset.check === currentState ? '✓' : '';
    });
    aboutState.textContent = currentState === 'plan' ? '开算前方案' : '算完结果';

    if (options.updateUrl !== false) {
      try {
        const url = new URL(window.location.href);
        url.searchParams.set('state', currentState);
        url.hash = '';
        window.history.replaceState({ state: currentState }, '', url);
      } catch {
        // file:// 下个别环境不允许 replaceState，忽略即可。
      }
    }
    if (options.announce) {
      showToast(currentState === 'result' ? '已切换到算完结果' : '已切换到开算前方案');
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

  function setSidecarDot(mode) {
    if (!sidecarDot) {
      return;
    }
    sidecarDot.classList.toggle('warn', mode === 'warn');
    sidecarDot.classList.toggle('bad', mode === 'bad');
  }

  function renderSidecar(status) {
    sidecarStatus = status || null;
    const ready = Boolean(status?.ok);
    const starting = status?.state === 'starting' || status?.state === 'idle';
    const failed = status?.state === 'failed' || status?.state === 'stopped';
    const detail = status?.detail || '本地计算服务状态未知';

    if (ready) {
      sidecarText.textContent = '模型已就绪 · 本地计算';
      modelPillText.textContent = '模型已就绪';
      setSidecarDot('ok');
    } else if (starting) {
      sidecarText.textContent = '本地计算连接中 · 静态预览';
      modelPillText.textContent = '连接本地计算…';
      setSidecarDot('warn');
    } else {
      sidecarText.textContent = '本地计算未就绪 · 静态预览';
      modelPillText.textContent = '模型未就绪';
      setSidecarDot(failed ? 'bad' : 'warn');
    }

    sidecarFoot.title = detail;
    modelPill.title = detail;
    if (aboutSidecar) {
      aboutSidecar.textContent = `${ready ? '已连接' : starting ? '启动中' : '未就绪'} — ${detail}`;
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
    statusZoom.textContent = `缩放 ${zoom}%`;
    const planMeta = document.querySelector('[data-meta="plan"]');
    const resultMeta = document.querySelector('[data-meta="result"]');
    if (planMeta) {
      planMeta.textContent = `快视图 ${zoom}% · 10 m`;
    }
    if (resultMeta) {
      resultMeta.textContent = `快视图 ${zoom}% · 10 m · 显示拉伸不影响数据值`;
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
    aboutState.textContent = currentState === 'plan' ? '开算前方案' : '算完结果';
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

  function runCommand(command) {
    switch (command) {
      case 'state-plan':
        setState('plan', { announce: true });
        break;
      case 'state-result':
        setState('result', { announce: true });
        break;
      case 'run-ndvi':
        setState('result', { announce: true });
        showToast('已按 NDVI 展示算完结果；本步为示意数据，尚未执行真实计算');
        break;
      case 'show-layer':
        setState('result');
        showToast('NDVI 结果层已显示在核对画布');
        break;
      case 'compare-source':
        document.getElementById('compareBtn')?.classList.add('active');
        showToast('对比视图将在接入真实图层后启用；当前仍展示 NDVI 示意结果');
        break;
      case 'make-report':
        showToast('本步只展示结果卡片，报告生成将在接入真实计算后启用');
        break;
      case 'index-savi':
      case 'index-evi':
      case 'index-ndvi':
        showToast('指数方案为静态占位，本步不执行真实计算');
        break;
      case 'adjust-bands':
        showToast('波段调整将在接入真实影像后启用');
        break;
      case 'mention':
        composerInput.focus();
        if (!composerInput.value) {
          composerInput.value = '@';
        }
        break;
      case 'new-chat':
        showToast('新建对话将在接入会话存储后启用');
        break;
      case 'open-image':
        showToast('本步为静态示意，不读取真实影像');
        break;
      case 'reset-width':
        document.documentElement.style.removeProperty('--inspect-width');
        try {
          window.localStorage.removeItem('rs-agent.inspect-width');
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
    showToast('本步为静态壳，消息未发送；可用「按 NDVI 开算」查看算完状态');
  }

  // ---------- 初始化状态 ----------
  setState(readInitialState(), { updateUrl: false });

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
  document.getElementById('compareBtn')?.addEventListener('click', (event) => {
    event.currentTarget.classList.toggle('active');
    showToast('对比视图将在接入真实图层后启用');
  });
  document.getElementById('splitBtn')?.addEventListener('click', (event) => {
    event.currentTarget.classList.toggle('active');
    showToast('分屏视图将在接入真实图层后启用');
  });

  document.querySelectorAll('.ly[data-layer]').forEach((layer) => {
    layer.addEventListener('click', () => {
      const name = layer.dataset.layer === 'ndvi' ? 'NDVI 结果层' : '来源影像';
      showToast(`已选中的是${name}；本步保持当前示意预览`);
    });
  });

  // ---------- 核对画布宽度拖曳 ----------
  try {
    const savedWidth = Number(window.localStorage.getItem('rs-agent.inspect-width'));
    if (Number.isFinite(savedWidth) && savedWidth >= 380 && savedWidth <= 760) {
      document.documentElement.style.setProperty('--inspect-width', `${savedWidth}px`);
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
    document.documentElement.style.setProperty('--inspect-width', `${Math.round(next)}px`);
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
      window.localStorage.setItem('rs-agent.inspect-width', String(width));
    } catch {
      // 忽略不可用的本地存储。
    }
  }

  resizer?.addEventListener('pointerup', endResize);
  resizer?.addEventListener('pointercancel', endResize);

  // ---------- 作曲框 ----------
  document.getElementById('sendBtn')?.addEventListener('click', sendComposer);
  composerInput?.addEventListener('keydown', (event) => {
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault();
      sendComposer();
    }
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
    if ((event.ctrlKey || event.metaKey) && event.key === '1') {
      event.preventDefault();
      setState('plan', { announce: true });
    }
    if ((event.ctrlKey || event.metaKey) && event.key === '2') {
      event.preventDefault();
      setState('result', { announce: true });
    }
  });

  window.addEventListener('hashchange', () => {
    const hashState = window.location.hash.replace(/^#/, '');
    if (hashState === 'plan' || hashState === 'result') {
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
