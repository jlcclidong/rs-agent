"""桌面工作站的配色、字体、可切换样式表与当前色板。

默认色板仍是低饱和鼠尾草绿深色工作台；另外提供石板青灰、高对比夜色和
浅色工作台。模块级 ``SAGE``、``CHROME``、``CANVAS``、``STYLESHEET`` 等
继续代表默认主题，避免破坏既有导入；绘制与运行时切换统一读取
:func:`current_palette`。用户选择通过 :mod:`rs_agent.desktop.appearance`
保存在用户配置目录，不进入任务工作区或项目 ``.env``。
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PySide6.QtGui import QFont, QFontDatabase
from PySide6.QtWidgets import QAbstractItemView, QApplication

from rs_agent.desktop.appearance import (
    load_theme_preference,
    save_theme_preference,
)

BODY_FONT_FAMILIES = [
    "Noto Sans CJK SC",
    "Noto Sans CJK JP",
    "Noto Sans SC",
    "Microsoft YaHei UI",
    "Microsoft YaHei",
    "Segoe UI",
    "Noto Sans",
    "DejaVu Sans",
]


@dataclass(frozen=True)
class Palette:
    """一套完整工作台色板；画布内联绘制也共用这些颜色。"""

    theme_id: str
    name: str
    sage: str
    sage_bright: str
    sage_dark: str
    sage_wash: str
    background: str
    chrome: str
    panel: str
    panel_raised: str
    border: str
    text: str
    text_muted: str
    text_faint: str
    canvas: str
    on_accent: str
    danger: str
    canvas_frame: str
    canvas_overlay: str
    canvas_deep: str
    scale_tick: str
    terrain_grid: str
    terrain_ridge: str
    terrain_horizon: str
    minimap_frame: str


DEFAULT_THEME_ID = "sage"

PALETTES: dict[str, Palette] = {
    "sage": Palette(
        theme_id="sage",
        name="鼠尾草工作台",
        sage="#8FA88D",
        sage_bright="#A8BEA4",
        sage_dark="#4E624D",
        sage_wash="#33402F",
        background="#171916",
        chrome="#20231F",
        panel="#242722",
        panel_raised="#2A2E28",
        border="#383D35",
        text="#E4E8DF",
        text_muted="#9AA294",
        text_faint="#737B6D",
        canvas="#121411",
        on_accent="#182016",
        danger="#7A3B36",
        canvas_frame="#40463D",
        canvas_overlay="#141613",
        canvas_deep="#080908",
        scale_tick="#E4E8DF",
        terrain_grid="#383D35",
        terrain_ridge="#5D6D59",
        terrain_horizon="#8FA88D",
        minimap_frame="#42483E",
    ),
    "slate": Palette(
        theme_id="slate",
        name="石板青灰",
        sage="#79B8C9",
        sage_bright="#A3D8E5",
        sage_dark="#3E6D7D",
        sage_wash="#1E3540",
        background="#121820",
        chrome="#1A222C",
        panel="#1F2833",
        panel_raised="#26313D",
        border="#35424F",
        text="#E6ECF3",
        text_muted="#9DA9B7",
        text_faint="#73808F",
        canvas="#0E1319",
        on_accent="#0A171C",
        danger="#89423C",
        canvas_frame="#3A4552",
        canvas_overlay="#0B1016",
        canvas_deep="#05080B",
        scale_tick="#E6ECF3",
        terrain_grid="#35424F",
        terrain_ridge="#4E6373",
        terrain_horizon="#79B8C9",
        minimap_frame="#374654",
    ),
    "contrast": Palette(
        theme_id="contrast",
        name="高对比夜色",
        sage="#F2B45C",
        sage_bright="#FFD89A",
        sage_dark="#9A6A26",
        sage_wash="#3B2D18",
        background="#0A0B0D",
        chrome="#14161A",
        panel="#181B20",
        panel_raised="#23272E",
        border="#4B535D",
        text="#F8FAFC",
        text_muted="#C3CAD2",
        text_faint="#8D97A3",
        canvas="#050607",
        on_accent="#1C1204",
        danger="#A84A44",
        canvas_frame="#555F6A",
        canvas_overlay="#070808",
        canvas_deep="#020303",
        scale_tick="#F8FAFC",
        terrain_grid="#4B535D",
        terrain_ridge="#80704F",
        terrain_horizon="#F2B45C",
        minimap_frame="#4C5661",
    ),
    "light": Palette(
        theme_id="light",
        name="浅色工作台",
        sage="#3F6B45",
        sage_bright="#2D5735",
        sage_dark="#5E885F",
        sage_wash="#DCEAD8",
        background="#F2F4EF",
        chrome="#E5E9E1",
        panel="#F7F8F4",
        panel_raised="#FFFFFF",
        border="#C6CDBF",
        text="#20251E",
        text_muted="#596253",
        text_faint="#7B8475",
        canvas="#E6E9E2",
        on_accent="#FFFFFF",
        danger="#B54A42",
        canvas_frame="#B8C0B0",
        canvas_overlay="#F6F8F2",
        canvas_deep="#D7DDD1",
        scale_tick="#20251E",
        terrain_grid="#C6CDBF",
        terrain_ridge="#7D9B7A",
        terrain_horizon="#3F6B45",
        minimap_frame="#AEB8A6",
    ),
}

DEFAULT_PALETTE = PALETTES[DEFAULT_THEME_ID]

# 默认主题的模块级别名；旧代码仍可直接导入这些常量。
SAGE = DEFAULT_PALETTE.sage
SAGE_BRIGHT = DEFAULT_PALETTE.sage_bright
SAGE_DARK = DEFAULT_PALETTE.sage_dark
SAGE_WASH = DEFAULT_PALETTE.sage_wash
BACKGROUND = DEFAULT_PALETTE.background
CHROME = DEFAULT_PALETTE.chrome
PANEL = DEFAULT_PALETTE.panel
PANEL_RAISED = DEFAULT_PALETTE.panel_raised
BORDER = DEFAULT_PALETTE.border
TEXT = DEFAULT_PALETTE.text
TEXT_MUTED = DEFAULT_PALETTE.text_muted
TEXT_FAINT = DEFAULT_PALETTE.text_faint
CANVAS = DEFAULT_PALETTE.canvas

_current_palette: Palette = DEFAULT_PALETTE


def available_palettes() -> tuple[Palette, ...]:
    """按菜单展示顺序返回全部可选色板。"""
    return tuple(PALETTES.values())


def palette_for(theme_id: str | None) -> Palette:
    """按 id 取色板；未知或空值回退到默认鼠尾草工作台。"""
    if theme_id is None:
        return DEFAULT_PALETTE
    return PALETTES.get(str(theme_id), DEFAULT_PALETTE)


def current_palette() -> Palette:
    """返回运行时正在使用的色板，供绘制与内联样式读取。"""
    return _current_palette


def current_theme_id() -> str:
    """返回当前主题 id。"""
    return _current_palette.theme_id


def set_current_palette(theme_id: str) -> Palette:
    """只更新进程内当前色板，不修改样式表或用户偏好。"""
    global _current_palette
    _current_palette = palette_for(theme_id)
    return _current_palette


def load_saved_theme_id(config_dir: str | Path | None = None) -> str:
    """读取上次主题；缺失或非法时返回默认主题 id。"""
    saved = load_theme_preference(config_dir)
    return saved if saved in PALETTES else DEFAULT_THEME_ID


def resolve_font_family() -> str:
    """按优先级挑选本机存在的中文字体，全部缺失时使用 Qt 默认字体。"""
    available = set(QFontDatabase.families())
    for family in BODY_FONT_FAMILIES:
        if family in available:
            return family
    return QApplication.font().family()


def _apply_font(app: QApplication) -> None:
    family = resolve_font_family()
    font = QFont(family)
    font.setPixelSize(13)
    app.setFont(font)


def refresh_themed_widgets(app: QApplication) -> None:
    """让已打开窗口里的内联颜色跟随当前色板，并重绘自绘控件。"""
    palette = current_palette()
    for widget in app.allWidgets():
        refresh = getattr(widget, "apply_palette", None)
        if callable(refresh):
            refresh(palette)
        # QAbstractItemView.update 被重载为接受 QModelIndex，刷新其 viewport 即可。
        if isinstance(widget, QAbstractItemView):
            viewport = widget.viewport()
            if viewport is not None:
                viewport.update()
        else:
            widget.update()


def apply_application_style(
    app: QApplication,
    theme_id: str | None = None,
    *,
    config_dir: str | Path | None = None,
) -> Palette:
    """设置字体与样式；未指定主题时读回用户上次选择。"""
    if theme_id is None:
        selected = load_saved_theme_id(config_dir)
    else:
        selected = theme_id if theme_id in PALETTES else DEFAULT_THEME_ID
    palette = set_current_palette(selected)
    _apply_font(app)
    app.setStyleSheet(stylesheet_for(palette))
    refresh_themed_widgets(app)
    return palette


def switch_application_theme(
    app: QApplication,
    theme_id: str,
    *,
    config_dir: str | Path | None = None,
    persist: bool = True,
) -> Palette:
    """运行时切换主题并按需写入用户偏好。"""
    palette = set_current_palette(theme_id)
    app.setStyleSheet(stylesheet_for(palette))
    refresh_themed_widgets(app)
    if persist:
        save_theme_preference(palette.theme_id, config_dir)
    return palette


def stylesheet_for(palette: Palette) -> str:
    """按给定色板生成完整 QSS；默认色板输出保持原工作台视觉。"""
    sage = palette.sage
    sage_bright = palette.sage_bright
    sage_dark = palette.sage_dark
    sage_wash = palette.sage_wash
    background = palette.background
    chrome = palette.chrome
    panel = palette.panel
    panel_raised = palette.panel_raised
    border = palette.border
    text = palette.text
    text_muted = palette.text_muted
    text_faint = palette.text_faint
    canvas = palette.canvas
    on_accent = palette.on_accent
    danger = palette.danger
    return f"""
