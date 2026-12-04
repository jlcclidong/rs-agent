'use strict';

/**
 * 对话意图与波段角色的唯一规则来源。
 *
 * 快捷按钮和作曲框都经过这里：只做关键词/规则匹配，不接大模型。
 * 方案卡与 `/index/compute` 的波段号也由这里从已打开影像的元数据推导，
 * 不读仓库里的长春示意数据。
 */
(function initIntent(root) {
  const INDEXES = {
    ndvi: {
      key: 'ndvi',
      name: 'NDVI',
      short: '看绿度',
      roles: ['red', 'nir'],
      formula: 'NDVI = (NIR − Red) / (NIR + Red)',
      summary: '最常用的植被绿度指数，适合作为植被情况的起点。',
      disclaimer: 'NDVI 是绿度代理，不能当作植被覆盖度百分比。',
    },
    ndwi: {
      key: 'ndwi',
      name: 'NDWI',
      short: '看水体',
      roles: ['green', 'nir'],
      formula: 'NDWI = (Green − NIR) / (Green + NIR)（McFeeters）',
      summary: '用绿光和近红外突出水面，适合先看水体范围。',
      disclaimer: 'NDWI 是水体代理，不能直接当作水深或水质结果。',
    },
    evi: {
      key: 'evi',
      name: 'EVI',
      short: '看增强植被',
      roles: ['blue', 'red', 'nir'],
      formula: 'EVI = 2.5 × (NIR − Red) / (NIR + 6 × Red − 7.5 × Blue + 1)',
      summary: '在茂密植被或大气残留明显时比 NDVI 更稳，需要蓝光波段。',
      disclaimer: 'EVI 是绿度代理，不能当作植被覆盖度百分比。',
    },
    savi: {
      key: 'savi',
      name: 'SAVI',
      short: '看土壤调整植被',
      roles: ['red', 'nir'],
      formula: 'SAVI = ((NIR − Red) / (NIR + Red + L)) × (1 + L)，L = 0.5',
      summary: '稀疏植被、土壤背景明显时比 NDVI 更合适。',
      disclaimer: 'SAVI 是绿度代理，不能当作植被覆盖度百分比。',
    },
  };

  const ROLE_INFO = {
    blue: { role: 'blue', label: '蓝光', wavelength: '490 nm' },
    green: { role: 'green', label: '绿光', wavelength: '560 nm' },
    red: { role: 'red', label: '红光', wavelength: '665 nm' },
    nir: { role: 'nir', label: '近红外', wavelength: '842 nm' },
  };

  const KEYWORDS = [
    { index: 'evi', pattern: /(?:\bevi\b|增强植被|增强型植被)/i },
    { index: 'savi', pattern: /(?:\bsavi\b|土壤调整|土壤调节)/i },
    { index: 'ndwi', pattern: /(?:\bndwi\b|水体|水域|水面|水情|湖泊|河流)/i },
    { index: 'ndvi', pattern: /(?:\bndvi\b|植被|绿度|长势|绿化)/i },
  ];

  function parseIntent(text) {
    const raw = typeof text === 'string' ? text.trim() : '';
    if (!raw) {
      return null;
    }
    for (const rule of KEYWORDS) {
      if (rule.pattern.test(raw)) {
        return { index: rule.index, definition: INDEXES[rule.index], text: raw };
      }
    }
    return null;
  }

  function roleFromText(value) {
    const text = String(value || '').toLowerCase();
    if (!text) {
      return null;
    }
    if (/(^|[^a-z])blue([^a-z]|$)|蓝光|蓝波段/.test(text)) {
      return 'blue';
    }
    if (/(^|[^a-z])green([^a-z]|$)|绿光|绿波段/.test(text)) {
      return 'green';
    }
    if (/(^|[^a-z])red([^a-z]|$)|红光|红波段/.test(text)) {
      return 'red';
    }
    if (/(^|[^a-z])nir([^a-z]|$)|近红外|近红/.test(text)) {
      return 'nir';
    }
    return null;
  }

  function bandText(entry) {
    const tags = entry?.tags && typeof entry.tags === 'object' ? Object.values(entry.tags) : [];
    return [entry?.description, entry?.role, ...tags].filter(Boolean).join(' ');
  }

  /**
   * 从 /scene/open 返回的 scene.bands 推导角色。
   *
   * 优先看波段描述和波段标签里的角色名。完全没有角色信息时，只按常见的
   * 堆叠顺序给出待用户确认的推测：2 波段红/近红外、3 波段绿/红/近红外、
   * 4 波段蓝/绿/红/近红外（不凭空给 3 波段补出蓝光）。
   */
  function deriveBandRoles(scene) {
    const bands = Array.isArray(scene?.bands) ? scene.bands : [];
    const roles = {};
    for (const entry of bands) {
      const role = roleFromText(bandText(entry));
      if (role && !roles[role]) {
        roles[role] = { role, band: Number(entry.band), inferred: false };
      }
    }
    if (!Object.keys(roles).length && bands.length >= 2) {
      const order = ['blue', 'green', 'red', 'nir'];
      const offset = bands.length >= 4 ? 0 : 4 - bands.length;
      order.slice(offset).forEach((role, index) => {
        const entry = bands[index];
        if (entry) {
          roles[role] = { role, band: Number(entry.band), inferred: true };
        }
      });
    }
    return roles;
  }

  function planForIndex(text, scene) {
    const intent = parseIntent(text);
    if (!intent) {
      return null;
    }
    const definition = INDEXES[intent.index];
    const roles = deriveBandRoles(scene);
    const bands = {};
    const missing = [];
    for (const role of definition.roles) {
      const found = roles[role];
      if (found) {
        bands[role] = { band: found.band, inferred: Boolean(found.inferred) };
      } else {
        missing.push(role);
      }
    }
    return {
      index: intent.index,
      definition,
      bands,
      missing,
      rolesInferred: Object.values(bands).some((item) => item.inferred),
    };
  }

  function describeBand(role, bandNumber) {
    const info = ROLE_INFO[role] || { label: role };
    if (!bandNumber) {
      return `${info.label}：未找到可用波段`;
    }
    return `${info.label} B${bandNumber}（第 ${bandNumber} 波段）`;
  }

  function describeBands(plan) {
    const parts = plan.definition.roles.map((role) => {
      const item = plan.bands[role];
      return describeBand(role, item?.band);
    });
    if (plan.missing.length) {
      parts.push(`缺少角色：${plan.missing.map((role) => ROLE_INFO[role]?.label || role).join('、')}`);
    }
    return parts.join('，');
  }

  const api = {
    INDEXES,
    ROLE_INFO,
    parseIntent,
    deriveBandRoles,
    planForIndex,
    describeBand,
    describeBands,
  };

  if (typeof module !== 'undefined' && module.exports) {
    module.exports = api;
  }
  if (root) {
    root.rsAgentIntent = api;
  }
})(typeof window !== 'undefined' ? window : null);
