'use strict';

/**
 * 在真实隐藏 Electron 窗口里测量默认布局。
 *
 * 由 test/layout.test.js 通过 src/launch.js 拉起；窗口固定 1480×900、show: false，
 * 不向 DISPLAY 发送鼠标或键盘事件。每个场景输出一行 LAYOUT_RESULT，供测试断言。
 * 设置 RS_AGENT_LAYOUT_CAPTURE_DIR 时同时写截图，便于人工对照官方 03b。
 */

const fs = require('node:fs');
const path = require('node:path');
const { app, BrowserWindow } = require('electron');

const RENDERER = path.join(__dirname, '..', 'renderer', 'index.html');
const CAPTURE_DIR = process.env.RS_AGENT_LAYOUT_CAPTURE_DIR || '';

function waitForFrames(win) {
  return win.webContents.executeJavaScript(
    'new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)))',
  );
}

async function measure(win, scenario) {
  const index = scenario.index;
  return win.webContents.executeJavaScript(`(() => {
    const index = ${JSON.stringify(index)};
    const rect = (node) => {
      const box = node.getBoundingClientRect();
      return {
        top: box.top,
        bottom: box.bottom,
        left: box.left,
        right: box.right,
        width: box.width,
        height: box.height,
      };
    };
    const scroll = document.getElementById('chatScroll');
    const viewport = rect(scroll);
    const bubble = rect(document.querySelector(
      '.turn[data-states="userturn"][data-index="' + index + '"] .bubble',
    ));
    const plan = rect(document.querySelector(
      '.turn[data-states="planlike"][data-index="' + index + '"] .plan',
    ));
    const panel = rect(document.querySelector(
      '.turn[data-states="planlike"][data-index="' + index + '"] .band-panel',
    ));
    const selectIds = index === 'ndwi'
      ? ['bandGreen', 'bandNirNdwi']
      : ['bandRed', 'bandNir'];
    const bands = selectIds.map((id) => rect(document.getElementById(id)));
    const composerBlock = rect(document.querySelector('.composer-block'));
    const composer = rect(document.querySelector('.composer'));
    const intersectHeight = Math.max(
      0,
      Math.min(bubble.bottom, viewport.bottom) - Math.max(bubble.top, viewport.top),
    );
    const bandTop = Math.min(...bands.map((box) => box.top));
    const bandBottom = Math.max(...bands.map((box) => box.bottom));
    const overlap = bandBottom > composerBlock.top;
    const clipped = bands.some(
      (box) => box.top < viewport.top || box.bottom > viewport.bottom,
    );
    const bubbleInViewport = bubble.top >= viewport.top
      && bubble.bottom <= viewport.bottom
      && intersectHeight > 0;
    const currentThread = document.querySelector('.thread-list .thread-btn.is-current');
    return {
      name: ${JSON.stringify(scenario.name)},
      index,
      innerWidth: window.innerWidth,
      innerHeight: window.innerHeight,
      scrollTop: scroll.scrollTop,
      scrollHeight: scroll.scrollHeight,
      clientHeight: scroll.clientHeight,
      viewport,
      bubble,
      bubbleInViewport,
      intersectHeight,
      plan,
      panel,
      bands,
      bandIds: selectIds,
      bandTop,
      bandBottom,
      composerBlock,
      composer,
      composerTop: composerBlock.top,
      overlap,
      clipped,
      panelAboveComposer: panel.bottom <= composerBlock.top,
      panelInViewport: panel.top >= viewport.top && panel.bottom <= viewport.bottom,
      homeTitle: document.getElementById('homeTitle').textContent,
      threadName: currentThread?.querySelector('.thread-name')?.textContent ?? null,
      threadIsCurrent: Boolean(currentThread),
    };
  })()`);
}

async function sidebarLabels(win) {
  return win.webContents.executeJavaScript(`(() => {
    const read = () => {
      const current = document.querySelector('.thread-list .thread-btn.is-current');
      return {
        title: document.getElementById('homeTitle').textContent,
        thread: current?.querySelector('.thread-name')?.textContent ?? null,
        isCurrent: Boolean(current),
      };
    };
    const water = document.querySelector('[data-command="intent-water"]');
    const vegetation = document.querySelector('[data-command="intent-vegetation"]');
    water.click();
    const afterWater = read();
    vegetation.click();
    const afterVegetation = read();
    return { afterWater, afterVegetation };
  })()`);
}

async function capture(win, name) {
  if (!CAPTURE_DIR) {
    return null;
  }
  fs.mkdirSync(CAPTURE_DIR, { recursive: true });
  const image = await win.webContents.capturePage();
  const file = path.join(CAPTURE_DIR, `${name}.png`);
  fs.writeFileSync(file, image.toPNG());
  return file;
}

async function main() {
  const win = new BrowserWindow({
    width: 1480,
    height: 900,
    minWidth: 1180,
    minHeight: 700,
    show: false,
    frame: false,
    backgroundColor: '#E5DFD3',
    title: 'rs-agent',
    webPreferences: {
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      spellcheck: false,
    },
  });

  const scenarios = [
    { name: 'plan', state: 'plan', index: 'ndvi' },
    { name: 'plan-bands-ndvi', state: 'plan-bands', index: 'ndvi' },
    { name: 'plan-bands-ndwi', state: 'plan-bands', index: 'ndwi' },
  ];

  for (const scenario of scenarios) {
    await win.loadFile(RENDERER, {
      query: { state: scenario.state, index: scenario.index },
    });
    await waitForFrames(win);
    const result = await measure(win, scenario);
    const file = await capture(win, scenario.name);
    console.log(`LAYOUT_RESULT ${JSON.stringify({ ...result, screenshot: file })}`);
  }

  // 侧栏当前会话名称必须随 NDVI / NDWI 切换，而不是写死。
  await win.loadFile(RENDERER, { query: { state: 'plan', index: 'ndvi' } });
  await waitForFrames(win);
  const labels = await sidebarLabels(win);
  console.log(`SIDEBAR_RESULT ${JSON.stringify(labels)}`);

  console.log('LAYOUT_DONE');
  win.destroy();
  app.quit();
}

app.whenReady().then(main).catch((error) => {
  console.error(`LAYOUT_ERROR ${error?.stack ?? error}`);
  app.exit(1);
});