QWidget {{
    background: {background};
    color: {text};
    font-size: 13px;
}}
QMainWindow, QDialog {{
    background: {background};
}}
/* 标签默认透明，避免子控件在铬色/面板上留下深色矩形色块。 */
QLabel {{
    background: transparent;
}}
QToolTip {{
    background: {panel_raised};
    color: {text};
    border: 1px solid {border};
    padding: 4px 6px;
}}

/* 顶栏与菜单 */
#TitleBar {{
    background: {chrome};
    border-bottom: 1px solid {border};
}}
/* 标题栏子控件继承铬色或透明，不能露出更深的 BACKGROUND 色块。 */
#TitleBar QWidget, #TitleBar QLabel, #TitleBar QPushButton {{
    background: transparent;
}}
#TitleText {{
    color: {text};
    font-size: 13px;
    font-weight: 600;
}}
#TitleHint {{
    color: {text_faint};
    font-size: 11px;
}}
#WindowButton {{
    background: transparent;
    border: none;
    color: {text_muted};
    font-size: 15px;
    min-width: 38px;
    min-height: 30px;
}}
#WindowButton:hover {{
    background: {panel_raised};
    color: {text};
}}
#CloseButton {{
    background: transparent;
    border: none;
    color: {text_muted};
    font-size: 15px;
    min-width: 38px;
    min-height: 30px;
}}
#CloseButton:hover {{
    background: {danger};
    color: #FFFFFF;
}}
#TaskChip {{
    background: {panel_raised};
    border: 1px solid {border};
    border-radius: 11px;
    color: {text_muted};
    padding: 2px 10px;
    font-size: 11px;
}}
#TaskChip:hover {{
    border-color: {sage_dark};
    color: {text};
}}
#TitleBar #TaskChip {{
    background: {panel_raised};
    border: 1px solid {border};
    border-radius: 11px;
    color: {text_muted};
}}
QMenuBar {{
    background: {chrome};
    border-bottom: 1px solid {border};
    color: {text_muted};
    padding: 1px 6px;
}}
QMenuBar::item {{
    background: transparent;
    padding: 5px 10px;
}}
QMenuBar::item:selected {{
    background: {panel_raised};
    color: {text};
}}
QMenu {{
    background: {panel_raised};
    border: 1px solid {border};
    padding: 4px;
}}
QMenu::item {{
    padding: 6px 24px 6px 12px;
    border-radius: 4px;
}}
QMenu::item:selected {{
    background: {sage_wash};
    color: {text};
}}
QMenu::item:disabled {{
    color: {text_faint};
}}

