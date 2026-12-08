"""画布上方工具栏：导航分段、合并下拉、对比组与靠右导出。"""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QEvent, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QMouseEvent  # noqa: E402
from PySide6.QtWidgets import QFrame, QLabel, QPushButton  # noqa: E402

from rs_agent.desktop.main_window import MainWindow  # noqa: E402
from rs_agent.desktop.theme import (  # noqa: E402
    DEFAULT_THEME_ID,
    PALETTES,
    apply_application_style,
    current_palette,
    stylesheet_for,
)
from tests.raster_factory import write_tif  # noqa: E402


def _toolbar_qss(palette: object) -> str:
    """截取工具栏相关的 QSS 片段，便于检查是否只用了色板令牌。"""
    sheet = stylesheet_for(palette)  # type: ignore[arg-type]
    start = sheet.index("#PreviewToolbar {")
    end = sheet.index("#StatusBar {", start)
    return sheet[start:end]


def _qss_rule(qss: str, selector: str) -> str:
    """取出某个选择器的第一条规则，便于检查容器铬与子控件样式。"""
    pattern = re.compile(r"(?m)^" + re.escape(selector) + r" \{(?P<body>.*?)\}", re.S)
    match = pattern.search(qss)
    assert match is not None, selector
    return match.group("body")


def _prepare(qapp: object, config_dir: Path) -> None:
    apply_application_style(  # type: ignore[arg-type]
        qapp, DEFAULT_THEME_ID, config_dir=config_dir
    )


def _write_four_band(path: Path) -> None:
    data = np.arange(4 * 60 * 80, dtype=np.uint16).reshape(4, 60, 80)
    write_tif(path, data)


def _mouse_event(
    event_type: object,
    position: QPointF,
    button: object,
    buttons: object,
) -> QMouseEvent:
    """构造画布鼠标事件，直接验证拖动逻辑，不依赖真实窗口系统。"""
    return QMouseEvent(
        event_type,  # type: ignore[arg-type]
        position,
        position,
        position,
        button,  # type: ignore[arg-type]
        buttons,  # type: ignore[arg-type]
        Qt.NoModifier,
    )


def test_navigation_controls_share_segmented_container(
    tmp_path: Path, qapp: object
) -> None:
    """导航段只剩缩小/放大/适应；有预览时拖动画布仍可平移。"""
    config_dir = tmp_path / "config"
    _prepare(qapp, config_dir)
    window = MainWindow(workspace_root=tmp_path / "workspace")
    try:
        assert window.nav_group.objectName() == "ToolbarSegment"
        assert not hasattr(window, "pan_button")

        nav_buttons = window.nav_group.findChildren(QPushButton)
        assert {button.text() for button in nav_buttons} == {"－", "＋", "适应"}
        assert "平移" not in {button.text() for button in nav_buttons}
        for button in (
            window.zoom_out_button,
            window.zoom_in_button,
            window.fit_button,
        ):
            assert button.parent() is window.nav_group
            assert button.objectName() == "ToolButton"

        # 「平移」右侧的段内竖线一并删除，只剩三个按钮之间的两条。
        separators = window.nav_group.findChildren(
            QFrame, "ToolbarSegmentDivider"
        )
        assert len(separators) == 2

        palette = current_palette()
        toolbar_qss = _toolbar_qss(palette)
        assert "QFrame#ToolbarSegment" in toolbar_qss
        assert palette.sage_wash in toolbar_qss
        assert palette.sage_dark in toolbar_qss
        assert palette.panel_raised in toolbar_qss

        # 还没有预览时，不应因为旧的「默认选中平移」而显示开放手形。
        assert window.canvas.cursor().shape() != Qt.OpenHandCursor

        # 打开影像后，左键按下、移动、松开仍然平移画面，并保持手形光标。
        source = tmp_path / "nav.tif"
        data = np.linspace(0, 1000, 60 * 80, dtype=np.float32).reshape(1, 60, 80)
        write_tif(source, data)
        window.resize(900, 700)
        window.show()
        qapp.processEvents()  # type: ignore[attr-defined]
        window.open_raster(source)
        qapp.processEvents()  # type: ignore[attr-defined]

        canvas = window.canvas
        assert canvas.cursor().shape() == Qt.OpenHandCursor
        start = QPointF(40.0, 40.0)
        end = QPointF(76.0, 65.0)
        canvas.mousePressEvent(
            _mouse_event(QEvent.MouseButtonPress, start, Qt.LeftButton, Qt.LeftButton)
        )
        assert canvas.cursor().shape() == Qt.ClosedHandCursor
        canvas.mouseMoveEvent(
            _mouse_event(QEvent.MouseMove, end, Qt.NoButton, Qt.LeftButton)
        )
        canvas.mouseReleaseEvent(
            _mouse_event(QEvent.MouseButtonRelease, end, Qt.LeftButton, Qt.NoButton)
        )
        assert canvas._pan == end - start
        assert canvas.cursor().shape() == Qt.OpenHandCursor
        assert canvas.cursor().shape() != Qt.ArrowCursor
    finally:
        window.close()


