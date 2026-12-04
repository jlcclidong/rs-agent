"""快视图画布、空状态与图层卡片等基础控件。"""

from __future__ import annotations

import math

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (
    QAction,
    QColor,
    QFont,
    QImage,
    QPainter,
    QPainterPath,
    QPen,
)
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from rs_agent.desktop.ndvi_workflow import ROLE_LABELS
from rs_agent.desktop.preview import Preview
from rs_agent.desktop.theme import Palette, current_palette


class ElidedLabel(QLabel):
    """按当前宽度省略显示的单行标签，完整文本始终保留在 tooltip。"""

    def __init__(self, text: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._full_text = text
        self.setToolTip(text)
        self._update_text()

    def full_text(self) -> str:
        """返回未省略的完整文本。"""
        return self._full_text

    def set_full_text(self, text: str) -> None:
        """更新完整文本、tooltip 与当前省略显示。"""
        self._full_text = text
        self.setToolTip(text)
        self._update_text()

    def resizeEvent(self, event: object) -> None:  # noqa: N802 - Qt 命名
        super().resizeEvent(event)  # type: ignore[arg-type]
        self._update_text()

    def _update_text(self) -> None:
        width = max(0, self.contentsRect().width())
        elided = self.fontMetrics().elidedText(
            self._full_text, Qt.ElideMiddle, width
        )
        super().setText(elided)


class TerrainGlyph(QWidget):
    """空状态中的简单地貌与网格图标，不使用聊天气泡或闪光符号。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(132, 96)

    def paintEvent(self, event: object) -> None:  # noqa: N802 - Qt 命名
        """绘制低对比度网格、山脊与地平线。"""
        palette = current_palette()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.fillRect(self.rect(), QColor(palette.panel_raised))

        grid_pen = QPen(QColor(palette.terrain_grid), 1)
        painter.setPen(grid_pen)
        for x in range(16, self.width(), 22):
            painter.drawLine(x, 12, x, self.height() - 12)
        for y in range(16, self.height(), 22):
            painter.drawLine(12, y, self.width() - 12, y)

        painter.setPen(QPen(QColor(palette.terrain_ridge), 1.4))
        horizon = self.height() - 28
        path = QPainterPath(QPointF(14, horizon))
        path.lineTo(38, horizon - 22)
        path.lineTo(55, horizon - 10)
        path.lineTo(74, horizon - 36)
        path.lineTo(93, horizon - 14)
        path.lineTo(118, horizon - 25)
        painter.drawPath(path)

        horizon_color = QColor(palette.terrain_horizon)
        horizon_color.setAlpha(170)
        painter.setPen(QPen(horizon_color, 1.2))
        painter.drawLine(18, horizon + 8, self.width() - 18, horizon + 8)
        painter.end()


class EmptyState(QWidget):
    """未打开影像时的专业工作台空状态。"""

    openRequested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("EmptyState")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 32, 32, 32)
        layout.setSpacing(14)
        layout.addStretch(1)

        eyebrow = QLabel("影像工作台", self)
        eyebrow.setAlignment(Qt.AlignCenter)
        self.eyebrow_label = eyebrow
        layout.addWidget(eyebrow)

        glyph = TerrainGlyph(self)
        self.glyph = glyph
        glyph_row = QHBoxLayout()
        glyph_row.addStretch(1)
        glyph_row.addWidget(glyph)
        glyph_row.addStretch(1)
        layout.addLayout(glyph_row)

        title = QLabel("尚未打开影像", self)
        title.setAlignment(Qt.AlignCenter)
        self.title_label = title
        layout.addWidget(title)

        subtitle = QLabel("打开本地 GeoTIFF，或先用样例走一遍主路径", self)
        subtitle.setAlignment(Qt.AlignCenter)
        subtitle.setWordWrap(True)
        subtitle.setMaximumWidth(430)
        self.subtitle_label = subtitle
        subtitle_row = QHBoxLayout()
        subtitle_row.addStretch(1)
        subtitle_row.addWidget(subtitle)
        subtitle_row.addStretch(1)
        layout.addLayout(subtitle_row)

        buttons = QHBoxLayout()
        buttons.setSpacing(10)
        buttons.addStretch(1)
        self.open_button = QPushButton("打开影像", self)
        self.open_button.setObjectName("OutlineButton")
        self.open_button.setMinimumWidth(104)
        self.open_button.clicked.connect(self.openRequested.emit)
        buttons.addWidget(self.open_button)

        self.sample_button = QPushButton("样例", self)
        self.sample_button.setObjectName("PrimaryButton")
        self.sample_button.setMinimumWidth(96)
        self.sample_button.setEnabled(False)
        self.sample_button.setToolTip("仓库暂无样例栅格；请打开本地 GeoTIFF。")
        buttons.addWidget(self.sample_button)
        buttons.addStretch(1)
        layout.addLayout(buttons)

        hint = QLabel("支持带地理参考的 GeoTIFF；原始文件只读，不会被覆盖。", self)
        hint.setAlignment(Qt.AlignCenter)
        self.hint_label = hint
        layout.addWidget(hint)
        layout.addStretch(1)
        self.apply_palette(current_palette())

    def apply_palette(self, palette: Palette) -> None:
        """主题切换时刷新空状态里的内联颜色。"""
        self.eyebrow_label.setStyleSheet(
            f"color: {palette.sage}; font-size: 11px; letter-spacing: 2px;"
        )
        self.title_label.setStyleSheet(
            f"color: {palette.text}; font-size: 19px; font-weight: 600;"
        )
        self.subtitle_label.setStyleSheet(
            f"color: {palette.text_muted}; font-size: 12px;"
        )
        self.hint_label.setStyleSheet(
            f"color: {palette.text_faint}; font-size: 11px;"
        )
        self.glyph.update()


class LayerCard(QFrame):
    """左侧图层列表中的一张卡片。"""

    selectRequested = Signal(str)
    visibilityToggled = Signal(str, bool)
    removeRequested = Signal(str)
    roleChanged = Signal(str, str)

    def __init__(
        self,
        layer_id: str,
        name: str,
        subtitle: str,
        *,
        visible: bool = True,
        role: str = "input",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.layer_id = layer_id
        self._selected = False
        self._visible = visible
        self._role = role
        self.setObjectName("LayerCard")
        self.setCursor(Qt.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        # 长文件名在卡片任意处悬停都能看到完整值。
        self.setToolTip(name)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 7, 8, 7)
        layout.setSpacing(7)

        self.eye_button = QPushButton(self)
        self.eye_button.setObjectName("EyeButton")
        self.eye_button.setCheckable(True)
        self.eye_button.setChecked(visible)
        self.eye_button.setFixedSize(22, 22)
        self.eye_button.clicked.connect(self._on_eye_clicked)
        layout.addWidget(self.eye_button, 0, Qt.AlignTop)

        text_box = QVBoxLayout()
        text_box.setContentsMargins(0, 0, 0, 0)
        text_box.setSpacing(2)
        self.name_label = ElidedLabel(name, self)
        self.name_label.setObjectName("LayerName")
        self.name_label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.name_label.setMinimumWidth(40)
        self.subtitle_label = QLabel(subtitle, self)
        self.subtitle_label.setObjectName("LayerSubtitle")
        self.subtitle_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        text_box.addWidget(self.name_label)
        text_box.addWidget(self.subtitle_label)
        layout.addLayout(text_box, 1)

        # 角色只在左侧图层卡片上选择；下拉框自己处理点击，不会触发卡片的选中/拖动。
        self.role_combo = QComboBox(self)
        self.role_combo.setObjectName("CardRoleCombo")
        self.role_combo.setCursor(Qt.ArrowCursor)
        self.role_combo.setFocusPolicy(Qt.StrongFocus)
        self.role_combo.setToolTip("指定该文件在指数计算中的角色")
        self.role_combo.setMinimumWidth(58)
        self.role_combo.setMaximumWidth(78)
        self.role_combo.currentIndexChanged.connect(self._on_role_changed)
        layout.addWidget(self.role_combo, 0, Qt.AlignVCenter)
        self.set_role(role)

        self.set_visible(visible)
        self.set_selected(False)

    @property
    def visible(self) -> bool:
        """图层当前是否可见。"""
        return self._visible

    @property
    def role(self) -> str:
        """图层当前的角色标识。"""
        return self._role

    def set_role(self, role: str) -> None:
        """同步卡片角色下拉框，不触发角色变更信号。"""
        self._role = role
        self.role_combo.blockSignals(True)
        self.role_combo.clear()
        current_index = -1
        for index, (item_role, label) in enumerate(ROLE_LABELS.items()):
            self.role_combo.addItem(label, item_role)
            if item_role == role:
                current_index = index
        if role not in ROLE_LABELS:
            self.role_combo.addItem(role, role)
            current_index = self.role_combo.count() - 1
        if current_index < 0:
            current_index = 0
        self.role_combo.setCurrentIndex(current_index)
        self.role_combo.blockSignals(False)

    def _on_role_changed(self, _index: int) -> None:
        role = self.role_combo.currentData()
        if isinstance(role, str) and role:
            self._role = role
            self.roleChanged.emit(self.layer_id, role)

    def set_subtitle(self, text: str) -> None:
        """更新合成方式字幕。"""
        self.subtitle_label.setText(text)

    def set_selected(self, selected: bool) -> None:
        """切换鼠尾草绿选中态。"""
        self._selected = selected
        self.setProperty("selected", "true" if selected else "false")
        self.style().unpolish(self)
        self.style().polish(self)

    def set_visible(self, visible: bool) -> None:
        """同步眼睛按钮与图层可见性。"""
        self._visible = visible
        self.eye_button.blockSignals(True)
        self.eye_button.setChecked(visible)
        self.eye_button.setText("◉" if visible else "○")
        self.eye_button.setToolTip("隐藏图层" if visible else "显示图层")
        # 不能使用 "visible"：QWidget 自带同名属性，会把按钮自身隐藏。
        self.eye_button.setProperty("layerVisible", "true" if visible else "false")
        self.eye_button.style().unpolish(self.eye_button)
        self.eye_button.style().polish(self.eye_button)
        self.eye_button.blockSignals(False)

    def _on_eye_clicked(self) -> None:
        checked = self.eye_button.isChecked()
        self.set_visible(checked)
        self.visibilityToggled.emit(self.layer_id, checked)

    def contextMenuEvent(self, event: object) -> None:  # noqa: N802 - Qt 命名
        """右键菜单提供显示/隐藏和从列表移除；默认不删除磁盘文件。"""
        menu = QMenu(self)
        toggle = QAction("隐藏图层" if self._visible else "显示图层", menu)
        toggle.triggered.connect(lambda: self._toggle_from_menu(not self._visible))
        menu.addAction(toggle)
        menu.addSeparator()
        remove = QAction("从列表移除（不删除文件）", menu)
        remove.triggered.connect(lambda: self.removeRequested.emit(self.layer_id))
        menu.addAction(remove)
        position = event.globalPos()  # type: ignore[attr-defined]
        menu.exec(position)

    def _toggle_from_menu(self, visible: bool) -> None:
        self.set_visible(visible)
        self.visibilityToggled.emit(self.layer_id, visible)

    def mousePressEvent(self, event: object) -> None:  # noqa: N802 - Qt 命名
        """点击卡片任意空白处即选中图层。"""
        self.selectRequested.emit(self.layer_id)
        super().mousePressEvent(event)  # type: ignore[arg-type]


class PreviewCanvas(QWidget):
    """显示快视图、比例尺与总览定位图的自绘画布。"""

    cursorMoved = Signal(float, float, str)
    cursorLeft = Signal()
    zoomChanged = Signal(float)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(360, 260)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._preview: Preview | None = None
        self._image: QImage | None = None
        self._unit = "m"
        self._zoom = 1.0
        self._pan = QPointF(0.0, 0.0)
        self._dragging = False
        self._drag_last = QPointF()
        self._fit_scale = 1.0

    @property
    def preview(self) -> Preview | None:
        """当前显示的预览。"""
        return self._preview

    @property
    def zoom_percent(self) -> int:
        """相对适应窗口的缩放百分比。"""
        return int(round(self._zoom * 100))

    def set_projected(self, projected: bool, *, geographic: bool = False) -> None:
        """设置比例尺使用米、度还是无单位。"""
        self._unit = "m" if projected else ("°" if geographic else "")
        self.update()

    def set_preview(
        self, preview: Preview, *, projected: bool, geographic: bool = False
    ) -> None:
        """载入快视图并复位到适应窗口。"""
        self._preview = preview
        self._unit = "m" if projected else ("°" if geographic else "")
        self._image = _preview_qimage(preview)
        self.fit_to_window()
        # 有预览时画布始终可拖动平移，用开放手形提示这一行为。
        self.setCursor(Qt.OpenHandCursor)

    def clear_preview(self) -> None:
        """清除画面，回到空背景。"""
        self._preview = None
        self._image = None
        self._zoom = 1.0
        self._pan = QPointF(0.0, 0.0)
        self.setCursor(Qt.ArrowCursor)
        self.update()

    def fit_to_window(self) -> None:
        """让整幅快视图适应画布。"""
        self._zoom = 1.0
        self._pan = QPointF(0.0, 0.0)
        self._recalculate_fit()
        self.zoomChanged.emit(self._zoom)
        self.update()

    def zoom_in(self) -> None:
        """向中心放大一档。"""
        self._set_zoom_around(self._zoom * 1.25, QPointF(self.width() / 2, self.height() / 2))

    def zoom_out(self) -> None:
        """向中心缩小一档。"""
        self._set_zoom_around(self._zoom / 1.25, QPointF(self.width() / 2, self.height() / 2))

    def _recalculate_fit(self) -> None:
        if self._preview is None:
            self._fit_scale = 1.0
            return
        margin = 26.0
        available_w = max(1.0, self.width() - margin * 2)
        available_h = max(1.0, self.height() - margin * 2)
        self._fit_scale = max(
            0.0001,
            min(available_w / self._preview.width, available_h / self._preview.height),
        )

    def _draw_geometry(self) -> tuple[float, QPointF, QRectF]:
        if self._preview is None:
            return 1.0, QPointF(0, 0), QRectF()
        self._recalculate_fit()
        scale = self._fit_scale * self._zoom
        draw_width = self._preview.width * scale
        draw_height = self._preview.height * scale
        origin = QPointF(
            (self.width() - draw_width) / 2 + self._pan.x(),
            (self.height() - draw_height) / 2 + self._pan.y(),
        )
        return scale, origin, QRectF(origin.x(), origin.y(), draw_width, draw_height)

    def _set_zoom_around(self, target_zoom: float, anchor: QPointF) -> None:
        if self._preview is None:
            return
        previous_zoom = self._zoom
        clamped = min(40.0, max(0.08, target_zoom))
        if abs(clamped - previous_zoom) < 1e-6:
            return
        scale, origin, _ = self._draw_geometry()
        image_point = QPointF(
            (anchor.x() - origin.x()) / scale,
            (anchor.y() - origin.y()) / scale,
        )
        self._zoom = clamped
        new_scale = self._fit_scale * self._zoom
        new_origin = QPointF(
            anchor.x() - image_point.x() * new_scale,
            anchor.y() - image_point.y() * new_scale,
        )
        centered_origin = QPointF(
            (self.width() - self._preview.width * new_scale) / 2,
            (self.height() - self._preview.height * new_scale) / 2,
        )
        self._pan = new_origin - centered_origin
        self.zoomChanged.emit(self._zoom)
        self.update()

    def wheelEvent(self, event: object) -> None:  # noqa: N802 - Qt 命名
        """滚轮以光标为中心缩放。"""
        if self._preview is None:
            return
        delta = event.angleDelta().y()  # type: ignore[attr-defined]
        if delta == 0:
            return
        factor = 1.2 if delta > 0 else 1 / 1.2
        self._set_zoom_around(
            self._zoom * factor, QPointF(event.position())  # type: ignore[attr-defined]
        )

    def mousePressEvent(self, event: object) -> None:  # noqa: N802 - Qt 命名
        """按住左键或中键平移画面。"""
        if self._preview is None:
            return
        if event.button() in (Qt.LeftButton, Qt.MiddleButton):  # type: ignore[attr-defined]
            self._dragging = True
            self._drag_last = QPointF(event.position())  # type: ignore[attr-defined]
            self.setCursor(Qt.ClosedHandCursor)

    def mouseMoveEvent(self, event: object) -> None:  # noqa: N802 - Qt 命名
        """拖动平移，并持续报告地理坐标和像元值。"""
        position = QPointF(event.position())  # type: ignore[attr-defined]
        if self._dragging:
            delta = position - self._drag_last
            self._pan += delta
            self._drag_last = position
            self.update()
        self._emit_cursor_position(position)

    def mouseReleaseEvent(self, event: object) -> None:  # noqa: N802 - Qt 命名
        """结束拖动；有预览时恢复开放手形，没有预览时回到箭头。"""
        self._dragging = False
        self.setCursor(
            Qt.OpenHandCursor if self._preview is not None else Qt.ArrowCursor
        )

    def leaveEvent(self, event: object) -> None:  # noqa: N802 - Qt 命名
        """光标离开画布时清除坐标显示。"""
        self.cursorLeft.emit()
        super().leaveEvent(event)  # type: ignore[arg-type]

    def _emit_cursor_position(self, position: QPointF) -> None:
        if self._preview is None:
            return
        scale, origin, _ = self._draw_geometry()
        image_x = int(math.floor((position.x() - origin.x()) / scale))
        image_y = int(math.floor((position.y() - origin.y()) / scale))
        if not (
            0 <= image_x < self._preview.width and 0 <= image_y < self._preview.height
        ):
            self.cursorLeft.emit()
            return
        column = image_x * self._preview.source_width / self._preview.width
        row = image_y * self._preview.source_height / self._preview.height
        try:
            inverse = ~self._preview.source_transform
            geo_x, geo_y = inverse * (column + 0.5, row + 0.5)
        except (TypeError, ValueError):
            geo_x, geo_y = float("nan"), float("nan")

        pixel = self._preview.array[image_y, image_x]
        if self._preview.is_color:
            values = " / ".join(str(int(item)) for item in pixel)
        else:
            values = str(int(pixel))
        self.cursorMoved.emit(float(geo_x), float(geo_y), values)

    def paintEvent(self, event: object) -> None:  # noqa: N802 - Qt 命名
        """绘制当前主题画布、快视图、比例尺与总览图。"""
        palette = current_palette()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        painter.fillRect(self.rect(), QColor(palette.canvas))

        if self._preview is None or self._image is None:
            painter.end()
            return

        scale, origin, draw_rect = self._draw_geometry()
        painter.drawImage(draw_rect, self._image)
        painter.setPen(QPen(QColor(palette.canvas_frame), 1))
        painter.drawRect(draw_rect)

        self._paint_preview_badge(painter, palette)
        self._paint_scale_bar(painter, scale, palette)
        self._paint_minimap(painter, palette)
        painter.end()

    def _paint_preview_badge(self, painter: QPainter, palette: Palette) -> None:
        if self._preview is None:
            return
        text = (
            f"快视图 {self._preview.preview_scale_text} · "
            f"抽稀至 {self._preview.ground_resolution_text}"
        )
        font = QFont(self.font())
        font.setPixelSize(11)
        painter.setFont(font)
        metrics = painter.fontMetrics()
        width = metrics.horizontalAdvance(text) + 20
        rect = QRectF(14, 14, width, 26)
        painter.setPen(Qt.NoPen)
        overlay = QColor(palette.canvas_overlay)
        overlay.setAlpha(215)
        painter.setBrush(overlay)
        painter.drawRoundedRect(rect, 6, 6)
        painter.setPen(QColor(palette.sage_bright))
        painter.drawText(rect, Qt.AlignCenter, text)

    def _paint_scale_bar(
        self, painter: QPainter, scale: float, palette: Palette
    ) -> None:
        if self._preview is None or scale <= 0:
            return
        resolution = max(self._preview.ground_resolution[0], 0.0)
        meters_per_pixel = resolution / scale
        if not math.isfinite(meters_per_pixel) or meters_per_pixel <= 0:
            return
        raw = meters_per_pixel * 110
        exponent = math.floor(math.log10(raw)) if raw > 0 else 0
        base = raw / (10**exponent) if raw > 0 else 1
        if base < 2:
            nice = 1
        elif base < 5:
            nice = 2
        else:
            nice = 5
        distance = nice * (10**exponent)
        bar_width = min(220.0, max(36.0, distance / meters_per_pixel))
        if self._unit == "m":
            if distance >= 1000:
                label = f"{distance / 1000:.1f} km"
            elif distance >= 10:
                label = f"{distance:.0f} m"
            else:
                label = f"{distance:.1f} m"
        elif self._unit == "°":
            label = f"{distance:.3f}°"
        else:
            label = f"{distance:.3g}"

        x = 18.0
        y = float(self.height() - 26)
        font = QFont(self.font())
        font.setPixelSize(11)
        painter.setFont(font)
        painter.setPen(QPen(QColor(palette.scale_tick), 2))
        painter.drawLine(QPointF(x, y), QPointF(x + bar_width, y))
        painter.drawLine(QPointF(x, y - 5), QPointF(x, y + 1))
        painter.drawLine(QPointF(x + bar_width, y - 5), QPointF(x + bar_width, y + 1))
        painter.setPen(QColor(palette.text))
        painter.drawText(
            QRectF(x, y - 22, max(120.0, bar_width + 40), 18),
            Qt.AlignLeft | Qt.AlignVCenter,
            label,
        )

    def _paint_minimap(self, painter: QPainter, palette: Palette) -> None:
        if self._preview is None or self._image is None:
            return
        width = 156.0
        height = max(60.0, width * self._preview.height / self._preview.width)
        height = min(height, 112.0)
        x = self.width() - width - 16
        y = self.height() - height - 16
        frame = QRectF(x, y, width, height)

        painter.setPen(QPen(QColor(palette.minimap_frame), 1))
        minimap_overlay = QColor(palette.canvas_overlay)
        minimap_overlay.setAlpha(210)
        painter.setBrush(minimap_overlay)
        painter.drawRoundedRect(frame.adjusted(-6, -22, 6, 6), 7, 7)

        title_font = QFont(self.font())
        title_font.setPixelSize(10)
        painter.setFont(title_font)
        painter.setPen(QColor(palette.text_faint))
        painter.drawText(
            QRectF(x, y - 19, width, 14), Qt.AlignLeft | Qt.AlignVCenter, "总览"
        )

        painter.setBrush(QColor(palette.canvas_deep))
        painter.setPen(Qt.NoPen)
        painter.drawRect(frame)
        painter.drawImage(frame, self._image)

        scale, origin, _ = self._draw_geometry()
        if scale <= 0:
            return
        visible_left = max(0.0, -origin.x() / scale)
        visible_top = max(0.0, -origin.y() / scale)
        visible_right = min(
            float(self._preview.width), (self.width() - origin.x()) / scale
        )
        visible_bottom = min(
            float(self._preview.height), (self.height() - origin.y()) / scale
        )
        if visible_right <= visible_left or visible_bottom <= visible_top:
            return
        nx = frame.x() + (visible_left / self._preview.width) * frame.width()
        ny = frame.y() + (visible_top / self._preview.height) * frame.height()
        nw = (visible_right - visible_left) / self._preview.width * frame.width()
        nh = (visible_bottom - visible_top) / self._preview.height * frame.height()
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(QColor(palette.sage_bright), 1.2))
        painter.drawRect(QRectF(nx, ny, nw, nh))


class SwipeComparisonView(QWidget):
    """结果与来源的滑动对比视图。

    只使用已经生成好的 :class:`Preview`，在内存中绘制两张快视图，不重新
    读取整幅影像。分割线可左右拖动：左侧显示结果，右侧显示来源。
    """

    HANDLE_WIDTH = 24.0
    HANDLE_HEIGHT = 76.0
    LINE_WIDTH = 3.0
    HIT_TOLERANCE = 16.0

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("SwipeComparisonView")
        self.setMinimumSize(360, 260)
        self.setMouseTracking(True)
        self._left_preview: Preview | None = None
        self._right_preview: Preview | None = None
        self._left_image: QImage | None = None
        self._right_image: QImage | None = None
        self._left_caption = "结果"
        self._right_caption = "来源"
        self._fraction = 0.5
        self._last_rect = QRectF()
        self._dragging = False

    @property
    def split_fraction(self) -> float:
        """左侧结果占画面的比例，0–1。"""
        return self._fraction

    @property
    def is_dragging(self) -> bool:
        """当前是否正在拖动分割线。"""
        return self._dragging

    def set_split_fraction(self, fraction: float) -> None:
        """设置分割线位置，供拖动和测试使用。"""
        self._fraction = min(0.95, max(0.05, float(fraction)))
        if self._dragging:
            self.setCursor(Qt.SizeHorCursor)
        else:
            split_x, _ = self.split_geometry()
            self._update_split_cursor(split_x)
        self.update()

    def split_x(self) -> float:
        """返回分割线在当前控件坐标中的 x 位置。"""
        rect = self._last_rect if self._last_rect.width() > 0 else self._image_rect()
        return rect.x() + rect.width() * self._fraction

    def split_geometry(self) -> tuple[float, QRectF]:
        """返回分割线 x 与可见手柄矩形，供测试与命中检测复用。"""
        rect = self._last_rect if self._last_rect.width() > 0 else self._image_rect()
        split_x = rect.x() + rect.width() * self._fraction
        handle = QRectF(
            split_x - self.HANDLE_WIDTH / 2,
            rect.center().y() - self.HANDLE_HEIGHT / 2,
            self.HANDLE_WIDTH,
            self.HANDLE_HEIGHT,
        )
        return split_x, handle

    def handle_rect(self) -> QRectF:
        """返回当前可见分割手柄的矩形。"""
        return self.split_geometry()[1]

    def _hit_split(self, position: object) -> bool:
        """光标是否落在分割线或手柄附近。"""
        split_x, handle = self.split_geometry()
        point = position.position() if hasattr(position, "position") else position
        x = float(point.x())  # type: ignore[attr-defined]
        y = float(point.y())  # type: ignore[attr-defined]
        return (
            handle.adjusted(
                -self.HIT_TOLERANCE, -self.HIT_TOLERANCE, self.HIT_TOLERANCE, self.HIT_TOLERANCE
            ).contains(QPointF(x, y))
            or abs(x - split_x) <= self.HIT_TOLERANCE
        )

    def _update_split_cursor(self, x: float) -> None:
        """在分割线附近显示水平拖动光标。"""
        split_x, _ = self.split_geometry()
        self.setCursor(Qt.SizeHorCursor if abs(x - split_x) <= self.HIT_TOLERANCE else Qt.ArrowCursor)

    def set_pair(
        self,
        left: Preview,
        right: Preview,
        *,
        left_caption: str,
        right_caption: str,
        left_projected: bool = False,
        right_projected: bool = False,
        left_geographic: bool = False,
        right_geographic: bool = False,
    ) -> None:
        """载入左右快视图；投影参数保留以兼容分屏视图的调用方式。"""
        self._left_preview = left
        self._right_preview = right
        self._left_image = _preview_qimage(left)
        self._right_image = _preview_qimage(right)
        self._left_caption = left_caption
        self._right_caption = right_caption
        self.update()

    def clear(self) -> None:
        """清空两张快视图。"""
        self._left_preview = None
        self._right_preview = None
        self._left_image = None
        self._right_image = None
        self._left_caption = "结果"
        self._right_caption = "来源"
        self._fraction = 0.5
        self.update()

    def _image_rect(self) -> QRectF:
        if self._left_image is None or self._right_image is None:
            return QRectF()
        margin = 22.0
        available_w = max(1.0, self.width() - margin * 2)
        available_h = max(1.0, self.height() - margin * 2)
        width = max(1, self._left_image.width())
        height = max(1, self._left_image.height())
        scale = min(available_w / width, available_h / height)
        draw_w = width * scale
        draw_h = height * scale
        return QRectF(
            (self.width() - draw_w) / 2,
            (self.height() - draw_h) / 2,
            draw_w,
            draw_h,
        )

    def mousePressEvent(self, event: object) -> None:  # noqa: N802 - Qt 命名
        """按在分割线或手柄上时开始拖动。"""
        if event.button() == Qt.LeftButton and self._hit_split(event):  # type: ignore[attr-defined]
            self._dragging = True
            self.setCursor(Qt.SizeHorCursor)
            self._move_split(event.position().x())  # type: ignore[attr-defined]

    def mouseMoveEvent(self, event: object) -> None:  # noqa: N802 - Qt 命名
        """拖动时持续更新分割线，未按下时只切换悬停光标。"""
        x = event.position().x()  # type: ignore[attr-defined]
        if self._dragging:
            self._move_split(x)
        else:
            self._update_split_cursor(x)

    def mouseReleaseEvent(self, event: object) -> None:  # noqa: N802 - Qt 命名
        """结束拖动并恢复悬停光标。"""
        if event.button() == Qt.LeftButton:  # type: ignore[attr-defined]
            self._dragging = False
            self._update_split_cursor(event.position().x())  # type: ignore[attr-defined]

    def leaveEvent(self, event: object) -> None:  # noqa: N802 - Qt 命名
        """光标离开时恢复普通指针。"""
        if not self._dragging:
            self.setCursor(Qt.ArrowCursor)
        super().leaveEvent(event)  # type: ignore[arg-type]

    def _move_split(self, x: float) -> None:
        rect = self._last_rect if self._last_rect.width() > 0 else self._image_rect()
        if rect.width() <= 0:
            return
        self.set_split_fraction((x - rect.x()) / rect.width())

    def paintEvent(self, event: object) -> None:  # noqa: N802 - Qt 命名
        """绘制右侧底图，再按分割线裁切左侧结果，并画出分割手柄。"""
        palette = current_palette()
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(palette.canvas))
        if (
            self._left_image is None
            or self._right_image is None
            or self._left_preview is None
            or self._right_preview is None
        ):
            painter.end()
            return
        rect = self._image_rect()
        # 影像使用不透明合成与整数对齐绘制，避免当前主题画布在平滑缩放或裁剪边缘
        # 混进像素，导致整幅滑动对比比单幅预览、分屏明显偏暗。
        image_rect = QRectF(rect.toAlignedRect())
        self._last_rect = image_rect
        painter.setRenderHint(QPainter.Antialiasing, False)
        painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
        painter.setCompositionMode(QPainter.CompositionMode_Source)
        painter.drawImage(image_rect, self._right_image)

        split_x, handle = self.split_geometry()
        painter.save()
        painter.setClipRect(
            QRectF(
                image_rect.x(),
                image_rect.y(),
                split_x - image_rect.x(),
                image_rect.height(),
            )
        )
        painter.drawImage(image_rect, self._left_image)
        painter.restore()

        # 手柄、分割线和标题条仍可覆盖在影像上，但不给整幅影像加半透明遮罩。
        painter.setCompositionMode(QPainter.CompositionMode_SourceOver)
        painter.setRenderHint(QPainter.Antialiasing, True)
        line_backdrop = QColor(palette.canvas_overlay)
        line_backdrop.setAlpha(190)
        painter.setPen(QPen(line_backdrop, self.LINE_WIDTH + 2))
        painter.drawLine(QPointF(split_x, image_rect.y()), QPointF(split_x, image_rect.bottom()))
        painter.setPen(QPen(QColor(palette.sage_bright), self.LINE_WIDTH))
        painter.drawLine(QPointF(split_x, image_rect.y()), QPointF(split_x, image_rect.bottom()))
        handle_backdrop = QColor(palette.canvas_overlay)
        handle_backdrop.setAlpha(235)
        painter.setBrush(handle_backdrop)
        painter.setPen(QPen(QColor(palette.sage_bright), 2))
        painter.drawRoundedRect(handle, 10, 10)
        painter.setPen(QColor(palette.sage_bright))
        handle_font = QFont(self.font())
        handle_font.setPixelSize(13)
        handle_font.setBold(True)
        painter.setFont(handle_font)
        painter.drawText(handle, Qt.AlignCenter, "◂ ▸")

        painter.setPen(QPen(QColor(palette.canvas_frame), 1))
        painter.setBrush(Qt.NoBrush)
        painter.drawRect(image_rect)
        self._paint_caption(painter, image_rect, left=True, palette=palette)
        self._paint_caption(painter, image_rect, left=False, palette=palette)
        painter.end()

    def _paint_caption(
        self, painter: QPainter, rect: QRectF, *, left: bool, palette: Palette
    ) -> None:
        text = self._left_caption if left else self._right_caption
        font = QFont(self.font())
        font.setPixelSize(11)
        painter.setFont(font)
        metrics = painter.fontMetrics()
        width = metrics.horizontalAdvance(text) + 18
        x = rect.x() + 12 if left else rect.right() - width - 12
        box = QRectF(x, rect.y() + 12, width, 24)
        painter.setPen(Qt.NoPen)
        caption_backdrop = QColor(palette.canvas_overlay)
        caption_backdrop.setAlpha(210)
        painter.setBrush(caption_backdrop)
        painter.drawRoundedRect(box, 6, 6)
        painter.setPen(QColor(palette.sage_bright))
        painter.drawText(box, Qt.AlignCenter, text)


def _preview_qimage(preview: Preview) -> QImage:
    """把内存中的快视图转成完全不透明的 QImage，不重新读取源栅格。

    统一转成 32 位不透明格式，避免深色画布在平滑缩放或裁切时混入影像像素。
    单幅预览与滑动对比共用这一转换，保证两者亮度一致。
    """
    array = np.ascontiguousarray(preview.array)
    if preview.is_color:
        height, width = array.shape[:2]
        image = QImage(
            array.data, width, height, width * 3, QImage.Format_RGB888
        ).copy()
    else:
        height, width = array.shape[:2]
        image = QImage(
            array.data, width, height, width, QImage.Format_Grayscale8
        ).copy()
    if image.format() != QImage.Format_ARGB32_Premultiplied:
        image = image.convertToFormat(QImage.Format_ARGB32_Premultiplied)
    return image


class ComparisonView(QWidget):
    """结果与来源的对比视图，保留左右分屏并增加滑动模式。

    左右两侧各自复用 :class:`PreviewCanvas`；滑动模式复用同一组快视图。
    两种模式都不会为对比重新读取整幅影像。默认仍为分屏。
    """

    MODE_SPLIT = "split"
    MODE_SWIPE = "swipe"

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._mode = self.MODE_SPLIT
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.stack = QStackedWidget(self)
        self.split_page = QWidget(self.stack)
        split_layout = QVBoxLayout(self.split_page)
        split_layout.setContentsMargins(0, 0, 0, 0)
        split_layout.setSpacing(0)

        self.splitter = QSplitter(Qt.Horizontal, self.split_page)
        self.splitter.setObjectName("CompareSplitter")
        self.splitter.setChildrenCollapsible(False)
        self.splitter.setHandleWidth(8)

        left_panel = QWidget(self.splitter)
        left_layout = QVBoxLayout(left_panel)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(0)
        self.left_label = QLabel("结果", left_panel)
        self.left_label.setObjectName("CompareCaption")
        left_layout.addWidget(self.left_label)
        self.left_canvas = PreviewCanvas(left_panel)
        left_layout.addWidget(self.left_canvas, 1)

        right_panel = QWidget(self.splitter)
        right_layout = QVBoxLayout(right_panel)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(0)
        self.right_label = QLabel("来源", right_panel)
        self.right_label.setObjectName("CompareCaption")
        right_layout.addWidget(self.right_label)
        self.right_canvas = PreviewCanvas(right_panel)
        right_layout.addWidget(self.right_canvas, 1)

        self.splitter.addWidget(left_panel)
        self.splitter.addWidget(right_panel)
        self.splitter.setStretchFactor(0, 1)
        self.splitter.setStretchFactor(1, 1)
        split_layout.addWidget(self.splitter)

        self.swipe_view = SwipeComparisonView(self.stack)
        self.stack.addWidget(self.split_page)
        self.stack.addWidget(self.swipe_view)
        self.stack.setCurrentWidget(self.split_page)
        layout.addWidget(self.stack)

    @property
    def mode(self) -> str:
        """当前对比模式：``split`` 或 ``swipe``。"""
        return self._mode

    @property
    def swipe_mode(self) -> bool:
        """是否处于滑动对比模式。"""
        return self._mode == self.MODE_SWIPE

    @property
    def split_mode(self) -> bool:
        """是否处于左右分屏模式。"""
        return self._mode == self.MODE_SPLIT

    def set_mode(self, mode: str) -> None:
        """在分屏与滑动之间切换；未知模式保持分屏。"""
        if mode not in {self.MODE_SPLIT, self.MODE_SWIPE}:
            mode = self.MODE_SPLIT
        self._mode = mode
        self.stack.setCurrentWidget(
            self.swipe_view if mode == self.MODE_SWIPE else self.split_page
        )

    def set_pair(
        self,
        left: Preview,
        right: Preview,
        *,
        left_caption: str,
        right_caption: str,
        left_projected: bool,
        right_projected: bool,
        left_geographic: bool = False,
        right_geographic: bool = False,
    ) -> None:
        """载入左右快视图并复位适应窗口。"""
        self.left_label.setText(left_caption)
        self.right_label.setText(right_caption)
        self.left_canvas.set_preview(
            left, projected=left_projected, geographic=left_geographic
        )
        self.right_canvas.set_preview(
            right, projected=right_projected, geographic=right_geographic
        )
        self.swipe_view.set_pair(
            left,
            right,
            left_caption=left_caption,
            right_caption=right_caption,
            left_projected=left_projected,
            right_projected=right_projected,
            left_geographic=left_geographic,
            right_geographic=right_geographic,
        )

    def clear(self) -> None:
        """清空对比画面。"""
        self.left_canvas.clear_preview()
        self.right_canvas.clear_preview()
        self.left_label.setText("结果")
        self.right_label.setText("来源")
        self.swipe_view.clear()
        self.set_mode(self.MODE_SPLIT)