/* 面板 */
#SidePanel, #RightPanel {{
    background: {panel};
}}
/* 面板直接子容器沿用面板色，避免嵌套 QWidget 默认背景形成色块。 */
#SidePanel > QWidget, #RightPanel > QWidget {{
    background: transparent;
}}
#SidePanel QLabel, #RightPanel QLabel,
#PreviewToolbar QLabel, #StatusBar QLabel {{
    background: transparent;
}}
#LayerContainer, #LayerEmpty, #AttachedContainer, #PanelPage {{
    background: transparent;
}}
#SectionTitle {{
    color: {text};
    font-size: 13px;
    font-weight: 600;
}}
#SectionCount {{
    color: {text_faint};
    font-size: 11px;
}}
#PanelDivider {{
    background: {border};
    max-height: 1px;
    min-height: 1px;
}}
#MetadataTitle {{
    color: {text_muted};
    font-size: 11px;
    font-weight: 600;
    letter-spacing: 1px;
}}
#MetadataKey {{
    color: {text_faint};
    font-size: 11px;
}}
#MetadataValue {{
    color: {text_muted};
    font-size: 11px;
}}
#EmptyHint {{
    color: {text_faint};
    font-size: 12px;
}}

/* 按钮 */
QPushButton {{
    background: {panel_raised};
    border: 1px solid {border};
    border-radius: 5px;
    color: {text_muted};
    padding: 5px 11px;
    min-height: 20px;
}}
QPushButton:hover {{
    border-color: {sage_dark};
    color: {text};
}}
QPushButton:pressed {{
    background: {sage_wash};
}}
QPushButton:disabled {{
    background: {panel};
    border-color: {border};
    color: {text_faint};
}}
QPushButton#PrimaryButton {{
    background: {sage};
    border: 1px solid {sage};
    color: {on_accent};
    font-weight: 600;
}}
QPushButton#PrimaryButton:hover {{
    background: {sage_bright};
}}
QPushButton#PrimaryButton:disabled {{
    background: {sage_wash};
    border-color: {sage_wash};
    color: {text_faint};
}}
QPushButton#OutlineButton {{
    background: transparent;
    border: 1px solid {border};
    color: {text_muted};
}}
QPushButton#OutlineButton:hover {{
    border-color: {sage};
    color: {text};
}}
QPushButton#ToolButton {{
    background: transparent;
    border: 1px solid transparent;
    color: {text_muted};
    padding: 4px 9px;
}}
QPushButton#ToolButton:hover {{
    background: {panel_raised};
    border-color: {border};
    color: {text};
}}
QPushButton#ToolButton:checked {{
    background: {sage_wash};
    border-color: {sage_dark};
    color: {sage_bright};
}}
QPushButton#IconButton {{
    background: transparent;
    border: none;
    color: {text_faint};
    padding: 3px;
    min-width: 22px;
    min-height: 22px;
}}
QPushButton#IconButton:hover {{
    color: {text};
    background: {panel_raised};
}}

