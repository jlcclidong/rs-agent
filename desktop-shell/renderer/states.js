'use strict';

/**
 * 六个评审状态的唯一来源。
 *
 * 产品窗口本身不显示「审阅切换」栏；这里只提供 URL/hash、启动参数和
 * 键盘快捷键使用的状态名，供对照第二版六张效果图。
 */
(function initStates(root) {
  const STATES = ['empty', 'nomodel', 'plan', 'plan-bands', 'result', 'compare'];
  const DEFAULT_STATE = 'empty';
  const LABELS = {
    empty: '空态',
    nomodel: '未配置模型',
    plan: '方案确认',
    'plan-bands': '方案确认并展开调整波段',
    result: '结果',
    compare: '分屏核对',
  };
  // 组合名把多个状态收在一起，避免在每个元素上重复长列表。
  const GROUPS = {
    empty: ['empty'],
    scene: ['nomodel', 'plan', 'plan-bands', 'result', 'compare'],
    history: ['nomodel', 'plan', 'plan-bands', 'result', 'compare'],
    planlike: ['plan', 'plan-bands'],
    planbands: ['plan-bands'],
    userturn: ['plan', 'plan-bands', 'result', 'compare'],
    resultlike: ['result', 'compare'],
    compare: ['compare'],
    nomodel: ['nomodel'],
  };

  function normalizeState(value) {
    return STATES.includes(value) ? value : DEFAULT_STATE;
  }

  function expand(spec) {
    const result = new Set();
    for (const token of String(spec || '').split(/\s+/).filter(Boolean)) {
      for (const state of GROUPS[token] || [token]) {
        result.add(state);
      }
    }
    return result;
  }

  function stateMatches(spec, state) {
    return expand(spec).has(normalizeState(state));
  }

  const api = {
    STATES,
    DEFAULT_STATE,
    LABELS,
    GROUPS,
    normalizeState,
    expand,
    stateMatches,
  };

  if (typeof module !== 'undefined' && module.exports) {
    module.exports = api;
  }
  if (root) {
    root.rsAgentStates = api;
  }
})(typeof window !== 'undefined' ? window : null);
