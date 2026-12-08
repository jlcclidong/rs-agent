'use strict';

/**
 * 指数结果快视图的伪彩色映射。
 *
 * 只有开算成功后生成结果快视图时才调用；普通打开影像仍走真彩/灰度预览。
 * 植被指数固定用 RdYlGn，并配套物理值域；未知指数统一用 heat：
 * 不把不认识的量伪装成植被，也不悄悄退回灰度。
 */
const RESULT_PREVIEW_RAMPS = Object.freeze({
  ndvi: 'rdylgn',
  evi: 'rdylgn',
  savi: 'rdylgn',
  ndwi: 'water',
});

// RdYlGn 是固定物理值域映射，不按每景 2–98% 分位把画面拉满。
const RESULT_PREVIEW_RANGES = Object.freeze({
  ndvi: Object.freeze({ vmin: -0.2, vmax: 0.8 }),
  evi: Object.freeze({ vmin: -0.2, vmax: 0.9 }),
  savi: Object.freeze({ vmin: -0.2, vmax: 0.8 }),
});

const DEFAULT_RESULT_PREVIEW_RAMP = 'heat';
const DEFAULT_RDYLGN_RANGE = Object.freeze({ vmin: -0.2, vmax: 0.8 });

function normalizeIndexKey(indexKey) {
  return typeof indexKey === 'string' ? indexKey.trim().toLowerCase() : '';
}

function resultPreviewRamp(indexKey) {
  const key = normalizeIndexKey(indexKey);
  return RESULT_PREVIEW_RAMPS[key] || DEFAULT_RESULT_PREVIEW_RAMP;
}

/**
 * 固定物理值域；只有 RdYlGn 结果需要，NDWI 等仍按原有拉伸方案。
 * @returns {{vmin: number, vmax: number}|null}
 */
function resultPreviewRampRange(indexKey) {
  const key = normalizeIndexKey(indexKey);
  const range = RESULT_PREVIEW_RANGES[key];
  if (range) {
    return { vmin: range.vmin, vmax: range.vmax };
  }
  return null;
}

module.exports = {
  DEFAULT_RDYLGN_RANGE,
  DEFAULT_RESULT_PREVIEW_RAMP,
  RESULT_PREVIEW_RAMPS,
  RESULT_PREVIEW_RANGES,
  resultPreviewRamp,
  resultPreviewRampRange,
};
