'use strict';

/**
 * 指数结果快视图的伪彩色映射。
 *
 * 与 openrs 结果查看器默认一致：植被指数用 Vegetation 色带，NDWI 用 Water；
 * 颜色拉伸统一走快视图默认的 2%–98% 分位，不再给植被指数另设固定物理值域。
 * 未知指数统一用 heat：不把不认识的量伪装成植被，也不悄悄退回灰度。
 */
const RESULT_PREVIEW_RAMPS = Object.freeze({
  ndvi: 'vegetation',
  evi: 'vegetation',
  savi: 'vegetation',
  ndwi: 'water',
});

// 保留空表：结果快视图不再按指数写死值域，实际区间由像素 2%–98% 分位决定。
const RESULT_PREVIEW_RANGES = Object.freeze({});

const DEFAULT_RESULT_PREVIEW_RAMP = 'heat';

function normalizeIndexKey(indexKey) {
  return typeof indexKey === 'string' ? indexKey.trim().toLowerCase() : '';
}

function resultPreviewRamp(indexKey) {
  const key = normalizeIndexKey(indexKey);
  return RESULT_PREVIEW_RAMPS[key] || DEFAULT_RESULT_PREVIEW_RAMP;
}

/**
 * 结果快视图不再返回固定物理值域；保留函数是为了让调用方统一处理。
 * @returns {null}
 */
function resultPreviewRampRange() {
  return null;
}

module.exports = {
  DEFAULT_RESULT_PREVIEW_RAMP,
  RESULT_PREVIEW_RAMPS,
  RESULT_PREVIEW_RANGES,
  resultPreviewRamp,
  resultPreviewRampRange,
};