/* 输入与下拉 */
QComboBox {{
    background: {panel_raised};
    border: 1px solid {border};
    border-radius: 5px;
    padding: 4px 22px 4px 8px;
    color: {text_muted};
    min-height: 20px;
}}
QComboBox:hover {{
    border-color: {sage_dark};
}}
QComboBox:disabled {{
    color: {text_faint};
}}
QComboBox QAbstractItemView {{
    background: {panel_raised};
    border: 1px solid {border};
    selection-background-color: {sage_wash};
    selection-color: {text};
    color: {text_muted};
    outline: none;
}}
QSpinBox {{
    background: {panel_raised};
    border: 1px solid {border};
    border-radius: 4px;
    color: {text_muted};
    padding: 2px 4px;
}}
QLineEdit {{
    background: {panel_raised};
    border: 1px solid {border};
    border-radius: 5px;
    color: {text};
    padding: 6px 8px;
}}
QLineEdit:disabled {{
    color: {text_faint};
    background: {panel};
}}
QTextEdit {{
    background: {panel_raised};
    border: 1px solid {border};
    border-radius: 5px;
    color: {text};
}}
/* 右侧输入组合框：引用芯片、文本区和右下角发送按钮同属一个外观。 */
#Composer {{
    background: {panel_raised};
    border: 1px solid {border};
    border-radius: 8px;
}}
#Composer QTextEdit#conversation_input {{
    background: transparent;
    border: none;
    padding: 2px 4px;
}}
#ReferenceContainer {{
    background: transparent;
}}
#ChipClose {{
    background: transparent;
    border: none;
    color: {text_faint};
    font-size: 13px;
    min-width: 16px;
    max-width: 16px;
    min-height: 16px;
    max-height: 16px;
    padding: 0;
}}
#ChipClose:hover {{
    color: {text};
}}
#ComposerStatus {{
    color: {text_faint};
    font-size: 11px;
}}
#MessageScroll {{
    background: {panel_raised};
    border: 1px solid {border};
    border-radius: 5px;
}}
#MessageContainer, #MessageView {{
    background: transparent;
}}
#MessageRole {{
    background: transparent;
    font-size: 11px;
}}
#MessageBody {{
    background: transparent;
    color: {text};
    font-size: 12px;
}}

