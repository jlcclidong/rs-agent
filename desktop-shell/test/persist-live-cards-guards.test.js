'use strict';

/**
 * 对话卡片落盘与活结果缓存的纯逻辑回归。
 *
 * 不开隐藏窗，直接 require renderer/persist-cards-generation.js，覆盖：
 * 1. 直接落盘后，迟到的 250ms 快照必须作废；
 * 2. hydrate 只允许写目标对话；
 * 3. 切回对话时恢复自己的 liveResult，并重新挂回对应的 plan。
 */

const test = require('node:test');
const assert = require('node:assert/strict');
const {
  conversationStillCurrent,
  createPersistCardsState,
  snapshotLiveResult,
  reattachLiveResult,
} = require('../renderer/persist-cards-generation');

test('直接落盘后迟到的定时快照不得再写盘', () => {
  const state = createPersistCardsState();
  const writes = [];

  // schedule 先拍旧卡，并记下当时的代数。
  const staleToken = state.current();
  const oldCards = [{ type: 'result', outputPath: '/results/old.tif', sourcePreviewPath: '' }];
  const fireStaleTimer = () => {
    if (state.isStale(staleToken)) {
      return;
    }
    writes.push(oldCards);
  };

  // 直接 persist 新卡（带来源快照）会前进代数。
  state.invalidate();

  // 模拟 250ms 定时器迟到触发：旧快照必须被丢弃。
  fireStaleTimer();
  assert.deepEqual(writes, [], '旧快照不得覆盖刚落盘的结果卡');

  // 新的 schedule 重新拍快照后可以正常写盘。
  const freshToken = state.current();
  const newCards = [{ type: 'result', outputPath: '/results/new.tif', sourcePreviewPath: '/preview/source.png' }];
  const fireFreshTimer = () => {
    if (state.isStale(freshToken)) {
      return;
    }
    writes.push(newCards);
  };
  fireFreshTimer();
  assert.deepEqual(writes, [newCards]);
});

test('hydrate 只认当前对话 id，切走后立即失效', () => {
  const conversationA = { conversation_id: 'conversation-a' };
  const conversationB = { conversation_id: 'conversation-b' };

  assert.equal(conversationStillCurrent('', conversationA), false, '空目标不能写入');
  assert.equal(conversationStillCurrent('conversation-a', conversationA), true);
  assert.equal(conversationStillCurrent('conversation-a', conversationB), false);
  assert.equal(conversationStillCurrent('conversation-a', null), false);

  // 模拟 hydrate 等元数据期间切走：目标 id 不再命中当前对话。
  assert.equal(conversationStillCurrent('conversation-a', conversationB), false);
});

test('对话缓存恢复自己的 liveResult 并重新挂回对应 plan', () => {
  const planA = { id: 'live-plan-1', index: 'ndvi' };
  const planB = { id: 'live-plan-2', index: 'ndwi' };
  const liveA = {
    indexKey: 'ndvi',
    indexName: 'NDVI',
    outputPath: '/results/a-ndvi.tif',
    resultsDir: '/results',
    previewPath: '/results/a-ndvi-preview.png',
    previewPngPath: '/results/a-ndvi-preview.png',
    previewMode: 'pseudocolor',
    previewRamp: 'vegetation',
    previewDataUrl: 'data:image/png;base64,result-a',
    sourceLayerId: '/data/a.tif',
    sourceName: 'a.tif',
    sourcePreviewDataUrl: 'data:image/png;base64,source-a',
    sourcePreviewPath: '/preview/a.png',
    statistics: { min: 0, max: 1 },
    completedAt: '2026-12-08T00:00:00Z',
    plan: planA,
  };

  const snapshot = snapshotLiveResult(liveA);
  assert.equal(snapshot.planId, 'live-plan-1', '快照只记 plan id，避免跨对话悬挂');
  assert.equal(snapshot.sourcePreviewPath, '/preview/a.png');
  assert.equal(snapshot.previewDataUrl, 'data:image/png;base64,result-a');

  // 切回 A 时 pendingPlans 里必须重新挂回 A 的 plan，而不是 B 的。
  const pendingPlans = new Map([
    [planA.id, planA],
    [planB.id, planB],
  ]);
  const restoredA = reattachLiveResult(snapshot, pendingPlans);
  assert.equal(restoredA.plan, planA);
  assert.equal(restoredA.sourceLayerId, '/data/a.tif');
  assert.equal(restoredA.indexName, 'NDVI');

  // B 没有结果时明确得到 null，不能沿用 A 的 liveResult。
  assert.equal(reattachLiveResult(null, pendingPlans), null);
  assert.equal(snapshotLiveResult(null), null);

  // plan 已不在当前对话时也不能留下悬挂引用。
  const restoredWithoutPlan = reattachLiveResult(snapshot, new Map([[planB.id, planB]]));
  assert.equal(restoredWithoutPlan.plan, null);
});
