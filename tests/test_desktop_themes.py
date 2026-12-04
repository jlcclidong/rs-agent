"""桌面外观：默认色板、运行时切换、用户偏好与画布跟随。"""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("PySide6")

from PySide6.QtGui import QColor  # noqa: E402

from rs_agent.desktop.appearance import (  # noqa: E402
    appearance_path,
    load_theme_preference,
)
from rs_agent.desktop.canvas import (  # noqa: E402
    PreviewCanvas,
    SwipeComparisonView,
)
from rs_agent.desktop.main_window import MainWindow  # noqa: E402
from rs_agent.desktop.theme import (  # noqa: E402
    CANVAS,
    CHROME,
    DEFAULT_THEME_ID,
    PALETTES,
    STYLESHEET,
    apply_application_style,
    current_palette,
    current_theme_id,
    set_current_palette,
    stylesheet_for,
    switch_application_theme,
)


def _restore_default(qapp: object, config_dir: Path) -> None:
    apply_application_style(qapp, DEFAULT_THEME_ID, config_dir=config_dir)  # type: ignore[arg-type]


def test_default_theme_keeps_sage_workspace_colors() -> None:
    """默认仍是原有的深色鼠尾草工作台，模块级别名不变。"""
    palette = PALETTES[DEFAULT_THEME_ID]
    assert palette.name == "鼠尾草工作台"
    assert palette.sage == "#8FA88D"
    assert palette.chrome == CHROME
    assert palette.canvas == CANVAS
    assert f"background: {CHROME}" in STYLESHEET
    assert f"background: {CANVAS}" in STYLESHEET
    assert stylesheet_for(palette) == STYLESHEET


def test_theme_switch_changes_palette_stylesheet_and_canvas(
    tmp_path: Path, qapp: object
) -> None:
    """切换主题后色板、样式表和自绘画布填充一起变化。"""
    try:
        palette = apply_application_style(  # type: ignore[arg-type]
            qapp, "slate", config_dir=tmp_path
        )
        assert palette is PALETTES["slate"]
        assert current_theme_id() == "slate"
        assert current_palette().canvas != CANVAS
        assert current_palette().sage != PALETTES[DEFAULT_THEME_ID].sage
        assert qapp.styleSheet() == stylesheet_for(palette)  # type: ignore[attr-defined]
        assert f"background: {palette.canvas}" in qapp.styleSheet()  # type: ignore[attr-defined]

        expected = QColor(palette.canvas).name()
        canvas = PreviewCanvas()
        swipe = SwipeComparisonView()
        try:
            canvas.resize(420, 300)
            swipe.resize(420, 300)
            canvas.show()
            swipe.show()
            qapp.processEvents()  # type: ignore[attr-defined]
            canvas.repaint()
            swipe.repaint()
            assert canvas.grab().toImage().pixelColor(4, 4).name() == expected
            assert swipe.grab().toImage().pixelColor(4, 4).name() == expected
        finally:
            canvas.close()
            swipe.close()
    finally:
        _restore_default(qapp, tmp_path)


def test_theme_preference_round_trip_and_invalid_fallback(
    tmp_path: Path, qapp: object
) -> None:
    """偏好写入临时目录后可读回；非法值回退默认主题。"""
    config_dir = tmp_path / "user-config"
    try:
        switch_application_theme(  # type: ignore[arg-type]
            qapp, "contrast", config_dir=config_dir
        )
        assert load_theme_preference(config_dir) == "contrast"

        # 先回到默认，再只通过读取偏好恢复，模拟重启。
        set_current_palette(DEFAULT_THEME_ID)
        palette = apply_application_style(qapp, config_dir=config_dir)  # type: ignore[arg-type]
        assert palette is PALETTES["contrast"]
        assert current_theme_id() == "contrast"

        path = appearance_path(config_dir)
        path.write_text('{"theme": "不存在的主题"}\n', encoding="utf-8")
        palette = apply_application_style(qapp, config_dir=config_dir)  # type: ignore[arg-type]
        assert palette.theme_id == DEFAULT_THEME_ID
    finally:
        _restore_default(qapp, config_dir)


def test_view_menu_lists_chinese_appearance_names_and_switches(
    tmp_path: Path, qapp: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    """「视图 → 外观」列出全部中文名称，选择后立即切换并保存。"""
    config_dir = tmp_path / "config"
    monkeypatch.setenv("RSAGENT_CONFIG_DIR", str(config_dir))
    _restore_default(qapp, config_dir)
    window = MainWindow(
        workspace_root=tmp_path / "workspace",
        appearance_config_dir=config_dir,
    )
    try:
        names = [action.text() for action in window.appearance_actions.values()]
        assert set(names) == {palette.name for palette in PALETTES.values()}
        assert all(
            any("\u4e00" <= char <= "\u9fff" for char in name) for name in names
        )
        assert window.appearance_actions[DEFAULT_THEME_ID].isChecked()

        window.appearance_actions["light"].trigger()
        qapp.processEvents()  # type: ignore[attr-defined]
        assert current_theme_id() == "light"
        assert window.appearance_actions["light"].isChecked()
        assert load_theme_preference(config_dir) == "light"
        assert "background: #F2F4EF" in qapp.styleSheet()  # type: ignore[attr-defined]
        # 已打开窗口里的内联颜色也必须换成浅色板，而不是残留默认鼠尾草深色。
        light = PALETTES["light"]
        assert light.text in window.empty_state.title_label.styleSheet()
        assert light.sage in window.title_bar.mark_label.styleSheet()
        # 工具栏不再有单独的拉伸/波段标签，样式表必须跟随浅色板，不沿用默认深色。
        light_sheet = stylesheet_for(light)
        start = light_sheet.index("#PreviewToolbar {")
        end = light_sheet.index("#StatusBar {", start)
        toolbar_qss = light_sheet[start:end]
        default_start = STYLESHEET.index("#PreviewToolbar {")
        default_end = STYLESHEET.index("#StatusBar {", default_start)
        assert toolbar_qss != STYLESHEET[default_start:default_end]
        assert light.panel_raised in toolbar_qss
        assert light.sage_wash in toolbar_qss
        default_palette = PALETTES[DEFAULT_THEME_ID]
        assert default_palette.panel_raised not in toolbar_qss
        assert default_palette.sage_wash not in toolbar_qss
    finally:
        window.close()
        _restore_default(qapp, config_dir)