/* 滚动区 */
QScrollArea {{
    background: transparent;
    border: none;
}}
QScrollBar:vertical {{
    background: transparent;
    width: 8px;
    margin: 0;
}}
QScrollBar::handle:vertical {{
    background: {border};
    border-radius: 4px;
    min-height: 24px;
}}
QScrollBar::handle:vertical:hover {{
    background: {sage_dark};
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0;
}}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
    background: transparent;
}}

/* 图层卡片 */
#LayerCard {{
    background: {panel_raised};
    border: 1px solid transparent;
    border-radius: 7px;
}}
#LayerCard:hover {{
    border-color: {border};
}}
#LayerCard[selected="true"] {{
    background: {sage_wash};
    border-color: {sage_dark};
}}
#LayerName {{
    color: {text};
    font-size: 12px;
    font-weight: 600;
}}
#LayerSubtitle {{
    color: {text_faint};
    font-size: 10px;
}}
#LayerCard[selected="true"] #LayerSubtitle {{
    color: {sage_bright};
}}
#EyeButton {{
    background: transparent;
    border: none;
    color: {text_faint};
    padding: 2px;
    min-width: 20px;
}}
#EyeButton:hover {{
    color: {text};
}}
#EyeButton[layerVisible="true"] {{
    color: {sage_bright};
}}