def test_compare_group_reuses_segmented_container(
    tmp_path: Path, qapp: object
) -> None:
    """对比与分屏共用一个一段式圆角底，组内只有细竖线、没有独立按钮框。"""
    _prepare(qapp, tmp_path / "config")
    window = MainWindow(workspace_root=tmp_path / "workspace")
    try:
        assert window.compare_group.objectName() == "ToolbarSegment"
        assert window.compare_button.parent() is window.compare_group
        assert window.compare_mode_combo.parent() is window.compare_group

        layout = window.compare_group.layout()
        assert layout.spacing() == 0
        assert layout.contentsMargins().left() == 2
        assert layout.contentsMargins().right() == 2
        separators = window.compare_group.findChildren(
            QFrame, "ToolbarSegmentDivider"
        )
        assert len(separators) == 1
        assert window.compare_button.objectName() == "ToolButton"

        palette = current_palette()
        toolbar_qss = _toolbar_qss(palette)
        container = _qss_rule(toolbar_qss, "#PreviewToolbar QFrame#ToolbarSegment")
        assert palette.panel_raised in container
        assert f"1px solid {palette.border}" in container
        assert "border-radius: 7px" in container

        # 旧的分组容器与子控件独立按钮样式已移除，组内下拉透明且无边框。
        assert "ToolbarCompareGroup" not in toolbar_qss
        assert "QPushButton#ToolbarCompareButton" not in toolbar_qss
        combo = _qss_rule(
            toolbar_qss,
            "#PreviewToolbar QFrame#ToolbarSegment QComboBox#ToolbarCompareCombo",
        )
        assert "background: transparent" in combo
        assert "border: 1px solid transparent" in combo

        # 「对比」选中态沿用导航段浅洗，并完全引用当前色板令牌。
        checked = _qss_rule(
            toolbar_qss,
            "#PreviewToolbar QFrame#ToolbarSegment QPushButton#ToolButton:checked",
        )
        assert palette.sage_wash in checked
        assert palette.sage_dark in checked
        assert palette.sage_bright in checked
    finally:
        window.close()


def test_toolbar_has_no_separate_stretch_or_bands_label(
    tmp_path: Path, qapp: object
) -> None:
    """「拉伸」「波段」前缀已收进下拉，不再单列标签。"""
    _prepare(qapp, tmp_path / "config")
    window = MainWindow(workspace_root=tmp_path / "workspace")
    try:
        assert not hasattr(window, "stretch_label")
        assert not hasattr(window, "bands_label")

        toolbar = window.center_panel.findChild(QFrame, "PreviewToolbar")
        assert toolbar is not None
        label_texts = {label.text() for label in toolbar.findChildren(QLabel)}
        assert "拉伸" not in label_texts
        assert "波段" not in label_texts
    finally:
        window.close()


def test_stretch_combo_keeps_prefix_and_rebuilds_preview(
    tmp_path: Path, qapp: object
) -> None:
    """拉伸下拉关闭态带「拉伸 · 」前缀，切换区间后预览仍按新分位重建。"""
    _prepare(qapp, tmp_path / "config")
    source = tmp_path / "stretch.tif"
    data = np.linspace(0, 1000, 60 * 80, dtype=np.float32).reshape(1, 60, 80)
    write_tif(source, data)

    window = MainWindow(workspace_root=tmp_path / "workspace")
    try:
        assert window.stretch_combo.currentText() == "拉伸 · 线性 2–98%"
        assert window.stretch_combo.currentText().startswith("拉伸 · ")

        window.open_raster(source)
        assert window.current_preview is not None
        assert window.current_preview.percentiles == (2.0, 98.0)

        index = window._find_stretch_index((5.0, 95.0))
        assert index >= 0
        window.stretch_combo.setCurrentIndex(index)
        qapp.processEvents()  # type: ignore[attr-defined]

        assert window.current_preview is not None
        assert window.current_preview.percentiles == (5.0, 95.0)
        assert window.stretch_combo.currentText() == "拉伸 · 线性 5–95%"
    finally:
        window.close()


