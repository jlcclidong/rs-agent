'use strict';

/**
 * 核对画布的滚轮缩放与按住拖平移。
 *
 * 缩放与平移状态集中在一个对象里，左右分屏、预览图和真实结果图共用同一套
 * 变换；后续若增加滑动对比，可直接复用这里的 fit / zoom / pan 基准，而不必
 * 再维护第二套手势。Qt 桌面端 PreviewCanvas 的 _zoom 夹在 0.08–40.0，
 * 这里同样以「适应窗口」为 1.0 基准，百分比范围因此是 8%–4000%。
 */
(function initCanvasView(root) {
  const MIN_ZOOM = 0.08;
  const MAX_ZOOM = 40.0;
  const ZOOM_STEP = 1.25;
  const WHEEL_SENSITIVITY = 0.0018;

  function clamp(value, min, max) {
    return Math.min(max, Math.max(min, value));
  }

  function clampZoom(value) {
    if (!Number.isFinite(value)) {
      return value > 0 ? MAX_ZOOM : MIN_ZOOM;
    }
    return clamp(value, MIN_ZOOM, MAX_ZOOM);
  }

  function zoomPercent(zoom) {
    return Math.round(clampZoom(zoom) * 100);
  }

  function wheelFactor(deltaY, deltaMode, pageHeight) {
    let pixels = Number(deltaY) || 0;
    if (deltaMode === 1) {
      pixels *= 16;
    } else if (deltaMode === 2) {
      pixels *= pageHeight || 800;
    }
    if (!pixels) {
      return 1;
    }
    // 与 Qt 的「每格约 1.2 倍」同量级；轨道板的小增量也能连续响应。
    return Math.exp(-pixels * WHEEL_SENSITIVITY);
  }

  function createTransform(zoom, panX, panY) {
    return `translate(${panX.toFixed(2)}px, ${panY.toFixed(2)}px) scale(${zoom.toFixed(4)})`;
  }

  class CanvasView {
    constructor(options = {}) {
      this.viewport = options.viewport;
      this.getImages = typeof options.images === 'function'
        ? options.images
        : () => options.images || [];
      this.label = options.label || null;
      this.onChange = typeof options.onChange === 'function' ? options.onChange : null;
      // 对比分割线的命中区要优先于平移；返回 true 时本次 pointerdown 不启动平移。
      this.ignorePan = typeof options.ignorePan === 'function' ? options.ignorePan : null;

      this.zoom = 1;
      this.panX = 0;
      this.panY = 0;
      this.dragging = false;
      this.enabled = false;
      this.pointerId = null;
      this.lastClientX = 0;
      this.lastClientY = 0;
      this.lastAnchor = { x: 0, y: 0 };

      this._onWheel = this.handleWheel.bind(this);
      this._onPointerDown = this.handlePointerDown.bind(this);
      this._onPointerMove = this.handlePointerMove.bind(this);
      this._onPointerUp = this.handlePointerUp.bind(this);

      if (this.viewport) {
        this.viewport.addEventListener('wheel', this._onWheel, { passive: false });
        this.viewport.addEventListener('pointerdown', this._onPointerDown);
        this.viewport.addEventListener('pointermove', this._onPointerMove);
        this.viewport.addEventListener('pointerup', this._onPointerUp);
        this.viewport.addEventListener('pointercancel', this._onPointerUp);
        this.viewport.addEventListener('lostpointercapture', this._onPointerUp);
      }

      this.refresh();
      this.apply();
      this.emit();
    }

    images() {
      return (this.getImages() || []).filter(Boolean);
    }

    activeImages() {
      const viewportHidden = Boolean(this.viewport && this.viewport.closest('[hidden]'));
      if (viewportHidden) {
        return [];
      }
      return this.images().filter(
        (image) => image.getAttribute('src') && !image.closest('[hidden]'),
      );
    }

    refresh() {
      const next = this.activeImages().length > 0;
      this.enabled = next;
      if (this.viewport) {
        this.viewport.classList.toggle('is-zoomable', next);
        this.viewport.classList.toggle('is-panning', next && this.dragging);
        this.viewport.dataset.canvasZoomable = next ? 'true' : 'false';
      }
      if (!next) {
        this.endDrag();
      }
      return next;
    }

    transform() {
      return createTransform(this.zoom, this.panX, this.panY);
    }

    apply() {
      const transform = this.transform();
      for (const image of this.images()) {
        if (image.getAttribute('src')) {
          image.style.transform = transform;
        }
      }
      this.emit();
    }

    emit() {
      if (this.label) {
        this.label.textContent = String(zoomPercent(this.zoom));
      }
      if (this.onChange) {
        this.onChange(this.getState());
      }
    }

    anchorAt(clientX, clientY) {
      const active = this.activeImages();
      if (!active.length) {
        return null;
      }
      let image = active.find((candidate) => {
        const rect = candidate.getBoundingClientRect();
        return clientX >= rect.left && clientX <= rect.right
          && clientY >= rect.top && clientY <= rect.bottom;
      });
      if (!image) {
        image = active[0];
      }
      const rect = image.getBoundingClientRect();
      return {
        x: clientX - (rect.left + rect.width / 2),
        y: clientY - (rect.top + rect.height / 2),
      };
    }

    viewportCenter() {
      if (!this.viewport) {
        return { clientX: 0, clientY: 0 };
      }
      const rect = this.viewport.getBoundingClientRect();
      return {
        clientX: rect.left + rect.width / 2,
        clientY: rect.top + rect.height / 2,
      };
    }

    zoomAround(targetZoom, anchor) {
      const next = clampZoom(targetZoom);
      const previous = this.zoom;
      if (next === previous) {
        return false;
      }
      const point = anchor || { x: 0, y: 0 };
      const ratio = next / previous;
      this.panX = point.x - ratio * (point.x - this.panX);
      this.panY = point.y - ratio * (point.y - this.panY);
      this.zoom = next;
      this.lastAnchor = { x: point.x, y: point.y };
      this.apply();
      return true;
    }

    zoomAtClientPoint(targetZoom, clientX, clientY) {
      if (!this.refresh()) {
        return false;
      }
      const anchor = this.anchorAt(clientX, clientY);
      return this.zoomAround(targetZoom, anchor);
    }

    zoomBy(factor) {
      if (!this.refresh()) {
        return false;
      }
      const center = this.viewportCenter();
      const anchor = this.anchorAt(center.clientX, center.clientY);
      return this.zoomAround(this.zoom * factor, anchor);
    }

    setZoomPercent(value) {
      const percent = Number(value);
      if (!Number.isFinite(percent)) {
        return false;
      }
      if (!this.refresh()) {
        return false;
      }
      const center = this.viewportCenter();
      const anchor = this.anchorAt(center.clientX, center.clientY);
      return this.zoomAround(percent / 100, anchor);
    }

    fit() {
      this.zoom = 1;
      this.panX = 0;
      this.panY = 0;
      this.lastAnchor = { x: 0, y: 0 };
      this.refresh();
      this.apply();
    }

    handleWheel(event) {
      // 只有画布可操作时才拦截滚动，避免影响左栏 / 对话区。
      if (!this.refresh()) {
        return;
      }
      event.preventDefault();
      const deltaMode = Number(event.deltaMode) || 0;
      const factor = wheelFactor(
        event.deltaY,
        deltaMode,
        this.viewport ? this.viewport.clientHeight : 800,
      );
      this.zoomAtClientPoint(this.zoom * factor, event.clientX, event.clientY);
    }

    handlePointerDown(event) {
      if (this.ignorePan && this.ignorePan(event)) {
        return;
      }
      if (event.button !== 0 || !this.refresh()) {
        return;
      }
      this.dragging = true;
      this.pointerId = event.pointerId;
      this.lastClientX = event.clientX;
      this.lastClientY = event.clientY;
      if (this.viewport) {
        this.viewport.classList.add('is-panning');
        try {
          this.viewport.setPointerCapture(event.pointerId);
        } catch {
          // 合成的 PointerEvent 或旧环境没有可捕获指针时，仍按普通拖动处理。
        }
      }
      event.preventDefault();
    }

    handlePointerMove(event) {
      if (!this.dragging || (this.pointerId !== null && event.pointerId !== this.pointerId)) {
        return;
      }
      const dx = event.clientX - this.lastClientX;
      const dy = event.clientY - this.lastClientY;
      if (!dx && !dy) {
        return;
      }
      this.panX += dx;
      this.panY += dy;
      this.lastClientX = event.clientX;
      this.lastClientY = event.clientY;
      this.apply();
      event.preventDefault();
    }

    endDrag() {
      this.dragging = false;
      this.pointerId = null;
      if (this.viewport) {
        this.viewport.classList.remove('is-panning');
      }
    }

    handlePointerUp(event) {
      if (!this.dragging) {
        return;
      }
      if (this.pointerId !== null && event.pointerId !== this.pointerId) {
        return;
      }
      if (this.viewport) {
        try {
          this.viewport.releasePointerCapture(event.pointerId);
        } catch {
          // 没有捕获时忽略。
        }
      }
      this.endDrag();
      event.preventDefault();
    }

    getState() {
      const active = this.activeImages();
      return {
        zoom: this.zoom,
        zoomPercent: zoomPercent(this.zoom),
        minPercent: zoomPercent(MIN_ZOOM),
        maxPercent: zoomPercent(MAX_ZOOM),
        panX: this.panX,
        panY: this.panY,
        dragging: this.dragging,
        enabled: this.enabled,
        activeImageCount: active.length,
        transform: this.transform(),
        imageTransforms: this.images()
          .filter((image) => image.getAttribute('src'))
          .map((image) => ({
            id: image.id || '',
            className: image.className || '',
            transform: image.style.transform || '',
          })),
      };
    }
  }

  const api = {
    MIN_ZOOM,
    MAX_ZOOM,
    ZOOM_STEP,
    clampZoom,
    zoomPercent,
    wheelFactor,
    CanvasView,
    createCanvasView(options) {
      return new CanvasView(options);
    },
  };

  if (typeof module !== 'undefined' && module.exports) {
    module.exports = api;
  }
  if (root) {
    root.rsAgentCanvasView = api;
  }
})(typeof window !== 'undefined' ? window : null);
