"""桌面工作站的配色、字体与样式表。"""

from __future__ import annotations

from PySide6.QtGui import QFont, QFontDatabase
from PySide6.QtWidgets import QApplication

# 低饱和鼠尾草绿作为唯一强调色。
SAGE = "#8FA88D"
SAGE_BRIGHT = "#A8BEA4"
SAGE_DARK = "#4E624D"
SAGE_WASH = "#33402F"

BACKGROUND = "#171916"
CHROME = "#20231F"
PANEL = "#242722"
PANEL_RAISED = "#2A2E28"
BORDER = "#383D35"
TEXT = "#E4E8DF"
TEXT_MUTED = "#9AA294"
TEXT_FAINT = "#737B6D"
CANVAS = "#121411"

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


def resolve_font_family() -> str:
    """按优先级挑选本机存在的中文字体，全部缺失时使用 Qt 默认字体。"""
    available = set(QFontDatabase.families())
    for family in BODY_FONT_FAMILIES:
        if family in available:
            return family
    return QApplication.font().family()


def apply_application_style(app: QApplication) -> None:
    """统一设置字体与深色工作台样式。"""
    family = resolve_font_family()
    font = QFont(family)
    font.setPixelSize(13)
    app.setFont(font)
    app.setStyleSheet(STYLESHEET)


