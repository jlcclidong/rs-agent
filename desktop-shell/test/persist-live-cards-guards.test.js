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
  shouldApplyPersistWrite,
  createConversationSwitchGuard,
  shouldDiscardIncompleteStash,
  clearHydrateInFlight,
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

test('在途写盘 await 期间又有直接落盘：旧响应不得应用', () => {
  const state = createPersistCardsState();
  const applied = [];
  let summaryUpdates = 0;

  // 定时器已通过 schedule 的 isStale 检查；persistConversationCards 开头
  // invalidate 后记下本次 writeGeneration，并已发出 IPC。
  state.invalidate();
  const writeGeneration = state.current();

  // 模拟 await 期间用户又触发一次直接落盘：再次 invalidate。
  const newerGeneration = state.invalidate();
  assert.equal(
    shouldApplyPersistWrite(state, writeGeneration),
    false,
    '期间有更新的直接落盘时，旧 writeGeneration 必须过期',
  );

  const oldResponse = { ok: true, conversation: { conversation_id: 'conversation-a' } };
  if (shouldApplyPersistWrite(state, writeGeneration)) {
    applied.push(oldResponse.conversation);
    summaryUpdates += 1;
  }
  assert.deepEqual(applied, [], '旧响应不得写回当前对话');
  assert.equal(summaryUpdates, 0, '旧响应不得更新摘要');

  // 更新的一次写盘自己仍可应用。
  assert.equal(shouldApplyPersistWrite(state, newerGeneration), true);
});

test('hydrate 进行中切换对话：旧身份立即失效且半截 DOM 不得进活卡缓存', () => {
  const guard = createConversationSwitchGuard();
  let currentConversation = { conversation_id: 'conversation-a' };
  const cache = new Map();

  // hydrate 进入时记下打开令牌。
  const hydrateToken = guard.current();
  const inFlight = { conversationId: 'conversation-a', openToken: hydrateToken };
  assert.equal(guard.isCurrent(hydrateToken), true);
  assert.equal(conversationStillCurrent('conversation-a', currentConversation), true);

  // 开始切换到另一段对话：先推进打开令牌，再清空当前身份。
  guard.beginSwitch();
  currentConversation = null;

  // 旧 hydrate 每次 await 后都会看到两项都失效，必须立即停止。
  assert.equal(
    conversationStillCurrent('conversation-a', currentConversation),
    false,
    '清空身份后旧 hydrate 的 conversationStillCurrent 必须为 false',
  );
  assert.equal(guard.isCurrent(hydrateToken), false, '旧 hydrate 的打开令牌必须过期');

  // 切走时该对话的 hydrate 还没完成：stash 不得留下可 restore 成功的缓存。
  const conversationId = 'conversation-a';
  const hasContent = true;
  const discard = shouldDiscardIncompleteStash(conversationId, inFlight);
  assert.equal(discard, true, 'hydrate 在途的对话必须丢弃半截 DOM');
  if (hasContent && !discard) {
    cache.set(conversationId, { fragment: {} });
  }
  assert.equal(
    cache.has(conversationId),
    false,
    '半截缓存必须让 restore 返回 false，改走磁盘完整 hydrate',
  );

  // 正常完成的 hydrate 不在飞行中时，stash 仍可缓存完整 DOM。
  assert.equal(shouldDiscardIncompleteStash('conversation-b', null), false);
  assert.equal(shouldDiscardIncompleteStash('', inFlight), false);
  // 旧的字符串签名仍兼容，避免漏改调用方时静默失效。
  assert.equal(shouldDiscardIncompleteStash('conversation-a', 'conversation-a'), true);
});

test('切走再切回同一 id：旧 hydrate 的打开令牌失效，不得写 liveResult', () => {
  const guard = createConversationSwitchGuard();
  let currentConversation = { conversation_id: 'conversation-a' };

  // 打开 A 时先推进令牌，hydrate 停在某个 await（如 loadPreviewDataUrl）。
  const oldOpenToken = guard.beginSwitch();
  const oldStillCurrent = () => conversationStillCurrent('conversation-a', currentConversation)
    && guard.isCurrent(oldOpenToken);
  assert.equal(oldStillCurrent(), true);

  // 期间切到 B：身份清空，旧令牌过期。
  guard.beginSwitch();
  currentConversation = null;
  assert.equal(oldStillCurrent(), false);

  // 很快切回同一 id A：conversationStillCurrent 会重新为真，
  // 但旧 hydrate 的打开令牌必须仍然过期，不能恢复写全局结果。
  guard.beginSwitch();
  currentConversation = { conversation_id: 'conversation-a' };
  assert.equal(conversationStillCurrent('conversation-a', currentConversation), true);
  assert.equal(guard.isCurrent(oldOpenToken), false);
  assert.equal(oldStillCurrent(), false, '切回同一 id 也不能让旧 hydrate 继续写 liveResult');

  // 最新一次打开自己的令牌才允许继续。
  const newOpenToken = guard.beginSwitch();
  const newStillCurrent = () => conversationStillCurrent('conversation-a', currentConversation)
    && guard.isCurrent(newOpenToken);
  assert.equal(newStillCurrent(), true);
});

test('同一对话重入 hydrate：旧 finally 不得清掉新一轮在途标志', () => {
  const oldInFlight = { conversationId: 'conversation-a', openToken: 1 };
  const newInFlight = { conversationId: 'conversation-a', openToken: 3 };

  // 旧 hydrate 收尾：id 相同但令牌不同，必须保留新一轮在途标志。
  assert.deepEqual(
    clearHydrateInFlight(newInFlight, 'conversation-a', 1),
    newInFlight,
  );
  // 旧标志与自己的令牌配对时才清空。
  assert.equal(clearHydrateInFlight(oldInFlight, 'conversation-a', 1), null);
  // 新一轮自己的 finally 正常清空。
  assert.equal(clearHydrateInFlight(newInFlight, 'conversation-a', 3), null);
  // 别的对话的 finally 更不能误清。
  assert.deepEqual(
    clearHydrateInFlight(newInFlight, 'conversation-b', 3),
    newInFlight,
  );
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
