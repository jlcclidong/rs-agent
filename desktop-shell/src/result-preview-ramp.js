'use strict';

/**
 * 指数结果快视图的伪彩色映射。
 *
 * 只有开算成功后生成结果快视图时才调用；普通打开影像仍走真彩/灰度预览。
 * 未知指数统一用 heat：不把不认识的量伪装成植被，也不悄悄退回灰度。
 */
const RESULT_PREVIEW_RAMPS = Object.freeze({
  ndvi: 'vegetation',
  evi: 'vegetation',
  savi: 'vegetation',
  ndwi: 'water',
});

const DEFAULT_RESULT_PREVIEW_RAMP = 'heat';

function resultPreviewRamp(indexKey) {
  const key = typeof indexKey === 'string' ? indexKey.trim().toLowerCase() : '';
  return RESULT_PREVIEW_RAMPS[key] || DEFAULT_RESULT_PREVIEW_RAMP;
}

module.exports = {
  DEFAULT_RESULT_PREVIEW_RAMP,
  RESULT_PREVIEW_RAMPS,
  resultPreviewRamp,
};