STYLESHEET = f"""
QWidget {{
    background: {BACKGROUND};
    color: {TEXT};
    font-size: 13px;
}}
QMainWindow, QDialog {{
    background: {BACKGROUND};
}}
/* 标签默认透明，避免子控件在铬色/面板上留下深色矩形色块。 */
QLabel {{
    background: transparent;
}}
QToolTip {{
    background: {PANEL_RAISED};
    color: {TEXT};
    border: 1px solid {BORDER};
    padding: 4px 6px;
}}

/* 顶栏与菜单 */
#TitleBar {{
    background: {CHROME};
    border-bottom: 1px solid {BORDER};
}}
/* 标题栏子控件继承铬色或透明，不能露出更深的 BACKGROUND 色块。 */
#TitleBar QWidget, #TitleBar QLabel, #TitleBar QPushButton {{
    background: transparent;
}}
#TitleText {{
    color: {TEXT};
    font-size: 13px;
    font-weight: 600;
}}
#TitleHint {{
    color: {TEXT_FAINT};
    font-size: 11px;
}}
#WindowButton {{
    background: transparent;
    border: none;
    color: {TEXT_MUTED};
    font-size: 15px;
    min-width: 38px;
    min-height: 30px;
}}
#WindowButton:hover {{
    background: {PANEL_RAISED};
    color: {TEXT};
}}
#CloseButton {{
    background: transparent;
    border: none;
    color: {TEXT_MUTED};
    font-size: 15px;
    min-width: 38px;
    min-height: 30px;
}}
#CloseButton:hover {{
    background: #7A3B36;
    color: #FFFFFF;
}}
#TaskChip {{
    background: {PANEL_RAISED};
    border: 1px solid {BORDER};
    border-radius: 11px;
    color: {TEXT_MUTED};
    padding: 2px 10px;
    font-size: 11px;
}}
#TaskChip:hover {{
    border-color: {SAGE_DARK};
    color: {TEXT};
}}
#TitleBar #TaskChip {{
    background: {PANEL_RAISED};
    border: 1px solid {BORDER};
    border-radius: 11px;
    color: {TEXT_MUTED};
}}
QMenuBar {{
    background: {CHROME};
    border-bottom: 1px solid {BORDER};
    color: {TEXT_MUTED};
    padding: 1px 6px;
}}
QMenuBar::item {{
    background: transparent;
    padding: 5px 10px;
}}
QMenuBar::item:selected {{
    background: {PANEL_RAISED};
    color: {TEXT};
}}
QMenu {{
    background: {PANEL_RAISED};
    border: 1px solid {BORDER};
    padding: 4px;
}}
QMenu::item {{
    padding: 6px 24px 6px 12px;
    border-radius: 4px;
}}
QMenu::item:selected {{
    background: {SAGE_WASH};
    color: {TEXT};
}}
QMenu::item:disabled {{
    color: {TEXT_FAINT};
}}

/* 面板 */
#SidePanel, #RightPanel {{
    background: {PANEL};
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
    color: {TEXT};
    font-size: 13px;
    font-weight: 600;
}}
#SectionCount {{
    color: {TEXT_FAINT};
    font-size: 11px;
}}
#PanelDivider {{
    background: {BORDER};
    max-height: 1px;
    min-height: 1px;
}}
#MetadataTitle {{
    color: {TEXT_MUTED};
    font-size: 11px;
    font-weight: 600;
    letter-spacing: 1px;
}}
#MetadataKey {{
    color: {TEXT_FAINT};
    font-size: 11px;
}}
#MetadataValue {{
    color: {TEXT_MUTED};
    font-size: 11px;
}}
#EmptyHint {{
    color: {TEXT_FAINT};
    font-size: 12px;
}}

/* 按钮 */
QPushButton {{
    background: {PANEL_RAISED};
    border: 1px solid {BORDER};
    border-radius: 5px;
    color: {TEXT_MUTED};
    padding: 5px 11px;
    min-height: 20px;
}}
QPushButton:hover {{
    border-color: {SAGE_DARK};
    color: {TEXT};
}}
QPushButton:pressed {{
    background: {SAGE_WASH};
}}
QPushButton:disabled {{
    background: {PANEL};
    border-color: {BORDER};
    color: {TEXT_FAINT};
}}
QPushButton#PrimaryButton {{
    background: {SAGE};
    border: 1px solid {SAGE};
    color: #182016;
    font-weight: 600;
}}
QPushButton#PrimaryButton:hover {{
    background: {SAGE_BRIGHT};
}}
QPushButton#PrimaryButton:disabled {{
    background: {SAGE_WASH};
    border-color: {SAGE_WASH};
    color: {TEXT_FAINT};
}}
QPushButton#OutlineButton {{
    background: transparent;
    border: 1px solid {BORDER};
    color: {TEXT_MUTED};
}}
QPushButton#OutlineButton:hover {{
    border-color: {SAGE};
    color: {TEXT};
}}
QPushButton#ToolButton {{
    background: transparent;
    border: 1px solid transparent;
    color: {TEXT_MUTED};
    padding: 4px 9px;
}}
QPushButton#ToolButton:hover {{
    background: {PANEL_RAISED};
    border-color: {BORDER};
    color: {TEXT};
}}
QPushButton#ToolButton:checked {{
    background: {SAGE_WASH};
    border-color: {SAGE_DARK};
    color: {SAGE_BRIGHT};
}}
QPushButton#IconButton {{
    background: transparent;
    border: none;
    color: {TEXT_FAINT};
    padding: 3px;
    min-width: 22px;
    min-height: 22px;
}}
QPushButton#IconButton:hover {{
    color: {TEXT};
    background: {PANEL_RAISED};
}}

/* 输入与下拉 */
QComboBox {{
    background: {PANEL_RAISED};
    border: 1px solid {BORDER};
    border-radius: 5px;
    padding: 4px 22px 4px 8px;
    color: {TEXT_MUTED};
    min-height: 20px;
}}
QComboBox:hover {{
    border-color: {SAGE_DARK};
}}
QComboBox:disabled {{
    color: {TEXT_FAINT};
}}
QComboBox QAbstractItemView {{
    background: {PANEL_RAISED};
    border: 1px solid {BORDER};
    selection-background-color: {SAGE_WASH};
    selection-color: {TEXT};
    color: {TEXT_MUTED};
    outline: none;
}}
QSpinBox {{
    background: {PANEL_RAISED};
    border: 1px solid {BORDER};
    border-radius: 4px;
    color: {TEXT_MUTED};
    padding: 2px 4px;
}}
QLineEdit {{
    background: {PANEL_RAISED};
    border: 1px solid {BORDER};
    border-radius: 5px;
    color: {TEXT};
    padding: 6px 8px;
}}
QLineEdit:disabled {{
    color: {TEXT_FAINT};
    background: {PANEL};
}}
QTextEdit {{
    background: {PANEL_RAISED};
    border: 1px solid {BORDER};
    border-radius: 5px;
    color: {TEXT};
}}
/* 右侧输入组合框：引用芯片、文本区和右下角发送按钮同属一个外观。 */
#Composer {{
    background: {PANEL_RAISED};
    border: 1px solid {BORDER};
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
    color: {TEXT_FAINT};
    font-size: 13px;
    min-width: 16px;
    max-width: 16px;
    min-height: 16px;
    max-height: 16px;
    padding: 0;
}}
#ChipClose:hover {{
    color: {TEXT};
}}
#ComposerStatus {{
    color: {TEXT_FAINT};
    font-size: 11px;
}}
#MessageScroll {{
    background: {PANEL_RAISED};
    border: 1px solid {BORDER};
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
    color: {TEXT};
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
    background: {BORDER};
    border-radius: 4px;
    min-height: 24px;
}}
QScrollBar::handle:vertical:hover {{
    background: {SAGE_DARK};
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0;
}}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
    background: transparent;
}}

/* 图层卡片 */
#LayerCard {{
    background: {PANEL_RAISED};
    border: 1px solid transparent;
    border-radius: 7px;
}}
#LayerCard:hover {{
    border-color: {BORDER};
}}
#LayerCard[selected="true"] {{
    background: {SAGE_WASH};
    border-color: {SAGE_DARK};
}}
#LayerName {{
    color: {TEXT};
    font-size: 12px;
    font-weight: 600;
}}
#LayerSubtitle {{
    color: {TEXT_FAINT};
    font-size: 10px;
}}
#LayerCard[selected="true"] #LayerSubtitle {{
    color: {SAGE_BRIGHT};
}}
#EyeButton {{
    background: transparent;
    border: none;
    color: {TEXT_FAINT};
    padding: 2px;
    min-width: 20px;
}}
#EyeButton:hover {{
    color: {TEXT};
}}
#EyeButton[layerVisible="true"] {{
    color: {SAGE_BRIGHT};
}}

/* 工具条、状态栏与中间画布 */
#PreviewStack, #EmptyState {{
    background: {CANVAS};
}}
#PreviewToolbar {{
    background: {PANEL};
    border-bottom: 1px solid {BORDER};
}}
#StatusBar {{
    background: {CHROME};
    border-top: 1px solid {BORDER};
}}
QSplitter#MainSplitter::handle {{
    background: {BORDER};
}}
QSplitter#MainSplitter::handle:hover {{
    background: {SAGE_DARK};
}}
QSplitter#MainSplitter::handle:pressed {{
    background: {SAGE};
}}
QSplitter#CompareSplitter::handle {{
    background: {SAGE_DARK};
}}
QSplitter#CompareSplitter::handle:hover, QSplitter#CompareSplitter::handle:pressed {{
    background: {SAGE};
}}
#StatusText {{
    color: {TEXT_FAINT};
    font-size: 11px;
}}
#StatusAccent {{
    color: {SAGE};
    font-size: 11px;
}}

/* 右侧占位面板 */
#PlaceholderNote {{
    color: {TEXT_FAINT};
    font-size: 11px;
}}
#ActionChip {{
    background: {PANEL_RAISED};
    border: 1px solid {BORDER};
    border-radius: 11px;
    color: {TEXT_FAINT};
    padding: 4px 9px;
    font-size: 11px;
}}
#PanelTab QTabBar {{
    background: {PANEL};
}}
#PanelTab QTabBar::tab {{
    background: transparent;
    color: {TEXT_FAINT};
    padding: 8px 14px;
    border-bottom: 2px solid transparent;
}}
#PanelTab QTabBar::tab:selected {{
    color: {TEXT};
    border-bottom: 2px solid {SAGE};
}}
#PanelTab QTabWidget::pane {{
    border: none;
    background: {PANEL};
}}

/* 第四阶段算法角色芯片、报告与对比控件 */
#ConversationTabBar {{
    background: transparent;
}}
#ConversationTabBar::tab {{
    background: transparent;
    color: {TEXT_FAINT};
    padding: 3px 9px;
    margin-right: 3px;
    border: 1px solid transparent;
    border-radius: 10px;
}}
#ConversationTabBar::tab:selected {{
    background: {SAGE_WASH};
    color: {SAGE_BRIGHT};
    border-color: {SAGE_DARK};
}}
#ConversationTabBar::tab:hover {{
    color: {TEXT};
    border-color: {BORDER};
}}
#ConversationTranscript, #HistoryTranscript {{
    background: {PANEL_RAISED};
    border: 1px solid {BORDER};
    border-radius: 5px;
    padding: 6px;
    color: {TEXT};
}}
#HistoryList {{
    background: {PANEL_RAISED};
    border: 1px solid {BORDER};
    border-radius: 5px;
    color: {TEXT_MUTED};
    outline: none;
}}
#HistoryList::item {{
    padding: 5px 7px;
}}
#HistoryList::item:selected {{
    background: {SAGE_WASH};
    color: {TEXT};
}}
#FileChip {{
    background: {PANEL_RAISED};
    border: 1px solid {BORDER};
    border-radius: 9px;
    color: {TEXT_MUTED};
    padding: 2px 7px;
    font-size: 11px;
}}
#FileChipLabel {{
    background: transparent;
    color: {TEXT_MUTED};
    font-size: 11px;
}}
#RoleCombo {{
    background: transparent;
    border: 1px solid transparent;
    border-radius: 6px;
    color: {SAGE_BRIGHT};
    padding: 0 16px 0 4px;
    min-height: 16px;
    max-height: 20px;
    font-size: 10px;
}}
#CardRoleCombo {{
    background: {PANEL};
    border: 1px solid {BORDER};
    border-radius: 5px;
    color: {SAGE_BRIGHT};
    padding: 0 14px 0 4px;
    min-height: 18px;
    max-height: 22px;
    font-size: 10px;
}}
#CardRoleCombo:hover {{
    border-color: {SAGE_DARK};
}}
#CardRoleCombo QAbstractItemView {{
    background: {PANEL_RAISED};
    border: 1px solid {BORDER};
    color: {TEXT_MUTED};
    selection-background-color: {SAGE_WASH};
    selection-color: {TEXT};
}}
#RoleCombo:hover {{
    border-color: {SAGE_DARK};
}}
#RoleCombo QAbstractItemView {{
    background: {PANEL_RAISED};
    border: 1px solid {BORDER};
    color: {TEXT_MUTED};
    selection-background-color: {SAGE_WASH};
    selection-color: {TEXT};
}}
#AttachedScroll {{
    background: transparent;
    border: none;
}}
#RunSummary {{
    background: {PANEL};
    border-top: 1px solid {BORDER};
}}
#RunSummaryToggle {{
    background: transparent;
    border: none;
    color: {TEXT_MUTED};
    font-size: 11px;
    font-weight: 600;
    padding: 2px 0;
    text-align: left;
}}
#RunSummaryToggle:hover {{
    color: {TEXT};
}}
#RunSummaryBody {{
    background: {PANEL_RAISED};
    border: 1px solid {BORDER};
    border-radius: 5px;
    padding: 5px;
    color: {TEXT_MUTED};
    font-size: 11px;
}}
#CompareCaption {{
    background: {CHROME};
    border-bottom: 1px solid {BORDER};
    color: {TEXT_FAINT};
    font-size: 11px;
    padding: 5px 9px;
}}
#MentionList {{
    background: {PANEL_RAISED};
    border: 1px solid {SAGE_DARK};
    border-radius: 5px;
    color: {TEXT};
    outline: none;
}}
#MentionList::item {{
    padding: 5px 8px;
}}
#MentionList::item:selected {{
    background: {SAGE_WASH};
    color: {SAGE_BRIGHT};
}}
#SettingsHint {{
    color: {TEXT_FAINT};
    font-size: 11px;
}}
QCheckBox {{
    color: {TEXT_MUTED};
    spacing: 7px;
}}
"""