/* 工具条、状态栏与中间画布 */
#PreviewStack, #EmptyState {{
    background: {canvas};
}}
#PreviewToolbar {{
    background: {panel};
    border-bottom: 1px solid {border};
}}
/* 画布工具栏：导航段、下拉与对比组共用一套令牌，四套外观自动跟随。 */
#PreviewToolbar QFrame#ToolbarSegment {{
    background: {panel_raised};
    border: 1px solid {border};
    border-radius: 7px;
}}
#PreviewToolbar QFrame#ToolbarSegment QPushButton#ToolButton {{
    background: transparent;
    border: 1px solid transparent;
    border-radius: 5px;
    color: {text_muted};
    padding: 3px 5px;
    min-height: 20px;
    font-size: 12px;
}}
#PreviewToolbar QFrame#ToolbarSegment QPushButton#ToolButton:hover {{
    background: {sage_wash};
    border-color: {sage_dark};
    color: {text};
}}
#PreviewToolbar QFrame#ToolbarSegment QPushButton#ToolButton:checked {{
    background: {sage_wash};
    border-color: {sage_dark};
    color: {sage_bright};
}}
#PreviewToolbar QFrame#ToolbarSegment QPushButton#ToolButton:disabled {{
    background: transparent;
    border-color: transparent;
    color: {text_faint};
}}
#PreviewToolbar QFrame#ToolbarSegment QPushButton#ToolButton:checked:disabled {{
    background: {sage_wash};
    border-color: {border};
    color: {text_faint};
}}
#ToolbarSegmentDivider {{
    background: {border};
    border: none;
}}
#ToolbarDivider {{
    background: {border};
    border: none;
}}
QFrame#ToolbarSpins, QFrame#ToolbarCompareGroup {{
    background: transparent;
    border: none;
}}
QComboBox#ToolbarCombo {{
    background: {panel_raised};
    border: 1px solid {border};
    border-radius: 6px;
    color: {text_muted};
    padding: 4px 16px 4px 8px;
    min-height: 20px;
    font-size: 12px;
}}
QComboBox#ToolbarCombo:hover {{
    border-color: {sage_dark};
    color: {text};
}}
QComboBox#ToolbarCombo:focus {{
    border-color: {sage_dark};
}}
QComboBox#ToolbarCombo:disabled {{
    background: {panel};
    border-color: {border};
    color: {text_faint};
}}
QPushButton#ToolbarCompareButton {{
    background: {panel_raised};
    border: 1px solid {border};
    border-radius: 6px;
    color: {text_muted};
    padding: 4px 8px;
    min-height: 20px;
    font-size: 12px;
}}
QPushButton#ToolbarCompareButton:hover {{
    border-color: {sage_dark};
    color: {text};
}}
QPushButton#ToolbarCompareButton:checked {{
    background: {sage_wash};
    border-color: {sage_dark};
    color: {sage_bright};
}}
QPushButton#ToolbarCompareButton:disabled {{
    background: {panel};
    border-color: {border};
    color: {text_faint};
}}
QComboBox#ToolbarCompareCombo {{
    background: {panel_raised};
    border: 1px solid {border};
    border-radius: 6px;
    color: {text_muted};
    padding: 4px 14px 4px 8px;
    min-height: 20px;
    font-size: 12px;
}}
QComboBox#ToolbarCompareCombo:hover {{
    border-color: {sage_dark};
    color: {text};
}}
QComboBox#ToolbarCompareCombo:focus {{
    border-color: {sage_dark};
}}
QComboBox#ToolbarCompareCombo:disabled {{
    background: {panel};
    border-color: {border};
    color: {text_faint};
}}
#StatusBar {{
    background: {chrome};
    border-top: 1px solid {border};
}}
QSplitter#MainSplitter::handle {{
    background: {border};
}}
QSplitter#MainSplitter::handle:hover {{
    background: {sage_dark};
}}
QSplitter#MainSplitter::handle:pressed {{
    background: {sage};
}}
QSplitter#CompareSplitter::handle {{
    background: {sage_dark};
}}
QSplitter#CompareSplitter::handle:hover, QSplitter#CompareSplitter::handle:pressed {{
    background: {sage};
}}
#StatusText {{
    color: {text_faint};
    font-size: 11px;
}}
#StatusAccent {{
    color: {sage};
    font-size: 11px;
}}

/* 右侧占位面板 */
#PlaceholderNote {{
    color: {text_faint};
    font-size: 11px;
}}
#ActionChip {{
    background: {panel_raised};
    border: 1px solid {border};
    border-radius: 11px;
    color: {text_faint};
    padding: 4px 9px;
    font-size: 11px;
}}
#PanelTab QTabBar {{
    background: {panel};
}}
#PanelTab QTabBar::tab {{
    background: transparent;
    color: {text_faint};
    padding: 8px 14px;
    border-bottom: 2px solid transparent;
}}
#PanelTab QTabBar::tab:selected {{
    color: {text};
    border-bottom: 2px solid {sage};
}}
#PanelTab QTabWidget::pane {{
    border: none;
    background: {panel};
}}

