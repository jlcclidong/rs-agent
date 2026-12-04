'use strict';

/**
 * 默认布局在真实隐藏 Electron 窗口中的实量测试。
 *
 * 这里不 grep 源码、也不模拟滚动：通过 src/launch.js 的同一套无沙箱降级参数
 * 拉起 test/layout-probe.js，在 1480×900、show: false 的窗口里读取元素矩形。
 */

const test = require('node:test');
const assert = require('node:assert/strict');
const path = require('node:path');
const { launch } = require('../src/launch');

const PROBE = path.join(__dirname, 'layout-probe.js');

function captureSink() {
  let text = '';
  return {
    write(chunk) {
      text += String(chunk);
      return true;
    },
    text() {
      return text;
    },
  };
}

function parseResults(output, prefix) {
  return output
    .split(/\r?\n/)
    .filter((line) => line.startsWith(`${prefix} `))
    .map((line) => JSON.parse(line.slice(prefix.length + 1)));
}

test('1480×900 隐藏窗口实量：气泡与两行波段同时可见，且不靠滚动', { timeout: 120000 }, async () => {
  const sink = captureSink();
  const env = { ...process.env };
  if (process.env.RS_AGENT_LAYOUT_CAPTURE_DIR) {
    env.RS_AGENT_LAYOUT_CAPTURE_DIR = process.env.RS_AGENT_LAYOUT_CAPTURE_DIR;
  }

  const code = await launch({
    appPath: PROBE,
    userArgs: [],
    env,
    stdout: sink,
    stderr: sink,
    forwardSignals: false,
    logger: { info() {}, warn() {}, error() {} },
  });
  const output = sink.text();
  assert.equal(code, 0, `Electron 实量进程失败：\n${output}`);
  assert.match(output, /LAYOUT_DONE/, `实量进程未正常完成：\n${output}`);

  const results = parseResults(output, 'LAYOUT_RESULT');
  assert.equal(results.length, 3, '应测量 plan、NDVI plan-bands、NDWI plan-bands 三个场景');
  const byName = Object.fromEntries(results.map((result) => [result.name, result]));

  for (const result of results) {
    assert.equal(result.innerWidth, 1480, `${result.name} 窗口内容宽度必须是 1480`);
    assert.equal(result.innerHeight, 900, `${result.name} 窗口内容高度必须是 900`);
  }

  const plan = byName.plan;
  assert.ok(plan, '缺少 plan 场景');
  assert.equal(plan.bubbleInViewport, true, 'plan 态用户气泡应完整可见');

  for (const [name, index] of [
    ['plan-bands-ndvi', 'ndvi'],
    ['plan-bands-ndwi', 'ndwi'],
  ]) {
    const result = byName[name];
    assert.ok(result, `缺少 ${name} 场景`);
    assert.equal(result.index, index);

    // 不滚动：展开后 scrollTop 必须保持 0，不能再用滚到底把气泡藏起来。
    assert.ok(result.scrollTop < 1, `${name} 的 scrollTop 应为 0，实际 ${result.scrollTop}`);
    assert.ok(
      result.scrollHeight <= result.clientHeight + 1,
      `${name} 内容不应继续溢出对话区：${result.scrollHeight} > ${result.clientHeight}`,
    );

    // 用户气泡完整落在对话区视口内，而不是只露出一条边。
    assert.ok(result.intersectHeight > 0, `${name} 气泡与对话区没有相交`);
    assert.ok(
      result.intersectHeight >= result.bubble.height - 0.5,
      `${name} 气泡未完整露出：intersectHeight=${result.intersectHeight}, height=${result.bubble.height}`,
    );
    assert.equal(result.bubbleInViewport, true, `${name} 气泡应完整位于对话区视口内`);
    assert.ok(
      result.bubble.top >= result.viewport.top - 0.5,
      `${name} 气泡顶边低于对话区顶边：${result.bubble.top} < ${result.viewport.top}`,
    );
    assert.ok(
      result.bubble.bottom <= result.viewport.bottom + 0.5,
      `${name} 气泡底边超出对话区底边：${result.bubble.bottom} > ${result.viewport.bottom}`,
    );

    // 两行波段都必须在作曲框上方，且没有被对话区裁切。
    assert.equal(result.bands.length, 2, `${name} 应测量两行波段`);
    assert.deepEqual(result.bandIds,
      index === 'ndwi' ? ['bandGreen', 'bandNirNdwi'] : ['bandRed', 'bandNir']);
    assert.ok(result.bandBottom < result.composerTop,
      `${name} 波段底边未在作曲框上方：${result.bandBottom} >= ${result.composerTop}`);
    assert.equal(result.overlap, false, `${name} 波段与作曲框重叠`);
    assert.equal(result.clipped, false, `${name} 波段被对话区裁切`);
    assert.equal(result.panelAboveComposer, true, `${name} 调整波段面板底边超出作曲框顶边`);
    assert.equal(result.panelInViewport, true, `${name} 调整波段面板未完整位于对话区内`);

    // 侧栏当前会话名与主标题、指数一致。
    assert.equal(result.homeTitle, index === 'ndwi' ? '长春水体情况' : '长春植被情况');
    assert.equal(result.threadName, index === 'ndwi' ? '长春水体情况' : '长春植被情况');
    assert.equal(result.threadIsCurrent, true, `${name} 当前会话必须保持 is-current`);

    // 便于人工核对实量值。
    console.log(
      `[layout] ${name} 气泡 ${JSON.stringify(result.bubble)} 对话区 ${JSON.stringify(result.viewport)} `
      + `intersectHeight=${result.intersectHeight} 波段底边=${result.bandBottom} `
      + `作曲框顶边=${result.composerTop} overlap=${result.overlap} clipped=${result.clipped} `
      + `scrollTop=${result.scrollTop}`,
    );
  }

  const sidebar = parseResults(output, 'SIDEBAR_RESULT')[0];
  assert.ok(sidebar, '缺少侧栏名称切换结果');
  assert.deepEqual(sidebar.afterWater, {
    title: '长春水体情况',
    thread: '长春水体情况',
    isCurrent: true,
  });
  assert.deepEqual(sidebar.afterVegetation, {
    title: '长春植被情况',
    thread: '长春植被情况',
    isCurrent: true,
  });
});
