'use strict';

/**
 * 对话卡片落盘与活结果缓存的纯逻辑。
 *
 * 渲染进程有两条硬约束：
 * 1. 直接落盘（例如结果卡补上来源快照后）必须作废尚未触发的 250ms 定时快照，
 *    否则迟到的旧 cards 会盖掉新结果；
 * 2. 切换对话时，liveResult 属于原对话，不能让 B 读到 A 的结果而串话。
 *
 * 这里把判断抽成可 require 的小模块，node:test 可直接覆盖，不必再开隐藏窗。
 */
(function initPersistCardsGeneration(root) {
  // 只缓存切回对话所需的最小字段；dataURL 仍只活在内存中。
  const LIVE_RESULT_CACHE_FIELDS = [
    'sourcePreviewDataUrl',
    'sourcePreviewPath',
    'sourceLayerId',
    'sourceName',
    'outputPath',
    'previewPath',
    'previewPngPath',
    'previewMode',
    'previewRamp',
    'previewVmin',
    'previewVmax',
    'previewDataUrl',
    'statistics',
    'indexName',
    'indexKey',
    'resultsDir',
    'completedAt',
  ];

  /** 只有明确的目标对话仍是当前对话时才允许继续异步恢复。 */
  function conversationStillCurrent(conversationId, conversation) {
    return Boolean(conversationId)
      && (conversation?.conversation_id || '') === conversationId;
  }

  /**
   * 单调代数：schedule 拍快照时记下 current，直接落盘时 invalidate；
   * 定时器触发时 isStale 为真就丢弃这次旧快照。
   *
   * persistConversationCards 自己也会在开头 invalidate 并记下 writeGeneration：
   * await 写盘返回后必须再核一次，期间若有更新的直接落盘（再次 invalidate），
   * 这次在途响应就作废，不能更新摘要。
   */
  function createPersistCardsState() {
    let generation = 0;
    return {
      current() {
        return generation;
      },
      invalidate() {
        generation += 1;
        return generation;
      },
      isStale(token) {
        return token !== generation;
      },
    };
  }

  /**
   * 写盘响应是否仍可应用：await 返回时 token 未过期才允许更新摘要。
   * 在途写盘结果已过期时调用方应静默返回 null，不弹错、不写当前对话状态。
   */
  function shouldApplyPersistWrite(state, writeGeneration) {
    return Boolean(state) && typeof state.isStale === 'function'
      ? !state.isStale(writeGeneration)
      : false;
  }

  /**
   * 对话打开令牌：每次开始切换对话就前进。
   *
   * currentConversation 在 getConversation 等待期间会被清空，但只要切换目标
   * 恰好还是同一 id，旧 hydrate 单看 conversationStillCurrent 可能重新为真；
   * 令牌能让所有更早发出的 hydrate 在每次 await 后确定作废。
   */
  function createConversationSwitchGuard() {
    let generation = 0;
    return {
      current() {
        return generation;
      },
      beginSwitch() {
        generation += 1;
        return generation;
      },
      isCurrent(token) {
        return token === generation;
      },
    };
  }

  /**
   * 被 stash 的对话若仍在 hydrate（DOM 只挂了一半），不得写入活卡缓存。
   * 半截缓存会让切回时 restore 假成功，跳过磁盘上的完整 hydrate。
   *
   * ``inFlight`` 首选 { conversationId, openToken } 对象，也兼容旧调用直接传
   * 对话 id 字符串。stash 只看 id 是否仍在途；打开令牌用于 finally 配对清除。
   */
  function shouldDiscardIncompleteStash(conversationId, inFlight) {
    if (!conversationId) {
      return false;
    }
    const inFlightId = typeof inFlight === 'string'
      ? inFlight
      : (inFlight && typeof inFlight === 'object' ? inFlight.conversationId : '');
    return Boolean(inFlightId) && conversationId === inFlightId;
  }

  /**
   * finally 收尾时按「对话 id + 打开令牌」成对清除在途标志。
   *
   * 同一对话可能在旧 hydrate 未结束时被重新打开；旧 finally 若只按 id 清除，
   * 会把新一轮 hydrate 的在途标志误清掉，导致 stash 误把半截 DOM 当完整缓存。
   * 令牌不匹配时返回原标志，只有 id 与令牌都匹配才归空。
   * 不传令牌时仍按 id 清除，兼容旧的内部调用。
   */
  function clearHydrateInFlight(inFlight, conversationId, openToken) {
    if (!inFlight || !conversationId) {
      return inFlight || null;
    }
    if (inFlight.conversationId !== conversationId) {
      return inFlight;
    }
    if (openToken !== undefined && inFlight.openToken !== openToken) {
      return inFlight;
    }
    return null;
  }

  /**
   * 把全局 liveResult 压成可放进 conversationLiveCache 的快照。
   * plan 只记 id，restore 时从刚恢复的 pendingPlans 重新挂回，避免跨对话悬挂。
   */
  function snapshotLiveResult(liveResult) {
    if (!liveResult) {
      return null;
    }
    const snapshot = {};
    for (const key of LIVE_RESULT_CACHE_FIELDS) {
      snapshot[key] = liveResult[key];
    }
    snapshot.planId = liveResult.plan?.id || '';
    return snapshot;
  }

  /** 从缓存快照恢复全局 liveResult，并把 plan 挂回当前对话的 pendingPlans。 */
  function reattachLiveResult(snapshot, pendingPlans) {
    if (!snapshot) {
      return null;
    }
    const liveResult = {};
    for (const key of LIVE_RESULT_CACHE_FIELDS) {
      liveResult[key] = snapshot[key];
    }
    const planId = snapshot.planId || '';
    liveResult.plan = planId && pendingPlans?.get
      ? (pendingPlans.get(planId) || null)
      : null;
    return liveResult;
  }

  const api = {
    LIVE_RESULT_CACHE_FIELDS,
    conversationStillCurrent,
    createPersistCardsState,
    shouldApplyPersistWrite,
    createConversationSwitchGuard,
    shouldDiscardIncompleteStash,
    clearHydrateInFlight,
    snapshotLiveResult,
    reattachLiveResult,
  };

  if (typeof module !== 'undefined' && module.exports) {
    module.exports = api;
  }
  if (root) {
    root.rsAgentPersistCards = api;
  }
})(typeof window !== 'undefined' ? window : null);