def test_bands_combo_lists_real_compositions_without_label(
    tmp_path: Path, qapp: object
) -> None:
    """波段下拉仍按真实波段生成合成文案，关闭态直接显示当前合成。"""
    _prepare(qapp, tmp_path / "config")
    source = tmp_path / "four.tif"
    _write_four_band(source)

    window = MainWindow(workspace_root=tmp_path / "workspace")
    try:
        window.open_raster(source)
        texts = [
            window.bands_combo.itemText(index)
            for index in range(window.bands_combo.count())
        ]
        assert "灰度 · B1" in texts
        assert "多波段 RGB 回退 · B1-B2-B3" in texts
        assert "假彩色 · B4-B3-B2" in texts
        assert "B5" not in " ".join(texts)
        assert window.bands_combo.currentText() == "多波段 RGB 回退 · B1-B2-B3"

        index = window._find_bands_index((4, 3, 2))
        assert index >= 0
        window.bands_combo.setCurrentIndex(index)
        qapp.processEvents()  # type: ignore[attr-defined]
        assert window.current_preview is not None
        assert window.current_preview.bands == (4, 3, 2)
        assert window.bands_combo.currentText() == "假彩色 · B4-B3-B2"

        # 自定义合成仍保留三个波段框，并继续驱动预览重建。
        window.show()
        qapp.processEvents()  # type: ignore[attr-defined]
        window.bands_combo.setCurrentIndex(window.bands_combo.count() - 1)
        qapp.processEvents()  # type: ignore[attr-defined]
        assert window.band_spins_group.isVisible()
        assert all(spin.isVisible() for spin in window.band_spins)
        window.band_spins[2].setValue(1)
        qapp.processEvents()  # type: ignore[attr-defined]
        assert window.current_preview is not None
        assert window.current_preview.bands == tuple(
            spin.value() for spin in window.band_spins
        )
    finally:
        window.close()


def test_toolbar_grouping_and_right_aligned_export(
    tmp_path: Path, qapp: object
) -> None:
    """导航、拉伸、波段、对比组从左排开，导出隔着大段留白单独靠右。"""
    _prepare(qapp, tmp_path / "config")
    window = MainWindow(workspace_root=tmp_path / "workspace")
    try:
        window.resize(1440, 900)
        window.show()
        qapp.processEvents()  # type: ignore[attr-defined]
        qapp.processEvents()  # type: ignore[attr-defined]

        toolbar = window.center_panel.findChild(QFrame, "PreviewToolbar")
        assert toolbar is not None
        assert window.compare_group.objectName() == "ToolbarSegment"
        assert window.compare_button.parent() is window.compare_group
        assert window.compare_mode_combo.parent() is window.compare_group
        assert window.export_button.parent() is toolbar
        assert window.export_button.parent() is not window.compare_group

        nav = window.nav_group.geometry()
        stretch = window.stretch_combo.geometry()
        bands = window.bands_combo.geometry()
        compare = window.compare_group.geometry()
        export = window.export_button.geometry()

        assert nav.left() < stretch.left() < bands.left() < compare.left()
        assert export.left() > compare.right()
        group_gap = stretch.left() - nav.right()
        export_gap = export.left() - compare.right()
        assert group_gap > 0
        # 对比组与导出之间由 addStretch 拉开，明显大于普通组间距。
        assert export_gap > group_gap * 1.5
        assert export_gap >= 16
        assert abs(toolbar.rect().right() - export.right()) <= 12
    finally:
        window.close()


@pytest.mark.parametrize("theme_id", tuple(PALETTES))
def test_toolbar_qss_uses_each_palette_tokens(theme_id: str) -> None:
    """四套外观的工具栏分别引用当前色板，不沿用默认深色。"""
    palette = PALETTES[theme_id]
    toolbar_qss = _toolbar_qss(palette)
    assert toolbar_qss
    assert palette.panel_raised in toolbar_qss
    assert palette.sage_wash in toolbar_qss
    assert palette.sage_dark in toolbar_qss
    assert palette.sage_bright in toolbar_qss
    assert palette.border in toolbar_qss
    if theme_id != DEFAULT_THEME_ID:
        default_palette = PALETTES[DEFAULT_THEME_ID]
        assert default_palette.panel_raised not in toolbar_qss
        assert default_palette.sage_wash not in toolbar_qss