/* 第四阶段算法角色芯片、报告与对比控件 */
#ConversationTabBar {{
    background: transparent;
}}
#ConversationTabBar::tab {{
    background: transparent;
    color: {text_faint};
    padding: 3px 9px;
    margin-right: 3px;
    border: 1px solid transparent;
    border-radius: 10px;
}}
#ConversationTabBar::tab:selected {{
    background: {sage_wash};
    color: {sage_bright};
    border-color: {sage_dark};
}}
#ConversationTabBar::tab:hover {{
    color: {text};
    border-color: {border};
}}
#ConversationTranscript, #HistoryTranscript {{
    background: {panel_raised};
    border: 1px solid {border};
    border-radius: 5px;
    padding: 6px;
    color: {text};
}}
#HistoryList {{
    background: {panel_raised};
    border: 1px solid {border};
    border-radius: 5px;
    color: {text_muted};
    outline: none;
}}
#HistoryList::item {{
    padding: 5px 7px;
}}
#HistoryList::item:selected {{
    background: {sage_wash};
    color: {text};
}}
#FileChip {{
    background: {panel_raised};
    border: 1px solid {border};
    border-radius: 9px;
    color: {text_muted};
    padding: 2px 7px;
    font-size: 11px;
}}
#FileChipLabel {{
    background: transparent;
    color: {text_muted};
    font-size: 11px;
}}
#RoleCombo {{
    background: transparent;
    border: 1px solid transparent;
    border-radius: 6px;
    color: {sage_bright};
    padding: 0 16px 0 4px;
    min-height: 16px;
    max-height: 20px;
    font-size: 10px;
}}
#CardRoleCombo {{
    background: {panel};
    border: 1px solid {border};
    border-radius: 5px;
    color: {sage_bright};
    padding: 0 14px 0 4px;
    min-height: 18px;
    max-height: 22px;
    font-size: 10px;
}}
#CardRoleCombo:hover {{
    border-color: {sage_dark};
}}
#CardRoleCombo QAbstractItemView {{
    background: {panel_raised};
    border: 1px solid {border};
    color: {text_muted};
    selection-background-color: {sage_wash};
    selection-color: {text};
}}
#RoleCombo:hover {{
    border-color: {sage_dark};
}}
#RoleCombo QAbstractItemView {{
    background: {panel_raised};
    border: 1px solid {border};
    color: {text_muted};
    selection-background-color: {sage_wash};
    selection-color: {text};
}}
#AttachedScroll {{
    background: transparent;
    border: none;
}}
#RunSummary {{
    background: {panel};
    border-top: 1px solid {border};
}}
#RunSummaryToggle {{
    background: transparent;
    border: none;
    color: {text_muted};
    font-size: 11px;
    font-weight: 600;
    padding: 2px 0;
    text-align: left;
}}
#RunSummaryToggle:hover {{
    color: {text};
}}
#RunSummaryBody {{
    background: {panel_raised};
    border: 1px solid {border};
    border-radius: 5px;
    padding: 5px;
    color: {text_muted};
    font-size: 11px;
}}
#CompareCaption {{
    background: {chrome};
    border-bottom: 1px solid {border};
    color: {text_faint};
    font-size: 11px;
    padding: 5px 9px;
}}
#MentionList {{
    background: {panel_raised};
    border: 1px solid {sage_dark};
    border-radius: 5px;
    color: {text};
    outline: none;
}}
#MentionList::item {{
    padding: 5px 8px;
}}
#MentionList::item:selected {{
    background: {sage_wash};
    color: {sage_bright};
}}
#SettingsHint {{
    color: {text_faint};
    font-size: 11px;
}}
QCheckBox {{
    color: {text_muted};
    spacing: 7px;
}}
"""


STYLESHEET = stylesheet_for(DEFAULT_PALETTE)
