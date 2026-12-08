"""rs-agent 桌面影像工作站主窗口（第四阶段）。

窗口负责影像、任务、图层、元数据与快视图浏览；「处理」菜单按统一算法
登记表启动指数、正射、配准、大气校正和报告。右侧「对话 / 历史」在配置了
``MODEL`` 时可用，并把任务内文件和本轮 ``@`` 选入的文件注入后台智能体线程。
没有模型时窗口仍可正常启动，处理流程与报告仍可用，只禁用对话输入。模型请求只在
:mod:`rs_agent.desktop.agent_worker` 的线程里发起，主线程只负责发任务和接收信号。
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QPoint, QStandardPaths, Qt
from PySide6.QtGui import QAction, QActionGroup, QCloseEvent
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMainWindow,
    QMenu,
    QMenuBar,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizeGrip,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from rs_agent.desktop.agent_worker import (
    AgentWorker,
    current_model_name,
    is_model_available,
    conversation_history_to_messages,
)
from rs_agent.desktop.algorithm_dialog import AlgorithmWizard
from rs_agent.desktop.algorithm_registry import (
    ATMOSPHERE_ALGORITHM_IDS,
    all_algorithms,
    get_algorithm,
    index_algorithms,
)
from rs_agent.desktop.algorithm_workflow import AlgorithmRunResult
from rs_agent.desktop.canvas import (
    ComparisonView,
    EmptyState,
    LayerCard,
    PreviewCanvas,
)
from rs_agent.desktop.conversation_context import build_agent_context
from rs_agent.desktop.conversations import (
    Conversation,
    ConversationSummary,
    append_message,
    create_conversation,
    list_conversations,
    load_conversation,
)
from rs_agent.desktop.ndvi_dialog import NdviWizard
from rs_agent.desktop.ndvi_workflow import (
    ROLE_INPUT,
    ROLE_LABELS,
    ROLE_NIR,
    ROLE_RED,
    NdviRunResult,
    infer_role_for_layer,
)
from rs_agent.desktop.panels import ConversationPanel, MetadataPanel
from rs_agent.desktop.preview import (
    DEFAULT_MAX_SIZE,
    Preview,
    PreviewError,
    build_preview,
    composition_label,
    composition_options,
    infer_true_color_bands,
    write_preview_geotiff,
)
from rs_agent.desktop.raster_metadata import RasterMetadata, read_raster_metadata
from rs_agent.desktop.report_dialog import ReportViewerDialog
from rs_agent.desktop.reporting import ReportResult, generate_task_report
from rs_agent.desktop.settings_dialog import ModelSettingsDialog
from rs_agent.desktop.tasks import (
    DEFAULT_LAYER_ROLE,
    Layer,
    Task,
    create_task,
    list_layers,
    open_task,
    register_discovered_layers,
    register_layer,
    unregister_layer,
    update_layer_role,
)
from rs_agent.desktop.theme import (
    Palette,
    available_palettes,
    current_palette,
    current_theme_id,
    set_current_palette,
    switch_application_theme,
)

STRETCH_OPTIONS: list[tuple[str, tuple[float, float]]] = [
    ("线性 2–98%", (2.0, 98.0)),
    ("线性 1–99%", (1.0, 99.0)),
    ("线性 0–100%", (0.0, 100.0)),
    ("线性 5–95%", (5.0, 95.0)),
]


def _true_color_for(metadata: RasterMetadata | None) -> tuple[tuple[int, ...] | None, str | None]:
    """按元数据推断红绿蓝波段；识别不到时返回 (None, None)。"""
    if metadata is None:
        return None, None
    return infer_true_color_bands(
        metadata.band_count,
        band_descriptions=metadata.band_descriptions,
        band_tags=metadata.band_tags,
        tags=dict(metadata.tags),
        file_name=Path(metadata.path).name,
    )


def _default_bands(
    band_count: int, metadata: RasterMetadata | None = None
) -> tuple[int, ...]:
    """没有用户选择时的保守合成：单波段灰度或按传感器推断的红绿蓝。"""
    if band_count >= 3:
        true_bands, _ = _true_color_for(metadata)
        if true_bands is not None:
            return true_bands
        return (1, 2, 3)
    return (1,)


def _composition_label(
    bands: tuple[int, ...], metadata: RasterMetadata | None = None
) -> str:
    """界面上的合成字幕，例如「真彩色 · B4-B3-B2」。"""
    true_bands, _ = _true_color_for(metadata)
    inferred = len(bands) == 3 and true_bands is not None and tuple(bands) == tuple(true_bands)
    return composition_label(bands, inferred_color=inferred)


@dataclass
class LayerEntry:
    """窗口内存中的一个图层及其预览状态。"""

    layer: Layer
    metadata: RasterMetadata | None = None
    preview: Preview | None = None
    bands: tuple[int, ...] = field(default_factory=tuple)
    visible: bool = True
    load_error: str = ""

    @property
    def composition(self) -> str:
        """当前合成方式字幕。"""
        if self.bands:
            return _composition_label(self.bands, self.metadata)
        if self.metadata is not None:
            return _composition_label(
                _default_bands(self.metadata.band_count, self.metadata), self.metadata
            )
        return "仅登记 · 点击读取"


class TitleBar(QFrame):
    """自绘标题栏，保证最小化、最大化、关闭按钮始终在右侧。"""

    def __init__(self, window: "MainWindow") -> None:
        super().__init__(window)
        self._window = window
        self._drag_position: QPoint | None = None
        self.setObjectName("TitleBar")
        self.setFixedHeight(40)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 0, 0, 0)
        layout.setSpacing(8)

        mark = QLabel("◧", self)
        mark.setStyleSheet(f"color: {current_palette().sage}; font-size: 15px;")
        self.mark_label = mark
        layout.addWidget(mark)

        self.title_label = QLabel("rs-agent — 未命名项目", self)
        self.title_label.setObjectName("TitleText")
        layout.addWidget(self.title_label)

        self.task_chip = QPushButton("任务 · 未命名", self)
        self.task_chip.setObjectName("TaskChip")
        self.task_chip.setCursor(Qt.PointingHandCursor)
        layout.addWidget(self.task_chip)

        hint = QLabel("影像工作站", self)
        hint.setObjectName("TitleHint")
        layout.addWidget(hint)
        layout.addStretch(1)

        self.minimize_button = QPushButton("—", self)
        self.minimize_button.setObjectName("WindowButton")
        self.minimize_button.setToolTip("最小化")
        self.minimize_button.clicked.connect(self._window.showMinimized)
        layout.addWidget(self.minimize_button)

        self.maximize_button = QPushButton("□", self)
        self.maximize_button.setObjectName("WindowButton")
        self.maximize_button.setToolTip("最大化 / 还原")
        self.maximize_button.clicked.connect(self._toggle_maximized)
        layout.addWidget(self.maximize_button)

        self.close_button = QPushButton("×", self)
        self.close_button.setObjectName("CloseButton")
        self.close_button.setToolTip("关闭")
        self.close_button.clicked.connect(self._window.close)
        layout.addWidget(self.close_button)

    def set_title(self, title: str) -> None:
        """更新标题文本。"""
        self.title_label.setText(title)

    def apply_palette(self, palette: Palette) -> None:
        """主题切换时更新标题栏强调符号颜色。"""
        self.mark_label.setStyleSheet(
            f"color: {palette.sage}; font-size: 15px;"
        )

    def _toggle_maximized(self) -> None:
        if self._window.isMaximized():
            self._window.showNormal()
        else:
            self._window.showMaximized()

    def mousePressEvent(self, event: object) -> None:  # noqa: N802 - Qt 命名
        """按住标题栏拖动无边框窗口。"""
        if event.button() == Qt.LeftButton:  # type: ignore[attr-defined]
            self._drag_position = (
                event.globalPosition().toPoint() - self._window.frameGeometry().topLeft()  # type: ignore[attr-defined]
            )
        super().mousePressEvent(event)  # type: ignore[arg-type]

    def mouseMoveEvent(self, event: object) -> None:  # noqa: N802 - Qt 命名
        """移动无边框窗口。"""
        if self._drag_position is not None and event.buttons() & Qt.LeftButton:  # type: ignore[attr-defined]
            self._window.move(
                event.globalPosition().toPoint() - self._drag_position  # type: ignore[attr-defined]
            )
        super().mouseMoveEvent(event)  # type: ignore[arg-type]

    def mouseReleaseEvent(self, event: object) -> None:  # noqa: N802 - Qt 命名
        """结束窗口拖动。"""
        self._drag_position = None
        super().mouseReleaseEvent(event)  # type: ignore[arg-type]

    def mouseDoubleClickEvent(self, event: object) -> None:  # noqa: N802 - Qt 命名
        """双击标题栏切换最大化。"""
        if event.button() == Qt.LeftButton:  # type: ignore[attr-defined]
            self._toggle_maximized()


class MainWindow(QMainWindow):
    """桌面影像工作站主窗口。"""

    def __init__(
        self,
        workspace_root: str | Path | None = None,
        parent: QWidget | None = None,
        *,
        model_available_override: bool | None = None,
        appearance_config_dir: str | Path | None = None,
    ) -> None:
        super().__init__(parent)
        self._workspace_root = (
            Path(workspace_root).expanduser().resolve() if workspace_root else None
        )
        self._appearance_config_dir = (
            Path(appearance_config_dir).expanduser()
            if appearance_config_dir is not None
            else None
        )
        self._task: Task | None = None
        self._entries: dict[str, LayerEntry] = {}
        self._cards: dict[str, LayerCard] = {}
        self._current_layer_id: str | None = None
        self._current_preview: Preview | None = None
        self._known_tasks: dict[str, Task] = {}
        self._layer_roles: dict[str, str] = {}
        self._last_ndvi_result: NdviRunResult | None = None
        self._last_algorithm_result: AlgorithmRunResult | None = None
        self._last_report: ReportResult | None = None
        self._report_dialog: ReportViewerDialog | None = None
        self._compare_active = False

        # 只读取当前进程环境；真正的 .env 由 app.main 在创建窗口前加载。
        self._model_available = (
            bool(model_available_override)
            if model_available_override is not None
            else is_model_available()
        )
        self._model_name = current_model_name() if self._model_available else None
        self._conversations: list[ConversationSummary] = []
        self._conversation_id: str | None = None
        self._worker: AgentWorker | None = None
        self._pending_workers: list[AgentWorker] = []
        self._settings_dialog: ModelSettingsDialog | None = None
        self._closing = False

        self.setWindowTitle("rs-agent — 未命名项目")
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Window)
        # 无边框窗口仍需明确启用输入法事件，保证 fcitx/ibus 预编辑与候选框可用。
        self.setAttribute(Qt.WA_InputMethodEnabled, True)
        self.resize(1440, 900)
        self.setMinimumSize(1024, 680)
        self._build_ui()
        self._build_menus()
        self._show_empty_state()
        self._refresh_conversation_panel()
        self.apply_palette(current_palette())

    # ------------------------------------------------------------------
    # 界面搭建
    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        central = QWidget(self)
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.setCentralWidget(central)

        self.title_bar = TitleBar(self)
        self.title_bar.task_chip.setMenu(self._build_task_menu())
        root.addWidget(self.title_bar)

        self.menu_bar = QMenuBar(central)
        root.addWidget(self.menu_bar)

        self.splitter = QSplitter(Qt.Horizontal, central)
        self.splitter.setObjectName("MainSplitter")
        self.splitter.setChildrenCollapsible(False)
        self.splitter.setHandleWidth(6)
        root.addWidget(self.splitter, 1)

        self.left_panel = self._build_left_panel()
        self.center_panel = self._build_center_panel()
        self.center_panel.setMinimumWidth(360)
        self.right_panel = self._build_right_panel()
        self.splitter.addWidget(self.left_panel)
        self.splitter.addWidget(self.center_panel)
        self.splitter.addWidget(self.right_panel)
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setStretchFactor(2, 1)
        # 1440 宽窗口下给对话区约 468px，并允许继续拖动加宽。
        self.splitter.setSizes([280, 692, 468])

    def _build_left_panel(self) -> QWidget:
        panel = QFrame(self)
        panel.setObjectName("SidePanel")
        panel.setMinimumWidth(250)
        panel.setMaximumWidth(380)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        header = QWidget(panel)
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(14, 12, 10, 10)
        header_layout.setSpacing(6)
        title = QLabel("图层", header)
        title.setObjectName("SectionTitle")
        header_layout.addWidget(title)
        self.layer_count = QLabel("0", header)
        self.layer_count.setObjectName("SectionCount")
        header_layout.addWidget(self.layer_count)
        header_layout.addStretch(1)

        self.add_layer_button = QPushButton("＋", header)
        self.add_layer_button.setObjectName("IconButton")
        self.add_layer_button.setToolTip("添加影像图层")
        self.add_layer_button.clicked.connect(self._open_image_dialog)
        header_layout.addWidget(self.add_layer_button)

        self.more_layer_button = QPushButton("⋯", header)
        self.more_layer_button.setObjectName("IconButton")
        self.more_layer_button.setToolTip("更多图层操作")
        more_menu = QMenu(self.more_layer_button)
        show_all = QAction("显示全部图层", more_menu)
        show_all.triggered.connect(self._show_all_layers)
        more_menu.addAction(show_all)
        remove_current = QAction("从列表移除当前图层（不删除文件）", more_menu)
        remove_current.triggered.connect(self._remove_current_layer)
        more_menu.addAction(remove_current)
        reload_action = QAction("重新读取当前图层", more_menu)
        reload_action.triggered.connect(self._reload_current)
        more_menu.addAction(reload_action)
        more_menu.addSeparator()
        task_folder_action = QAction("打开任务文件夹", more_menu)
        task_folder_action.triggered.connect(self._open_task_folder)
        more_menu.addAction(task_folder_action)
        self.more_layer_button.setMenu(more_menu)
        header_layout.addWidget(self.more_layer_button)
        layout.addWidget(header)

        divider = QFrame(panel)
        divider.setObjectName("PanelDivider")
        layout.addWidget(divider)

        self.layer_scroll = QScrollArea(panel)
        self.layer_scroll.setWidgetResizable(True)
        self.layer_container = QWidget(self.layer_scroll)
        self.layer_container.setObjectName("LayerContainer")
        self.layer_layout = QVBoxLayout(self.layer_container)
        self.layer_layout.setContentsMargins(10, 10, 10, 10)
        self.layer_layout.setSpacing(6)
        self.layer_empty = QWidget(self.layer_container)
        self.layer_empty.setObjectName("LayerEmpty")
        empty_layout = QVBoxLayout(self.layer_empty)
        empty_layout.setContentsMargins(4, 14, 4, 4)
        empty_layout.setSpacing(4)
        empty_title = QLabel("暂无图层", self.layer_empty)
        empty_title.setObjectName("SectionTitle")
        empty_hint = QLabel(
            "打开影像后将在此按叠放序列列出。", self.layer_empty
        )
        empty_hint.setObjectName("EmptyHint")
        empty_hint.setWordWrap(True)
        empty_layout.addWidget(empty_title)
        empty_layout.addWidget(empty_hint)
        self.layer_layout.addWidget(self.layer_empty)
        self.layer_layout.addStretch(1)
        self.layer_scroll.setWidget(self.layer_container)
        layout.addWidget(self.layer_scroll, 1)

        divider_bottom = QFrame(panel)
        divider_bottom.setObjectName("PanelDivider")
        layout.addWidget(divider_bottom)
        self.metadata_panel = MetadataPanel(panel)
        layout.addWidget(self.metadata_panel)
        return panel

    def _build_center_panel(self) -> QWidget:
        center = QWidget(self)
        layout = QVBoxLayout(center)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        toolbar = QFrame(center)
        toolbar.setObjectName("PreviewToolbar")
        bar = QHBoxLayout(toolbar)
        bar.setContentsMargins(10, 7, 10, 7)
        bar.setSpacing(4)

        # 导航段：缩小、放大、适应共用一个圆角底，像一段式开关。
        # 平移不再作为可勾选按钮，改为直接按住画布拖动。
        self.nav_group = QFrame(toolbar)
        self.nav_group.setObjectName("ToolbarSegment")
        nav_layout = QHBoxLayout(self.nav_group)
        nav_layout.setContentsMargins(2, 2, 2, 2)
        nav_layout.setSpacing(0)

        self.zoom_out_button = QPushButton("－", self.nav_group)
        self.zoom_out_button.setObjectName("ToolButton")
        self.zoom_out_button.setToolTip("缩小")
        self.zoom_out_button.setCursor(Qt.PointingHandCursor)
        nav_layout.addWidget(self.zoom_out_button)
        nav_layout.addWidget(
            self._toolbar_separator(self.nav_group), 0, Qt.AlignVCenter
        )

        self.zoom_in_button = QPushButton("＋", self.nav_group)
        self.zoom_in_button.setObjectName("ToolButton")
        self.zoom_in_button.setToolTip("放大")
        self.zoom_in_button.setCursor(Qt.PointingHandCursor)
        nav_layout.addWidget(self.zoom_in_button)
        nav_layout.addWidget(
            self._toolbar_separator(self.nav_group), 0, Qt.AlignVCenter
        )

        self.fit_button = QPushButton("适应", self.nav_group)
        self.fit_button.setObjectName("ToolButton")
        self.fit_button.setToolTip("适应窗口")
        self.fit_button.setCursor(Qt.PointingHandCursor)
        nav_layout.addWidget(self.fit_button)

        bar.addWidget(self.nav_group)
        bar.addWidget(self._toolbar_divider(toolbar), 0, Qt.AlignVCenter)

        # 「拉伸」收进下拉关闭态，不再单列标签；分位区间与数值保持不变。
        self.stretch_combo = QComboBox(toolbar)
        self.stretch_combo.setObjectName("ToolbarCombo")
        for text, value in STRETCH_OPTIONS:
            self.stretch_combo.addItem(f"拉伸 · {text}", value)
        self.stretch_combo.setSizeAdjustPolicy(
            QComboBox.AdjustToMinimumContentsLengthWithIcon
        )
        self.stretch_combo.setMinimumContentsLength(0)
        self.stretch_combo.setMinimumWidth(150)
        self.stretch_combo.setToolTip("线性分位拉伸区间")
        bar.addWidget(self.stretch_combo)
        bar.addWidget(self._toolbar_divider(toolbar), 0, Qt.AlignVCenter)

        # 「波段」收进下拉关闭态，选项仍按文件真实波段生成。
        self.bands_combo = QComboBox(toolbar)
        self.bands_combo.setObjectName("ToolbarCombo")
        self.bands_combo.setSizeAdjustPolicy(
            QComboBox.AdjustToMinimumContentsLengthWithIcon
        )
        self.bands_combo.setMinimumContentsLength(0)
        self.bands_combo.setMinimumWidth(152)
        self.bands_combo.setToolTip("按文件实际波段选择灰度或彩色合成")
        self.bands_combo.addItem("—", "empty")
        bar.addWidget(self.bands_combo)

        # 自定义合成时才出现的三个波段框，放在独立小容器里，避免撑乱分组间距。
        self.band_spins_group = QFrame(toolbar)
        self.band_spins_group.setObjectName("ToolbarSpins")
        spins_layout = QHBoxLayout(self.band_spins_group)
        spins_layout.setContentsMargins(0, 0, 0, 0)
        spins_layout.setSpacing(4)
        self.band_spins_group.setVisible(False)
        self.band_spins: list[QSpinBox] = []
        for index in range(3):
            spin = QSpinBox(self.band_spins_group)
            spin.setRange(1, 1)
            spin.setPrefix(f"B{index + 1} ")
            spin.setVisible(False)
            spin.setToolTip(f"自定义第 {index + 1} 个合成波段")
            spins_layout.addWidget(spin)
            self.band_spins.append(spin)
        bar.addWidget(self.band_spins_group)

        bar.addWidget(self._toolbar_divider(toolbar), 0, Qt.AlignVCenter)

        # 对比与分屏/滑动复用导航段的一段式容器：同一个圆角底、很窄的内边距，
        # 子控件之间只用细竖线分隔，不再各自画独立边框。
        self.compare_group = QFrame(toolbar)
        self.compare_group.setObjectName("ToolbarSegment")
        compare_layout = QHBoxLayout(self.compare_group)
        compare_layout.setContentsMargins(2, 2, 2, 2)
        compare_layout.setSpacing(0)

        self.compare_button = QPushButton("对比", self.compare_group)
        self.compare_button.setObjectName("ToolButton")
        self.compare_button.setCheckable(True)
        self.compare_button.setEnabled(False)
        self.compare_button.setToolTip("结果与来源分屏对比；至少需要两个可用图层。")
        self.compare_button.toggled.connect(self._toggle_compare)
        compare_layout.addWidget(self.compare_button)
        compare_layout.addWidget(
            self._toolbar_separator(self.compare_group), 0, Qt.AlignVCenter
        )

        self.compare_mode_combo = QComboBox(self.compare_group)
        self.compare_mode_combo.setObjectName("ToolbarCompareCombo")
        self.compare_mode_combo.addItem("分屏", ComparisonView.MODE_SPLIT)
        self.compare_mode_combo.addItem("滑动", ComparisonView.MODE_SWIPE)
        self.compare_mode_combo.setSizeAdjustPolicy(
            QComboBox.AdjustToMinimumContentsLengthWithIcon
        )
        self.compare_mode_combo.setMinimumContentsLength(0)
        self.compare_mode_combo.setMinimumWidth(64)
        self.compare_mode_combo.setToolTip("在左右分屏与可拖动分割线的滑动对比之间切换")
        self.compare_mode_combo.setEnabled(False)
        self.compare_mode_combo.currentIndexChanged.connect(self._on_compare_mode_changed)
        compare_layout.addWidget(self.compare_mode_combo)
        bar.addWidget(self.compare_group)

        # 对比组之后才是大段留白；导出单独靠右，不并入对比组。
        bar.addStretch(1)

        self.export_button = QPushButton("导出", toolbar)
        self.export_button.setObjectName("PrimaryButton")
        self.export_button.setMinimumWidth(76)
        self.export_button.setToolTip("把当前快视图另存为新图层")
        bar.addWidget(self.export_button)
        layout.addWidget(toolbar)

        self.preview_stack = QStackedWidget(center)
        self.preview_stack.setObjectName("PreviewStack")
        self.empty_state = EmptyState(self.preview_stack)
        self.empty_state.openRequested.connect(self._open_image_dialog)
        self.canvas = PreviewCanvas(self.preview_stack)
        self.compare_view = ComparisonView(self.preview_stack)
        self.preview_stack.addWidget(self.empty_state)
        self.preview_stack.addWidget(self.canvas)
        self.preview_stack.addWidget(self.compare_view)
        layout.addWidget(self.preview_stack, 1)

        status = QFrame(center)
        status.setObjectName("StatusBar")
        status_layout = QHBoxLayout(status)
        status_layout.setContentsMargins(12, 0, 6, 0)
        status_layout.setSpacing(6)
        self.status_label = QLabel(
            "未打开影像 · 投影 — · 坐标 — · 像元 —", status
        )
        self.status_label.setObjectName("StatusText")
        status_layout.addWidget(self.status_label)
        status_layout.addStretch(1)
        self.status_scale = QLabel("", status)
        self.status_scale.setObjectName("StatusAccent")
        status_layout.addWidget(self.status_scale)
        grip = QSizeGrip(status)
        status_layout.addWidget(grip, 0, Qt.AlignRight | Qt.AlignBottom)
        layout.addWidget(status)

        self.zoom_in_button.clicked.connect(self.canvas.zoom_in)
        self.zoom_out_button.clicked.connect(self.canvas.zoom_out)
        self.fit_button.clicked.connect(self.canvas.fit_to_window)
        self.stretch_combo.currentIndexChanged.connect(self._on_stretch_changed)
        self.bands_combo.currentIndexChanged.connect(self._on_bands_changed)
        for spin in self.band_spins:
            spin.valueChanged.connect(self._on_custom_band_changed)
        self.canvas.cursorMoved.connect(self._on_canvas_cursor)
        self.canvas.cursorLeft.connect(self._on_canvas_cursor_left)
        self.canvas.zoomChanged.connect(self._on_canvas_zoom)
        self.export_button.clicked.connect(self._export_dialog)
        return center

    @staticmethod
    def _toolbar_separator(parent: QWidget) -> QFrame:
        """分段控件内部的细竖线，不参与鼠标事件。"""
        separator = QFrame(parent)
        separator.setObjectName("ToolbarSegmentDivider")
        separator.setFixedSize(1, 16)
        separator.setAttribute(Qt.WA_TransparentForMouseEvents)
        return separator

    @staticmethod
    def _toolbar_divider(parent: QWidget) -> QFrame:
        """工具栏组与组之间的竖向分隔。"""
        divider = QFrame(parent)
        divider.setObjectName("ToolbarDivider")
        divider.setFixedSize(1, 18)
        divider.setAttribute(Qt.WA_TransparentForMouseEvents)
        return divider

    def _build_right_panel(self) -> QWidget:
        panel = QFrame(self)
        panel.setObjectName("RightPanel")
        panel.setMinimumWidth(340)
        panel.setMaximumWidth(760)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        header = QWidget(panel)
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(14, 12, 14, 8)
        title = QLabel("助手", header)
        title.setObjectName("SectionTitle")
        header_layout.addWidget(title)
        header_layout.addStretch(1)
        phase = QLabel("第四阶段 · 统一算法与报告", header)
        phase.setObjectName("SectionCount")
        header_layout.addWidget(phase)
        layout.addWidget(header)

        divider = QFrame(panel)
        divider.setObjectName("PanelDivider")
        layout.addWidget(divider)
        self.conversation_panel = ConversationPanel(panel)
        self.conversation_panel.sendRequested.connect(self._send_conversation_message)
        self.conversation_panel.newConversationRequested.connect(self.new_conversation)
        self.conversation_panel.conversationSelected.connect(self.select_conversation)
        self.conversation_panel.historyConversationSelected.connect(
            self._show_history_conversation
        )
        layout.addWidget(self.conversation_panel, 1)
        return panel

    # ------------------------------------------------------------------
    # 菜单
    # ------------------------------------------------------------------
    def _build_menus(self) -> None:
        file_menu = self.menu_bar.addMenu("文件")
        self._add_action(file_menu, "新建任务…", self._create_task_dialog)
        self._add_action(file_menu, "打开任务…", self._open_task_dialog)
        file_menu.addSeparator()
        self._add_action(file_menu, "打开影像…", self._open_image_dialog)
        self._add_action(file_menu, "导出当前预览…", self._export_dialog)
        file_menu.addSeparator()
        self._add_action(file_menu, "退出", self.close)

        edit_menu = self.menu_bar.addMenu("编辑")
        self._add_action(edit_menu, "撤销", None)
        self._add_action(edit_menu, "重做", None)
        edit_menu.addSeparator()
        self.model_settings_action = self._add_action(
            edit_menu, "模型配置…", self.open_model_settings
        )
        self.model_settings_action.setToolTip(
            "填写模型标识、接口地址与密钥；保存到项目本地 .env，密钥不会在界面明文显示。"
        )

        view_menu = self.menu_bar.addMenu("视图")
        self._add_action(view_menu, "适应窗口", self.canvas.fit_to_window)
        self._add_action(view_menu, "放大", self.canvas.zoom_in)
        self._add_action(view_menu, "缩小", self.canvas.zoom_out)
        view_menu.addSeparator()
        self.left_panel_action = self._add_action(
            view_menu, "图层面板", self._toggle_left_panel, checkable=True
        )
        self.left_panel_action.setChecked(True)
        self.right_panel_action = self._add_action(
            view_menu, "助手面板", self._toggle_right_panel, checkable=True
        )
        self.right_panel_action.setChecked(True)

        # 外观子菜单使用互斥选项；选择后立即替换样式表并写入用户偏好。
        appearance_menu = view_menu.addMenu("外观")
        self.appearance_group = QActionGroup(self)
        self.appearance_group.setExclusive(True)
        self.appearance_actions: dict[str, QAction] = {}
        for palette in available_palettes():
            action = self._add_action(
                appearance_menu,
                palette.name,
                lambda _checked=False, chosen=palette.theme_id: self.set_appearance(
                    chosen
                ),
                checkable=True,
            )
            action.setChecked(palette.theme_id == current_theme_id())
            action.setToolTip(f"切换到{palette.name}")
            self.appearance_group.addAction(action)
            self.appearance_actions[palette.theme_id] = action

        process_menu = self.menu_bar.addMenu("处理")
        self.ndvi_action = self._add_action(
            process_menu, "计算指数 / NDVI…", self._choose_index_algorithm
        )
        self.ndvi_action.setToolTip(
            "选择 NDVI、NDWI、EVI 或 SAVI，为已挂图层指定角色，预检网格并引导辐射定标。"
        )
        index_menu = process_menu.addMenu("指数算法")
        for spec in index_algorithms():
            action = self._add_action(
                index_menu,
                spec.name,
                lambda _checked=False, chosen=spec.algorithm_id: self.open_index_algorithm(chosen),
            )
            action.setToolTip(spec.summary)
        atmosphere_menu = process_menu.addMenu("大气校正")
        for algorithm_id in ATMOSPHERE_ALGORITHM_IDS:
            spec = get_algorithm(algorithm_id)
            action = self._add_action(
                atmosphere_menu,
                spec.name,
                lambda _checked=False, chosen=algorithm_id: self._open_algorithm_dialog(chosen),
            )
            action.setToolTip(spec.summary)
        self._add_action(
            process_menu,
            "正射…",
            lambda _checked=False: self._open_algorithm_dialog("ortho"),
        )
        self._add_action(
            process_menu,
            "配准…",
            lambda _checked=False: self._open_algorithm_dialog("registration"),
        )
        process_menu.addSeparator()
        self._add_action(process_menu, "生成报告…", self._generate_report_action)
        self._add_action(process_menu, "打开报告…", self._open_report_action)
        process_menu.addSeparator()
        self._add_action(process_menu, "其它算法…", self._open_algorithm_chooser)

        window_menu = self.menu_bar.addMenu("窗口")
        self._add_action(window_menu, "最小化", self.showMinimized)
        self._add_action(window_menu, "最大化 / 还原", self._toggle_maximized)
        self._add_action(window_menu, "关闭", self.close)

        help_menu = self.menu_bar.addMenu("帮助")
        self._add_action(help_menu, "使用说明", self._show_help)
        self._add_action(help_menu, "关于 rs-agent", self._show_about)

    def set_appearance(self, theme_id: str) -> None:
        """切换外观并保存到用户配置目录，不改任务或项目 ``.env``。"""
        app = QApplication.instance()
        if app is not None:
            palette = switch_application_theme(
                app, theme_id, config_dir=self._appearance_config_dir
            )
        else:  # pragma: no cover - 正常桌面窗口总有 QApplication
            palette = set_current_palette(theme_id)
        self.apply_palette(palette)

    def apply_palette(self, palette: Palette) -> None:
        """刷新主窗口里用内联颜色着色的控件与菜单勾选。

        工具栏已改用 QSS 色板令牌，不再维护单独的拉伸/波段标签颜色。
        """
        for theme_id, action in getattr(self, "appearance_actions", {}).items():
            action.setChecked(theme_id == palette.theme_id)

    @staticmethod
    def _add_action(
        menu: QMenu,
        text: str,
        slot: object,
        *,
        checkable: bool = False,
    ) -> QAction:
        action = QAction(text, menu)
        action.setCheckable(checkable)
        if slot is None:
            action.setEnabled(False)
        else:
            action.triggered.connect(slot)  # type: ignore[arg-type]
        menu.addAction(action)
        return action

    def _build_task_menu(self) -> QMenu:
        menu = QMenu(self)
        self.task_menu = menu
        self._refresh_task_menu()
        return menu

    def _refresh_task_menu(self) -> None:
        if not hasattr(self, "task_menu"):
            return
        self.task_menu.clear()
        new_action = self.task_menu.addAction("新建任务…")
        new_action.triggered.connect(self._create_task_dialog)
        open_action = self.task_menu.addAction("打开任务…")
        open_action.triggered.connect(self._open_task_dialog)
        if self._known_tasks:
            self.task_menu.addSeparator()
            for task in self._known_tasks.values():
                action = self.task_menu.addAction(task.name)
                action.setCheckable(True)
                action.setChecked(self._task is not None and task.root == self._task.root)
                action.triggered.connect(lambda _=False, item=task: self._switch_task(item))

    def open_model_settings(self) -> bool:
        """打开模型配置对话框；保存成功后立即刷新本会话模型状态。"""
        if self._settings_dialog is not None:
            try:
                self._settings_dialog.close()
            except RuntimeError:
                pass
        dialog = ModelSettingsDialog(parent=self)
        self._settings_dialog = dialog
        accepted = bool(dialog.exec())
        self._settings_dialog = None
        if accepted:
            self.refresh_model_status()
        return accepted

    def refresh_model_status(self) -> None:
        """从当前进程环境重新判断模型可用性，不读取 .env 文件。"""
        self._model_available = is_model_available()
        self._model_name = current_model_name() if self._model_available else None
        self._refresh_conversation_panel()

    def _toggle_left_panel(self, checked: bool) -> None:
        self.left_panel.setVisible(checked)

    def _toggle_right_panel(self, checked: bool) -> None:
        self.right_panel.setVisible(checked)

    def _toggle_maximized(self) -> None:
        if self.isMaximized():
            self.showNormal()
        else:
            self.showMaximized()

    # ------------------------------------------------------------------
    # 任务
    # ------------------------------------------------------------------
    def default_workspace_root(self) -> Path:
        """返回用户本地任务根目录，绝不写入仓库。"""
        if self._workspace_root is not None:
            return self._workspace_root
        base = QStandardPaths.writableLocation(QStandardPaths.AppDataLocation)
        root = Path(base) if base else Path.home() / ".local" / "share" / "rs-agent"
        return root / "workspace"

    @property
    def current_task(self) -> Task | None:
        """当前任务。"""
        return self._task

    @property
    def current_layer(self) -> Layer | None:
        """当前选中的图层。"""
        entry = self._entries.get(self._current_layer_id or "")
        return entry.layer if entry is not None else None

    @property
    def current_preview(self) -> Preview | None:
        """当前显示的快视图。"""
        return self._current_preview

    @property
    def last_report(self) -> ReportResult | None:
        """最近一次生成的报告。"""
        return self._last_report

    @property
    def last_algorithm_result(self) -> AlgorithmRunResult | None:
        """最近一次通用算法运行结果。"""
        return self._last_algorithm_result

    def create_task_in(
        self, workspace_root: str | Path, name: str, *, task_id: str | None = None
    ) -> Task:
        """在指定工作区创建任务并设为当前任务。

        用户选定文件夹本身作为扫描根：根这一层以及其中的 ``input/``、
        ``results/`` 里已有的栅格都会自动登记，新任务自己的目录也同样扫描。
        这些文件只按原路径引用，不复制也不移动。
        """
        task = create_task(workspace_root, name, task_id=task_id)
        self._known_tasks[str(task.root)] = task
        self._set_task(task, scan_roots=[workspace_root])
        return task

    def open_task_from(self, task_dir: str | Path) -> Task:
        """打开磁盘上的任务，恢复注册表并扫描未登记的 GeoTIFF。"""
        task = open_task(task_dir)
        self._known_tasks[str(task.root)] = task
        self._set_task(task)
        return task

    def _set_task(
        self,
        task: Task,
        *,
        load_existing: bool | None = None,
        scan_roots: list[str | Path] | None = None,
    ) -> None:
        """切换当前任务：先恢复 layers.json，再自动登记文件夹中的栅格。

        ``scan_roots`` 用于新建任务时额外扫描用户选定的文件夹根、``input/``
        与 ``results/``；``load_existing`` 仅为兼容旧调用保留。
        """
        self._detach_worker()
        self._task = task
        self._conversation_id = None
        self._conversations = []
        self._layer_roles = {}
        self._last_ndvi_result = None
        self._last_algorithm_result = None
        self._last_report = None
        self._clear_entries()
        layers = list_layers(task)
        try:
            # 新建时把用户选定文件夹里已有的栅格一并登记；打开任务只扫任务自身目录。
            layers.extend(register_discovered_layers(task, extra_roots=scan_roots))
        except (OSError, ValueError) as exc:
            if hasattr(self, "conversation_panel"):
                self.conversation_panel.set_status(f"自动扫描任务栅格失败：{exc}")
        for layer in layers:
            self._layer_roles[layer.layer_id] = layer.role
            entry = self._make_entry(layer)
            self._entries[layer.layer_id] = entry
            self._add_layer_card(entry)
        if self._entries:
            self.select_layer(next(iter(self._entries)))
        self._refresh_layers()
        self._refresh_task_menu()
        if not self._entries:
            self._show_empty_state()
        self._update_title()
        # 切换或新建任务时清空上一任务的草稿、@ 提及和候选列表。
        self.conversation_panel.reset_for_task_switch()
        self._refresh_conversation_panel()

    def _make_entry(self, layer: Layer) -> LayerEntry:
        entry = LayerEntry(layer=layer)
        try:
            metadata = read_raster_metadata(layer.path)
        except ValueError as exc:
            entry.load_error = str(exc)
            return entry
        entry.metadata = metadata
        entry.bands = _default_bands(metadata.band_count, metadata)
        return entry

    def _make_result_entry(self, layer: Layer, preview: Preview) -> LayerEntry:
        entry = LayerEntry(layer=layer, bands=preview.bands, preview=preview)
        try:
            entry.metadata = read_raster_metadata(layer.path)
        except ValueError as exc:
            entry.load_error = str(exc)
        return entry

    def _create_task_dialog(self) -> None:
        start = str(self.default_workspace_root().parent)
        folder = QFileDialog.getExistingDirectory(self, "选择任务工作区", start)
        if not folder:
            return
        name, accepted = QInputDialog.getText(self, "新建任务", "任务名称：")
        if not accepted or not name.strip():
            return
        try:
            self.create_task_in(folder, name.strip())
        except (OSError, ValueError) as exc:
            self._show_error("无法新建任务", str(exc))

    def _open_task_dialog(self) -> None:
        folder = QFileDialog.getExistingDirectory(
            self, "打开任务文件夹", str(self.default_workspace_root().parent)
        )
        if not folder:
            return
        try:
            self.open_task_from(folder)
        except (OSError, ValueError) as exc:
            self._show_error("无法打开任务", str(exc))

    def _switch_task(self, task: Task) -> None:
        if self._task is not None and self._task.root == task.root:
            return
        try:
            self.open_task_from(task.root)
        except (OSError, ValueError) as exc:
            self._show_error("无法切换任务", str(exc))

    def _open_task_folder(self) -> None:
        if self._task is None:
            self._show_info("尚未创建任务", "请先新建或打开一个任务。")
            return
        self._show_info("任务文件夹", str(self._task.root))

    # ------------------------------------------------------------------
    # 对话与历史
    # ------------------------------------------------------------------
    @property
    def current_conversation_id(self) -> str | None:
        """当前选中的会话标识。"""
        return self._conversation_id

    @property
    def conversations(self) -> list[ConversationSummary]:
        """当前任务的会话摘要列表。"""
        return list(self._conversations)

    def _metadata_by_path(self) -> dict[str, RasterMetadata | None]:
        """收集窗口内已读取的元数据，供上下文注入复用。"""
        return {
            entry.layer.path: entry.metadata for entry in self._entries.values()
        }

    def build_current_context(self, selected_paths: Sequence[str] | None = None) -> str:
        """生成当前任务文件、本轮 ``@`` 选入文件与已注册工具的上下文文本。"""
        if self._task is None:
            return ""
        try:
            layers = list_layers(self._task)
        except (OSError, ValueError):
            layers = []
        return build_agent_context(
            self._task,
            layers,
            metadata_by_path=self._metadata_by_path(),
            selected_paths=selected_paths,
        )

    def _model_unavailable_reason(self) -> str:
        return (
            "未配置 MODEL，对话已禁用；指数、正射、配准、大气校正、报告、"
            "影像、任务、预览与导出仍可使用。"
        )

    def _refresh_conversation_context(self) -> None:
        """只更新任务内可被 ``@`` 引用的文件，不在对话区生成角色下拉。"""
        if self._task is None:
            layers: list[Layer] = []
        else:
            try:
                layers = list_layers(self._task)
            except (OSError, ValueError):
                layers = []
        available = []
        for layer in layers:
            role = self._layer_roles.get(layer.layer_id, layer.role)
            available.append((layer.display_name, layer.path, role))
        self.conversation_panel.set_available_files(available)

    def _persist_layer_role(
        self, layer_id: str, role: str, *, clear_conflicts: bool = True
    ) -> None:
        """把红光/近红外角色写回图层注册表，并同步内存状态。"""
        if self._task is None:
            return
        try:
            layers = list_layers(self._task)
        except (OSError, ValueError) as exc:
            self._show_error("无法更新图层角色", str(exc))
            return
        target = next((layer for layer in layers if layer.layer_id == layer_id), None)
        if target is None:
            return
        if clear_conflicts and role in {ROLE_RED, ROLE_NIR}:
            for layer in layers:
                if layer.layer_id != layer_id and layer.role == role:
                    try:
                        updated = update_layer_role(
                            self._task, layer.layer_id, ROLE_INPUT
                        )
                    except (OSError, ValueError):
                        continue
                    self._layer_roles[layer.layer_id] = ROLE_INPUT
                    entry = self._entries.get(layer.layer_id)
                    if entry is not None:
                        entry.layer = updated
        try:
            updated_target = update_layer_role(self._task, layer_id, role)
        except (OSError, ValueError) as exc:
            self._show_error("无法更新图层角色", str(exc))
            return
        self._layer_roles[layer_id] = role
        entry = self._entries.get(layer_id)
        if entry is not None:
            entry.layer = updated_target
        self._sync_layer_card_roles()
        self._refresh_conversation_context()

    def _on_layer_card_role_changed(self, layer_id: str, role: str) -> None:
        """接收左侧图层卡片的角色选择，并持久化到当前任务。"""
        self._persist_layer_role(layer_id, role)

    def _sync_layer_card_roles(self) -> None:
        """把任务内的角色状态同步回左侧卡片，包含冲突清理后的旧角色。"""
        for layer_id, card in self._cards.items():
            role = self._layer_roles.get(layer_id, card.role)
            card.set_role(role)

    def _on_layer_role_changed(self, path: str, role: str) -> None:
        """按文件路径更新角色，保留给旧的窗口调用。"""
        if self._task is None:
            return
        try:
            layers = list_layers(self._task)
        except (OSError, ValueError):
            return
        target = next((layer for layer in layers if layer.path == path), None)
        if target is not None:
            self._persist_layer_role(target.layer_id, role)

    def _assign_inferred_role(self, layer: Layer, metadata: RasterMetadata | None) -> Layer:
        """打开影像时按文件名/描述预填红光或近红外角色。"""
        current = self._layer_roles.get(layer.layer_id, layer.role)
        if current not in {ROLE_INPUT, DEFAULT_LAYER_ROLE}:
            return layer
        inferred = infer_role_for_layer(layer, metadata)
        if inferred not in {ROLE_RED, ROLE_NIR}:
            return layer
        if self._task is None:
            return layer
        try:
            updated = update_layer_role(self._task, layer.layer_id, inferred)
        except (OSError, ValueError):
            return layer
        self._layer_roles[layer.layer_id] = inferred
        self._refresh_conversation_context()
        return updated

    def _refresh_conversation_index(self) -> None:
        """从任务文件夹重新读取会话索引并刷新短标签与历史列表。"""
        if self._task is None:
            self._conversations = []
            self._conversation_id = None
            self.conversation_panel.set_conversations([], None)
            self.conversation_panel.set_history([], None)
            return
        summaries = list_conversations(self._task)
        self._conversations = summaries
        known = {summary.conversation_id for summary in summaries}
        if self._conversation_id not in known:
            self._conversation_id = summaries[0].conversation_id if summaries else None
        self.conversation_panel.set_conversations(summaries, self._conversation_id)
        self.conversation_panel.set_history(summaries, self._conversation_id)

    def _refresh_conversation_panel(self) -> None:
        """完整刷新模型状态、会话列表、消息和上下文。"""
        panel = self.conversation_panel
        panel.set_model_available(
            self._model_available,
            "" if self._model_available else self._model_unavailable_reason(),
        )
        if self._task is None:
            self._conversations = []
            self._conversation_id = None
            panel.reset_for_task_switch()
            panel.set_conversations([], None)
            panel.set_messages([])
            panel.set_available_files([])
            panel.set_history([], None)
            panel.set_history_messages([], title="")
            return

        try:
            self._refresh_conversation_index()
        except (OSError, ValueError) as exc:
            self.conversation_panel.set_status(f"无法读取会话索引：{exc}")
        self._refresh_conversation_context()

        if self._conversation_id:
            try:
                conversation = load_conversation(self._task, self._conversation_id)
            except (OSError, ValueError) as exc:
                panel.set_messages([])
                panel.set_history_messages([], title=f"无法读取会话：{exc}")
                return
            panel.set_messages(conversation.messages)
            panel.set_history_messages(conversation.messages, title=conversation.title)
        else:
            panel.set_messages([])
            panel.set_history_messages([], title="")

    def _ensure_conversation(self) -> Conversation | None:
        """保证当前任务至少有一段会话，返回当前会话。"""
        if self._task is None:
            return None
        if self._conversation_id:
            try:
                return load_conversation(self._task, self._conversation_id)
            except (OSError, ValueError):
                self._conversation_id = None
        summaries = list_conversations(self._task)
        if summaries:
            self._conversation_id = summaries[0].conversation_id
        else:
            conversation = create_conversation(self._task)
            self._conversation_id = conversation.conversation_id
        self._refresh_conversation_index()
        return load_conversation(self._task, self._conversation_id)

    def new_conversation(self) -> Conversation | None:
        """在当前任务中新开一段对话，保持已挂图层不变。"""
        if self._worker is not None and self._worker.isRunning():
            self._show_info("助手正在回复", "请等待当前回复结束，再新开一段对话。")
            return None
        if self._task is None:
            self._show_info(
                "尚未创建任务",
                "请先新建或打开任务；多段对话会保存在任务文件夹的 conversations/ 中。",
            )
            return None
        try:
            conversation = create_conversation(self._task)
        except (OSError, ValueError) as exc:
            self._show_error("无法新开对话", str(exc))
            return None
        self._conversation_id = conversation.conversation_id
        self._refresh_conversation_panel()
        return conversation

    def select_conversation(self, conversation_id: str) -> None:
        """切换右侧显示的会话。"""
        if self._task is None:
            return
        if self._worker is not None and self._worker.isRunning():
            self._show_info("助手正在回复", "请等待当前回复结束，再切换对话。")
            return
        try:
            conversation = load_conversation(self._task, conversation_id)
        except (OSError, ValueError) as exc:
            self._show_error("无法读取对话", str(exc))
            return
        self._conversation_id = conversation.conversation_id
        self._refresh_conversation_index()
        self.conversation_panel.set_messages(conversation.messages)
        self.conversation_panel.set_history_messages(
            conversation.messages, title=conversation.title
        )

    def _show_history_conversation(self, conversation_id: str) -> None:
        """在历史页回看指定会话，不切换当前正在使用的对话。"""
        if self._task is None:
            return
        try:
            conversation = load_conversation(self._task, conversation_id)
        except (OSError, ValueError) as exc:
            self._show_error("无法读取历史", str(exc))
            return
        self.conversation_panel.set_history_messages(
            conversation.messages, title=conversation.title
        )

    def _send_conversation_message(self, text: str) -> None:
        """把用户输入交给后台 worker，主线程只处理界面状态。"""
        if not self._model_available:
            return
        if self._worker is not None and self._worker.isRunning():
            return
        message = text.strip()
        if not message:
            return
        selected_paths = self.conversation_panel.mentioned_paths()
        if self._task is None:
            self._show_info(
                "尚未创建任务",
                "请先新建或打开任务；对话历史会写入任务文件夹的 conversations/。",
            )
            return
        try:
            conversation = self._ensure_conversation()
            if conversation is None:
                return
            conversation = append_message(
                self._task, conversation.conversation_id, "user", message
            )
        except (OSError, ValueError) as exc:
            self._show_error("无法保存对话", str(exc))
            return

        self.conversation_panel.clear_input()
        self.conversation_panel.set_messages(conversation.messages)
        self._refresh_conversation_index()
        self.conversation_panel.set_history_messages(
            conversation.messages, title=conversation.title
        )

        history = conversation_history_to_messages(conversation.messages[:-1])
        context = self.build_current_context(selected_paths)
        prompt = f"{context}\n\n用户请求：\n{message}" if context else message
        worker = AgentWorker(prompt, history, model_name=self._model_name)
        worker.completed.connect(self._on_agent_completed)
        worker.failed.connect(self._on_agent_failed)
        worker.finished.connect(self._on_worker_finished)
        self._worker = worker
        self.conversation_panel.set_running(True)
        worker.start()

    def _append_assistant_message(self, content: str) -> Conversation | None:
        if self._task is None or self._conversation_id is None:
            return None
        try:
            return append_message(
                self._task, self._conversation_id, "assistant", content
            )
        except (OSError, ValueError) as exc:
            self.conversation_panel.set_status(f"无法写入对话历史：{exc}")
            return None

    def _on_agent_completed(self, text: str) -> None:
        """worker 成功返回后写入历史并刷新界面。"""
        if self._closing:
            return
        conversation = self._append_assistant_message(text)
        self.conversation_panel.set_running(False)
        if conversation is None:
            return
        self.conversation_panel.set_messages(conversation.messages)
        self._refresh_conversation_index()
        self.conversation_panel.set_history_messages(
            conversation.messages, title=conversation.title
        )

    def _on_agent_failed(self, message: str) -> None:
        """worker 失败时把可继续的说明写回对话，窗口不崩溃。"""
        if self._closing:
            return
        explanation = (
            f"对话未完成：{message}\n\n"
            "已挂文件仍在。可以补充参数、检查模型配置后继续发送，"
            "或换一种说法重试。"
        )
        conversation = self._append_assistant_message(explanation)
        self.conversation_panel.set_running(False)
        if conversation is None:
            return
        self.conversation_panel.set_messages(conversation.messages)
        self._refresh_conversation_index()
        self.conversation_panel.set_history_messages(
            conversation.messages, title=conversation.title
        )

    def _on_worker_finished(self) -> None:
        worker = self.sender()
        if isinstance(worker, AgentWorker):
            if worker is self._worker:
                self._worker = None
            worker.deleteLater()

    def _forget_worker(self, worker: AgentWorker) -> None:
        if worker in self._pending_workers:
            self._pending_workers.remove(worker)

    def _detach_worker(self, wait_ms: int = 2000) -> None:
        """断开旧 worker 的信号并安全等待；窗口关闭时避免线程对象被提前销毁。"""
        worker = self._worker
        self._worker = None
        if worker is None:
            return
        for signal, slot in (
            (worker.completed, self._on_agent_completed),
            (worker.failed, self._on_agent_failed),
            (worker.finished, self._on_worker_finished),
        ):
            try:
                signal.disconnect(slot)
            except (RuntimeError, TypeError):
                pass
        if worker.isRunning():
            worker.requestInterruption()
            if not worker.wait(wait_ms):
                self._pending_workers.append(worker)
                worker.finished.connect(worker.deleteLater)
                worker.finished.connect(lambda: self._forget_worker(worker))
                return
        worker.deleteLater()

    # ------------------------------------------------------------------
    # 影像与图层
    # ------------------------------------------------------------------
    def _open_image_dialog(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            "打开 GeoTIFF",
            str(Path.home()),
            "栅格影像 (*.tif *.tiff *.TIF *.TIFF);;所有文件 (*)",
        )
        if not path:
            return
        try:
            self.open_raster(path)
        except (OSError, ValueError) as exc:
            self._show_error("无法打开影像", str(exc))

    def open_raster(
        self,
        path: str | Path,
        *,
        bands: tuple[int, ...] | None = None,
        percentiles: tuple[float, float] = (2.0, 98.0),
    ) -> Layer:
        """读取影像、确保存在任务、登记输入图层并显示快视图。

        源文件只读取，不复制也不覆盖。还没有当前任务时，会在用户本地
        工作区自动创建一个「未命名任务」。
        """
        source = Path(path).expanduser()
        if not source.is_file():
            raise PreviewError(f"影像文件不存在：{source}")
        metadata = read_raster_metadata(source)
        selected = bands or _default_bands(metadata.band_count, metadata)
        preview = build_preview(
            source,
            max_size=DEFAULT_MAX_SIZE,
            bands=selected,
            percentiles=percentiles,
        )
        if self._task is None:
            self.create_task_in(self.default_workspace_root(), "未命名任务")
        assert self._task is not None
        layer = register_layer(
            self._task,
            source,
            display_name=source.name,
            role=DEFAULT_LAYER_ROLE,
        )
        self._layer_roles[layer.layer_id] = layer.role
        entry = LayerEntry(
            layer=layer,
            metadata=metadata,
            preview=preview,
            bands=selected,
        )
        self._entries[layer.layer_id] = entry
        layer = self._assign_inferred_role(layer, metadata)
        entry.layer = layer
        self._add_layer_card(entry)
        self._refresh_layers()
        self.select_layer(layer.layer_id, force=True)
        self._refresh_conversation_context()
        return layer

    def select_layer(self, layer_id: str, *, force: bool = False) -> None:
        """选中图层；首次选中时才生成快视图，避免占用过多内存。"""
        entry = self._entries.get(layer_id)
        if entry is None:
            return
        if self._current_layer_id == layer_id and not force:
            return
        if self.compare_button.isChecked():
            self.compare_button.setChecked(False)
        self._current_layer_id = layer_id
        for card_id, card in self._cards.items():
            card.set_selected(card_id == layer_id)
        if entry.metadata is None:
            try:
                entry.metadata = read_raster_metadata(entry.layer.path)
                entry.bands = _default_bands(entry.metadata.band_count, entry.metadata)
                entry.load_error = ""
            except ValueError as exc:
                entry.load_error = str(exc)
                self._show_layer_error(entry)
                return
        if entry.preview is None:
            try:
                with self._wait_cursor():
                    entry.preview = build_preview(
                        entry.layer.path,
                        max_size=DEFAULT_MAX_SIZE,
                        bands=entry.bands,
                        percentiles=self._current_percentiles(),
                    )
            except PreviewError as exc:
                entry.load_error = str(exc)
                self._show_layer_error(entry)
                return
        self._sync_controls(entry)
        self._apply_entry_preview(entry)
        self._update_title()

    def _apply_entry_preview(self, entry: LayerEntry) -> None:
        preview = entry.preview
        if preview is None:
            self._show_layer_error(entry)
            return
        if not entry.visible:
            self._current_preview = None
            self.canvas.clear_preview()
            self.preview_stack.setCurrentWidget(self.canvas)
            self._update_metadata(entry)
            self.status_label.setText("图层已隐藏 · 投影 — · 坐标 — · 像元 —")
            self._set_preview_controls_enabled(False)
            return
        self._current_preview = preview
        crs = entry.metadata.crs if entry.metadata is not None else None
        projected = bool(crs is not None and crs.is_projected)
        geographic = bool(crs is not None and crs.is_geographic)
        self.canvas.set_preview(preview, projected=projected, geographic=geographic)
        self.preview_stack.setCurrentWidget(self.canvas)
        self._set_preview_controls_enabled(True)
        self._update_metadata(entry)
        self._update_status(entry)
        self._update_layer_subtitle(entry)

    def _show_layer_error(self, entry: LayerEntry) -> None:
        self._current_preview = None
        self.canvas.clear_preview()
        self.preview_stack.setCurrentWidget(self.canvas)
        self._set_preview_controls_enabled(False)
        self.metadata_panel.clear()
        self.status_label.setText(f"无法显示图层 · {entry.load_error or '读取失败'}")
        self.status_scale.setText("")

    def _update_metadata(self, entry: LayerEntry) -> None:
        if entry.metadata is None:
            self.metadata_panel.clear()
            return
        self.metadata_panel.set_metadata(
            entry.layer.display_name, entry.metadata, entry.composition
        )

    def _refresh_layers(self) -> None:
        # 以真正还挂在容器上的卡片为准，避免已 detach 的旧卡片让计数对不上。
        attached_cards = [
            card
            for card in self._cards.values()
            if card.parent() is self.layer_container
        ]
        self.layer_empty.setVisible(not self._entries)
        self.layer_count.setText(f"{len(attached_cards)}")
        self.metadata_panel.setEnabled(bool(self._entries))
        if hasattr(self, "compare_button"):
            available = len(self._entries) >= 2
            self.compare_button.setEnabled(available)
            if hasattr(self, "compare_mode_combo"):
                self.compare_mode_combo.setEnabled(available)
            if not available and self.compare_button.isChecked():
                self.compare_button.setChecked(False)
            self.compare_button.setToolTip(
                "结果与来源分屏或滑动对比"
                if available
                else "至少需要两个可用图层才能对比。"
            )

    def _add_layer_card(self, entry: LayerEntry) -> None:
        if entry.layer.layer_id in self._cards:
            return
        card = LayerCard(
            entry.layer.layer_id,
            entry.layer.display_name,
            entry.composition,
            visible=entry.visible,
            role=self._layer_roles.get(entry.layer.layer_id, entry.layer.role),
            parent=self.layer_container,
        )
        card.selectRequested.connect(self.select_layer)
        card.visibilityToggled.connect(self._toggle_layer_visibility)
        card.removeRequested.connect(self._remove_layer)
        card.roleChanged.connect(self._on_layer_card_role_changed)
        card.set_selected(entry.layer.layer_id == self._current_layer_id)
        self._cards[entry.layer.layer_id] = card
        insert_at = max(0, self.layer_layout.count() - 2)
        self.layer_layout.insertWidget(insert_at, card)

    def _discard_layer_card(self, card: LayerCard) -> None:
        """立刻把旧卡片从容器中摘下，再交给 Qt 延迟销毁。

        ``removeWidget`` 不会隐藏控件，``deleteLater`` 也要等事件循环处理；
        这里先隐藏并 ``setParent(None)``，保证不再画在旧位置或留在子控件树里。
        """
        card.hide()
        self.layer_layout.removeWidget(card)
        card.setParent(None)
        card.deleteLater()

    def _rebuild_layer_cards(self) -> None:
        for card in list(self._cards.values()):
            self._discard_layer_card(card)
        self._cards.clear()
        for entry in self._entries.values():
            self._add_layer_card(entry)

    def _clear_entries(self) -> None:
        self._current_layer_id = None
        self._current_preview = None
        self._entries.clear()
        self.canvas.clear_preview()
        if hasattr(self, "compare_view"):
            self.compare_view.clear()
        if hasattr(self, "compare_button"):
            self.compare_button.blockSignals(True)
            self.compare_button.setChecked(False)
            self.compare_button.blockSignals(False)
        if hasattr(self, "compare_mode_combo"):
            self.compare_mode_combo.blockSignals(True)
            self.compare_mode_combo.setCurrentIndex(0)
            self.compare_mode_combo.blockSignals(False)
        self._compare_active = False
        self.metadata_panel.clear()
        for card in list(self._cards.values()):
            self._discard_layer_card(card)
        self._cards.clear()

    def _update_layer_subtitle(self, entry: LayerEntry) -> None:
        card = self._cards.get(entry.layer.layer_id)
        if card is not None:
            card.set_subtitle(entry.composition)

    def _toggle_layer_visibility(self, layer_id: str, visible: bool) -> None:
        entry = self._entries.get(layer_id)
        if entry is None:
            return
        entry.visible = visible
        if layer_id == self._current_layer_id:
            self._apply_entry_preview(entry)
        self._refresh_layers()

    def _remove_current_layer(self, *args: object) -> None:
        """菜单动作：移除当前图层，仅改列表与注册表。"""
        if self._current_layer_id:
            self._remove_layer(self._current_layer_id)

    def remove_layer(self, layer_id: str) -> None:
        """公开的移除入口：默认只移出列表，不删除磁盘文件。"""
        self._remove_layer(layer_id)

    def _remove_layer(self, layer_id: str) -> None:
        """从图层列表和 ``layers.json`` 移除一项，不删除磁盘文件。

        如果移除的是当前图层，则自动选中剩余图层中的第一幅；全部移除时回到空状态。
        已挂文件与对话上下文一并刷新。
        """
        entry = self._entries.get(layer_id)
        if entry is None or self._task is None:
            return
        try:
            unregister_layer(self._task, layer_id)
        except (OSError, ValueError) as exc:
            self._show_error("无法从列表移除图层", str(exc))
            return

        was_current = layer_id == self._current_layer_id
        self._entries.pop(layer_id, None)
        self._layer_roles.pop(layer_id, None)
        card = self._cards.pop(layer_id, None)
        if card is not None:
            self._discard_layer_card(card)
        if self.compare_button.isChecked() and was_current:
            self.compare_button.setChecked(False)

        if was_current:
            self._current_layer_id = None
            next_layer_id = next(iter(self._entries), None)
            if next_layer_id is not None:
                self.select_layer(next_layer_id, force=True)
            else:
                self._show_empty_state()
        self._refresh_layers()
        self._refresh_conversation_context()
        self._update_title()

    def _show_all_layers(self) -> None:
        for entry in self._entries.values():
            entry.visible = True
            card = self._cards.get(entry.layer.layer_id)
            if card is not None:
                card.set_visible(True)
        if self._current_layer_id:
            self._apply_entry_preview(self._entries[self._current_layer_id])
        self._refresh_layers()

    def _reload_current(self) -> None:
        if self._current_layer_id is None:
            return
        entry = self._entries[self._current_layer_id]
        entry.preview = None
        entry.metadata = None
        entry.load_error = ""
        self.select_layer(self._current_layer_id, force=True)

    # ------------------------------------------------------------------
    # 预览控制
    # ------------------------------------------------------------------
    def _current_percentiles(self) -> tuple[float, float]:
        value = self.stretch_combo.currentData()
        if isinstance(value, (tuple, list)) and len(value) == 2:
            return (float(value[0]), float(value[1]))
        return (2.0, 98.0)

    @staticmethod
    def _bands_from_data(value: object) -> tuple[int, ...] | None:
        """把下拉框中的 QVariant 波段数据转换成整数元组。"""
        if value is None or isinstance(value, str):
            return None
        if isinstance(value, (tuple, list)) and value:
            return tuple(int(item) for item in value)
        return None

    def _find_bands_index(self, bands: tuple[int, ...]) -> int:
        """手动比较波段元组，避免 QComboBox.findData 对元组的错误匹配。"""
        for index in range(self.bands_combo.count()):
            if self._bands_from_data(self.bands_combo.itemData(index)) == bands:
                return index
        return -1

    def _find_stretch_index(self, percentiles: tuple[float, float]) -> int:
        """手动比较拉伸区间，兼容 PySide 返回的列表形式。"""
        for index in range(self.stretch_combo.count()):
            value = self.stretch_combo.itemData(index)
            if isinstance(value, (tuple, list)) and len(value) == 2:
                candidate = (float(value[0]), float(value[1]))
                if candidate == percentiles:
                    return index
        return -1

    def _current_bands(self) -> tuple[int, ...] | None:
        """返回下拉框当前选择的波段元组；自定义项返回 None。"""
        value = self.bands_combo.currentData()
        return self._bands_from_data(value)

    def _sync_controls(self, entry: LayerEntry) -> None:
        if entry.metadata is None:
            return
        count = entry.metadata.band_count
        self.bands_combo.blockSignals(True)
        self.bands_combo.clear()
        options = composition_options(
            count,
            band_descriptions=entry.metadata.band_descriptions,
            band_tags=entry.metadata.band_tags,
            tags=dict(entry.metadata.tags),
            file_name=Path(entry.metadata.path).name,
        )
        for _text, bands in options:
            label = _composition_label(bands, entry.metadata)
            self.bands_combo.addItem(label, bands)
        self.bands_combo.addItem("自定义波段", None)
        custom = False
        if entry.bands:
            index = self._find_bands_index(entry.bands)
            if index >= 0:
                self.bands_combo.setCurrentIndex(index)
            else:
                custom = True
                self.bands_combo.setCurrentIndex(self.bands_combo.count() - 1)
        self.bands_combo.blockSignals(False)
        self.band_spins_group.setVisible(custom)
        for index, spin in enumerate(self.band_spins):
            spin.blockSignals(True)
            spin.setRange(1, max(1, count))
            if entry.bands and index < len(entry.bands):
                spin.setValue(entry.bands[index])
            spin.setVisible(custom and (count >= 3 or index == 0))
            spin.blockSignals(False)
        self.stretch_combo.blockSignals(True)
        current = self._current_percentiles()
        index = self._find_stretch_index(current)
        if index >= 0:
            self.stretch_combo.setCurrentIndex(index)
        self.stretch_combo.blockSignals(False)

    def _on_stretch_changed(self, index: int) -> None:
        if index < 0 or self._current_layer_id is None:
            return
        entry = self._entries.get(self._current_layer_id)
        if entry is None or entry.bands is None:
            return
        self._rebuild_preview(entry, entry.bands, self._current_percentiles())

    def _on_bands_changed(self, index: int) -> None:
        if index < 0 or self._current_layer_id is None:
            return
        entry = self._entries[self._current_layer_id]
        bands = self._bands_from_data(self.bands_combo.itemData(index))
        custom = bands is None
        count = entry.metadata.band_count if entry.metadata else 1
        self.band_spins_group.setVisible(custom)
        for spin_index, spin in enumerate(self.band_spins):
            spin.setVisible(custom and (count >= 3 or spin_index == 0))
        if custom:
            self._apply_custom_bands()
            return
        self._rebuild_preview(entry, bands, self._current_percentiles())

    def _on_custom_band_changed(self, value: int) -> None:
        if self._bands_from_data(self.bands_combo.currentData()) is not None:
            return
        self._apply_custom_bands()

    def _apply_custom_bands(self) -> None:
        if self._current_layer_id is None:
            return
        entry = self._entries.get(self._current_layer_id)
        if entry is None:
            return
        count = entry.metadata.band_count if entry.metadata else 1
        if count >= 3:
            bands = tuple(spin.value() for spin in self.band_spins)
        else:
            bands = (self.band_spins[0].value(),)
        self._rebuild_preview(entry, bands, self._current_percentiles())

    def _rebuild_preview(
        self,
        entry: LayerEntry,
        bands: tuple[int, ...],
        percentiles: tuple[float, float],
    ) -> None:
        try:
            with self._wait_cursor():
                entry.preview = build_preview(
                    entry.layer.path,
                    max_size=DEFAULT_MAX_SIZE,
                    bands=bands,
                    percentiles=percentiles,
                )
            entry.bands = bands
            entry.load_error = ""
        except PreviewError as exc:
            entry.load_error = str(exc)
            self._show_layer_error(entry)
            return
        if self._current_layer_id == entry.layer.layer_id:
            self._apply_entry_preview(entry)

    def _set_preview_controls_enabled(self, enabled: bool) -> None:
        for widget in (
            self.bands_combo,
            self.stretch_combo,
            self.zoom_in_button,
            self.zoom_out_button,
            self.fit_button,
            self.export_button,
        ):
            widget.setEnabled(enabled)
        for spin in self.band_spins:
            spin.setEnabled(enabled)
        if not enabled:
            self.status_scale.setText("")

    def _on_canvas_zoom(self, zoom: float) -> None:
        if self._current_preview is None:
            self.status_scale.setText("")
            return
        self.status_scale.setText(f"缩放 {int(round(zoom * 100))}%")

    def _on_canvas_cursor(self, x: float, y: float, values: str) -> None:
        if self._current_preview is None:
            return
        if x != x or y != y:  # NaN
            coordinate = "—"
        else:
            coordinate = f"{x:.2f}, {y:.2f}"
        entry = self._entries.get(self._current_layer_id or "")
        metadata = entry.metadata if entry else None
        epsg = "—"
        if metadata is not None and metadata.crs_epsg is not None:
            epsg = f"EPSG:{metadata.crs_epsg}"
        self.status_label.setText(
            f"预览 {self._current_preview.preview_scale_text} · 投影 {epsg} · "
            f"坐标 {coordinate} · 像元 {values}"
        )

    def _on_canvas_cursor_left(self) -> None:
        if self._current_layer_id is None:
            return
        entry = self._entries.get(self._current_layer_id)
        if entry is not None and self._current_preview is not None:
            self._update_status(entry)

    def _update_status(self, entry: LayerEntry) -> None:
        preview = entry.preview
        metadata = entry.metadata
        if preview is None:
            self.status_label.setText(
                "未打开影像 · 投影 — · 坐标 — · 像元 —"
            )
            self.status_scale.setText("")
            return
        epsg = "—"
        if metadata is not None and metadata.crs_epsg is not None:
            epsg = f"EPSG:{metadata.crs_epsg}"
        pyramid = f"L{preview.overview_level}"
        self.status_label.setText(
            f"预览 {preview.preview_scale_text} · 投影 {epsg} · 坐标 — · "
            f"像元 — · 地面分辨率 {preview.ground_resolution_text} · 金字塔 {pyramid}"
        )
        self.status_scale.setText(f"缩放 {self.canvas.zoom_percent}%")

    # ------------------------------------------------------------------
    # NDVI 主路径与结果对比
    # ------------------------------------------------------------------
    def _find_entry_by_path(self, path: str) -> LayerEntry | None:
        """按绝对路径查找窗口内的图层。"""
        target = Path(path).expanduser()
        for entry in self._entries.values():
            try:
                if Path(entry.layer.path).expanduser() == target:
                    return entry
            except OSError:
                continue
        return None

    def _ensure_entry_preview(self, entry: LayerEntry) -> bool:
        """确保图层有快视图；只按目标尺寸降采样，不整幅读取。"""
        if entry.preview is not None:
            return True
        try:
            if entry.metadata is None:
                entry.metadata = read_raster_metadata(entry.layer.path)
            bands = entry.bands or _default_bands(entry.metadata.band_count, entry.metadata)
            entry.preview = build_preview(
                entry.layer.path,
                max_size=DEFAULT_MAX_SIZE,
                bands=bands,
                percentiles=self._current_percentiles(),
            )
            entry.bands = bands
            entry.load_error = ""
            return True
        except (OSError, ValueError) as exc:
            entry.load_error = str(exc)
            return False

    def _comparison_pair(
        self,
    ) -> tuple[LayerEntry, LayerEntry, str, str] | None:
        """选择结果与来源，或当前图层与另一图层的对比组合。"""
        if self._last_ndvi_result is not None:
            result_entry = self._find_entry_by_path(self._last_ndvi_result.output_path)
            source_entry = self._find_entry_by_path(
                self._last_ndvi_result.red_original.path
            )
            if source_entry is None:
                source_entry = self._find_entry_by_path(
                    self._last_ndvi_result.nir_original.path
                )
            if (
                result_entry is not None
                and source_entry is not None
                and self._ensure_entry_preview(result_entry)
                and self._ensure_entry_preview(source_entry)
            ):
                role = self._layer_roles.get(
                    source_entry.layer.layer_id, source_entry.layer.role
                )
                role_text = ROLE_LABELS.get(role, "")
                source_caption = f"来源 · {role_text or source_entry.layer.display_name}"
                return (
                    result_entry,
                    source_entry,
                    f"结果 · NDVI · {result_entry.layer.display_name}",
                    source_caption,
                )
        current = self._entries.get(self._current_layer_id or "")
        others = [
            entry
            for layer_id, entry in self._entries.items()
            if layer_id != self._current_layer_id
        ]
        if current is not None and others:
            if self._ensure_entry_preview(current) and self._ensure_entry_preview(
                others[0]
            ):
                return (
                    current,
                    others[0],
                    f"当前 · {current.layer.display_name}",
                    f"对照 · {others[0].layer.display_name}",
                )
        return None

    def _toggle_compare(self, checked: bool) -> None:
        """在单幅与结果/来源分屏之间切换。"""
        if not checked:
            self._compare_active = False
            self.preview_stack.setCurrentWidget(self.canvas)
            entry = self._entries.get(self._current_layer_id or "")
            if entry is not None:
                self._apply_entry_preview(entry)
            return
        pair = self._comparison_pair()
        if pair is None:
            self._compare_active = False
            self.compare_button.blockSignals(True)
            self.compare_button.setChecked(False)
            self.compare_button.blockSignals(False)
            self.status_label.setText(
                "对比需要两个可显示图层；请先完成一次指数处理或再打开一幅影像。"
            )
            return
        left, right, left_caption, right_caption = pair
        left_meta = left.metadata
        right_meta = right.metadata
        left_projected = bool(left_meta is not None and left_meta.crs is not None and left_meta.crs.is_projected)
        right_projected = bool(right_meta is not None and right_meta.crs is not None and right_meta.crs.is_projected)
        left_geographic = bool(left_meta is not None and left_meta.crs is not None and left_meta.crs.is_geographic)
        right_geographic = bool(right_meta is not None and right_meta.crs is not None and right_meta.crs.is_geographic)
        assert left.preview is not None and right.preview is not None
        self.compare_view.set_pair(
            left.preview,
            right.preview,
            left_caption=left_caption,
            right_caption=right_caption,
            left_projected=left_projected,
            right_projected=right_projected,
            left_geographic=left_geographic,
            right_geographic=right_geographic,
        )
        self.compare_view.set_mode(str(self.compare_mode_combo.currentData()))
        self.preview_stack.setCurrentWidget(self.compare_view)
        self._compare_active = True
        mode_text = "滑动" if self.compare_view.mode == ComparisonView.MODE_SWIPE else "分屏"
        self.status_label.setText(
            f"{mode_text}对比 · 左：{left_caption} · 右：{right_caption}"
        )
        self.status_scale.setText("")

    def _on_compare_mode_changed(self, index: int) -> None:
        """在分屏与滑动对比之间切换，不改动已载入的快视图。"""
        if not hasattr(self, "compare_view"):
            return
        self.compare_view.set_mode(str(self.compare_mode_combo.itemData(index)))
        if self._compare_active:
            mode_text = (
                "滑动" if self.compare_view.mode == ComparisonView.MODE_SWIPE else "分屏"
            )
            self.status_label.setText(mode_text + "对比 · 拖动分割线可查看结果与来源。")

    def _open_ndvi_dialog(self) -> None:
        """打开 NDVI 向导；没有 MODEL 也能走完整计算流程。"""
        if self._task is None:
            self._show_info(
                "尚未创建任务",
                "请先新建或打开任务，再计算 NDVI；结果会写入任务 results/。",
            )
            return
        try:
            layers = list_layers(self._task)
        except (OSError, ValueError) as exc:
            self._show_error("无法读取图层", str(exc))
            return
        if not layers:
            self._show_info(
                "尚未挂上影像",
                "请先打开红光与近红外 GeoTIFF，或打开一个多波段文件。",
            )
            return
        wizard = NdviWizard(
            self._task,
            layers,
            metadata_by_path=self._metadata_by_path(),
            parent=self,
        )
        wizard.runCompleted.connect(self._on_ndvi_completed)
        wizard.exec()

    def _choose_index_algorithm(self) -> None:
        """在 NDVI、NDWI、EVI 与 SAVI 之间选择，再打开对应向导。"""
        specs = index_algorithms()
        names = [spec.name for spec in specs]
        chosen, accepted = QInputDialog.getItem(
            self,
            "选择指数算法",
            "算法：",
            names,
            0,
            False,
        )
        if not accepted:
            return
        try:
            algorithm_id = specs[names.index(chosen)].algorithm_id
        except (ValueError, IndexError):
            return
        self.open_index_algorithm(algorithm_id)

    def open_index_algorithm(self, algorithm_id: str) -> None:
        """按算法标识打开指数向导；NDVI 继续使用原有主路径。"""
        if algorithm_id == "ndvi":
            self._open_ndvi_dialog()
            return
        self._open_algorithm_dialog(algorithm_id)

    def _open_algorithm_dialog(self, algorithm_id: str) -> None:
        """按登记表打开通用算法向导；没有 MODEL 也能使用。"""
        if self._task is None:
            self._show_info(
                "尚未创建任务",
                "请先新建或打开任务；处理结果会写入任务 results/ 或 reports/。",
            )
            return
        try:
            layers = list_layers(self._task)
        except (OSError, ValueError) as exc:
            self._show_error("无法读取图层", str(exc))
            return
        try:
            spec = get_algorithm(algorithm_id)
        except KeyError as exc:
            self._show_error("未知算法", str(exc))
            return
        wizard = AlgorithmWizard(
            self._task,
            layers,
            spec.algorithm_id,
            metadata_by_path=self._metadata_by_path(),
            parent=self,
        )
        wizard.runCompleted.connect(self._on_algorithm_completed)
        wizard.exec()

    def _open_algorithm_chooser(self) -> None:
        """从统一登记表启动其它算法；未接入的向导会说明原因。"""
        specs = list(all_algorithms())
        names = [f"{spec.name} · {spec.result_text}" for spec in specs]
        chosen, accepted = QInputDialog.getItem(
            self,
            "算法目录",
            "选择已登记算法：",
            names,
            0,
            False,
        )
        if not accepted:
            return
        try:
            algorithm_id = specs[names.index(chosen)].algorithm_id
        except (ValueError, IndexError):
            return
        if algorithm_id in {"ndvi", "ndwi", "evi", "savi"}:
            self.open_index_algorithm(algorithm_id)
        else:
            self._open_algorithm_dialog(algorithm_id)

    def _on_algorithm_completed(self, result: object) -> None:
        """登记通用算法结果；报告型结果直接打开内嵌预览。"""
        if self._closing or self._task is None:
            return
        if isinstance(result, NdviRunResult):
            self._on_ndvi_completed(result)
            return
        if not isinstance(result, AlgorithmRunResult):
            self._show_error("结果无法识别", "处理已结束，但返回结果不是可登记的桌面结果。")
            return
        self._last_ndvi_result = None
        self._last_algorithm_result = result
        registered: list[Layer] = []
        first_preview: tuple[Layer, Preview] | None = None
        for path in result.output_paths:
            if not str(path).lower().endswith((".tif", ".tiff")):
                continue
            try:
                layer = register_layer(
                    self._task,
                    path,
                    display_name=f"{Path(path).stem} · {result.name}",
                    role="result",
                )
                preview = build_preview(
                    path,
                    max_size=DEFAULT_MAX_SIZE,
                    bands=(1,),
                    percentiles=self._current_percentiles(),
                )
            except (OSError, ValueError) as exc:
                self._show_error("无法登记处理结果", str(exc))
                continue
            self._layer_roles[layer.layer_id] = "result"
            entry = self._make_result_entry(layer, preview)
            entry.visible = True
            self._entries[layer.layer_id] = entry
            self._add_layer_card(entry)
            registered.append(layer)
            if first_preview is None:
                first_preview = (layer, preview)
        self.conversation_panel.add_result_summary(
            list(result.summary_lines), title=f"{result.name} 已完成"
        )
        self._refresh_layers()
        if registered and first_preview is not None:
            self.select_layer(first_preview[0].layer_id, force=True)
        if result.report_path is not None and not registered:
            self._show_report(result.report_path)
        self._refresh_conversation_context()
        self._update_title()

    def _on_ndvi_completed(self, result: object) -> None:
        """把 worker 写出的 NDVI 登记为结果图层并刷新「这次用了什么」。"""
        if self._closing or not isinstance(result, NdviRunResult):
            return
        if self._task is None:
            return
        self._last_algorithm_result = None
        try:
            layer = register_layer(
                self._task,
                result.output_path,
                display_name=f"{Path(result.output_path).stem} · NDVI",
                role="result",
            )
            self._layer_roles[layer.layer_id] = "result"
            preview = build_preview(
                result.output_path,
                max_size=DEFAULT_MAX_SIZE,
                bands=(1,),
                percentiles=self._current_percentiles(),
            )
        except (OSError, ValueError) as exc:
            self._show_error("无法登记 NDVI 结果", str(exc))
            return
        entry = self._make_result_entry(layer, preview)
        entry.visible = True
        self._entries[layer.layer_id] = entry
        self._add_layer_card(entry)
        self._last_ndvi_result = result
        self.conversation_panel.add_result_summary(
            list(result.summary_lines), title="NDVI 已完成"
        )
        self._refresh_layers()
        self.select_layer(layer.layer_id, force=True)
        self._refresh_conversation_context()

    # ------------------------------------------------------------------
    # 报告
    # ------------------------------------------------------------------
    def generate_report(self) -> ReportResult:
        """把当前任务报告写入 reports/，返回正文与路径。

        没有最近一次运行结果时，仍会根据当前任务图层和元数据生成可读报告。
        """
        if self._task is None:
            raise ValueError("请先新建或打开任务，再生成报告。")
        try:
            layers = list_layers(self._task)
        except (OSError, ValueError) as exc:
            raise ValueError(f"无法读取任务图层：{exc}") from exc
        last_run = self._last_algorithm_result or self._last_ndvi_result
        report = generate_task_report(
            self._task,
            layers,
            metadata_by_path=self._metadata_by_path(),
            last_run=last_run,
        )
        self._last_report = report
        self.status_label.setText(f"报告已写入 {report.path}")
        return report

    def _generate_report_action(self, *args: object) -> None:
        """菜单动作：写报告并在内嵌预览中打开。"""
        try:
            report = self.generate_report()
        except (OSError, ValueError) as exc:
            self._show_error("无法生成报告", str(exc))
            return
        self._show_report(report.path, report.text)

    def open_report(self, path: str | Path) -> ReportViewerDialog:
        """打开指定报告文件；窗口和测试都通过这里进入内嵌预览。"""
        return self._show_report(path)

    def _open_report_action(self, *args: object) -> None:
        """选择任务 reports/ 中已有报告并打开。"""
        if self._task is None:
            self._show_info("尚未创建任务", "请先新建或打开任务，再打开报告。")
            return
        start = str(self._task.reports_dir)
        path, _ = QFileDialog.getOpenFileName(
            self,
            "打开报告",
            start,
            "报告 (*.md *.txt *.json);;所有文件 (*)",
        )
        if not path:
            return
        self._show_report(path)

    def _show_report(self, path: str | Path, text: str | None = None) -> ReportViewerDialog:
        """在非模态内嵌预览中显示报告；测试不会因外部应用挂起。"""
        if self._report_dialog is not None:
            try:
                self._report_dialog.close()
            except RuntimeError:
                pass
        try:
            dialog = ReportViewerDialog(path, text=text, parent=self)
        except (OSError, UnicodeError) as exc:
            self._show_error("无法打开报告", str(exc))
            raise
        self._report_dialog = dialog
        dialog.setAttribute(Qt.WA_DeleteOnClose, True)
        dialog.show()
        return dialog

    def _show_empty_state(self) -> None:
        self._current_preview = None
        self.canvas.clear_preview()
        if hasattr(self, "compare_view"):
            self.compare_view.clear()
        if hasattr(self, "compare_button"):
            self.compare_button.blockSignals(True)
            self.compare_button.setChecked(False)
            self.compare_button.blockSignals(False)
        if hasattr(self, "compare_mode_combo"):
            self.compare_mode_combo.blockSignals(True)
            self.compare_mode_combo.setCurrentIndex(0)
            self.compare_mode_combo.blockSignals(False)
        self._compare_active = False
        self.preview_stack.setCurrentWidget(self.empty_state)
        self.bands_combo.blockSignals(True)
        self.bands_combo.clear()
        self.bands_combo.addItem("—", "empty")
        self.bands_combo.blockSignals(False)
        self.band_spins_group.setVisible(False)
        for spin in self.band_spins:
            spin.setVisible(False)
        self._set_preview_controls_enabled(False)
        self.status_label.setText("未打开影像 · 投影 — · 坐标 — · 像元 —")
        self.status_scale.setText("")
        self.metadata_panel.clear()
        self._refresh_layers()
        self._update_title()

    def _update_title(self) -> None:
        entry = self._entries.get(self._current_layer_id or "")
        if entry is not None:
            subject = entry.layer.display_name
        elif self._task is not None:
            subject = self._task.name
        else:
            subject = "未命名项目"
        title = f"rs-agent — {subject}"
        self.setWindowTitle(title)
        self.title_bar.set_title(title)
        if self._task is None:
            self.title_bar.task_chip.setText("任务 · 未命名")
            self.title_bar.task_chip.setToolTip("尚未创建任务")
        else:
            self.title_bar.task_chip.setText(f"任务 · {self._task.name}")
            self.title_bar.task_chip.setToolTip(str(self._task.root))

    # ------------------------------------------------------------------
    # 导出
    # ------------------------------------------------------------------
    def export_preview(self, destination: str | Path | None = None) -> str:
        """把当前快视图另存为新的 GeoTIFF，并登记为结果图层。"""
        if self._current_preview is None:
            raise PreviewError("当前没有可导出的快视图")
        if self._task is None:
            raise PreviewError("请先新建或打开任务，再导出快视图")
        if destination is None:
            stem = Path(self._current_preview.source_path).stem
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            destination = self._task.results_dir / f"{stem}_预览_{stamp}.tif"
        target = Path(destination).expanduser()
        if target.exists():
            raise PreviewError(f"导出目标已存在，不会覆盖：{target}")
        written = write_preview_geotiff(self._current_preview, target)
        layer = register_layer(
            self._task,
            written,
            display_name=f"{Path(written).stem} · 预览",
            role="result",
        )
        preview = build_preview(
            written,
            max_size=DEFAULT_MAX_SIZE,
            bands=(1, 2, 3) if self._current_preview.is_color else (1,),
        )
        entry = self._make_result_entry(layer, preview)
        entry.visible = True
        self._entries[layer.layer_id] = entry
        self._add_layer_card(entry)
        self._refresh_layers()
        self.select_layer(layer.layer_id, force=True)
        self._refresh_conversation_context()
        return written

    def _export_dialog(self) -> None:
        if self._current_preview is None:
            self._show_info("尚未打开影像", "请先打开一幅 GeoTIFF，再导出快视图。")
            return
        if self._task is None:
            self._show_info("尚未创建任务", "请先新建或打开任务，再导出快视图。")
            return
        default = self._task.results_dir / (
            f"{Path(self._current_preview.source_path).stem}_预览.tif"
        )
        path, _ = QFileDialog.getSaveFileName(
            self,
            "导出当前快视图",
            str(default),
            "GeoTIFF (*.tif *.tiff)",
        )
        if not path:
            return
        try:
            written = self.export_preview(path)
        except (OSError, ValueError) as exc:
            self._show_error("无法导出快视图", str(exc))
            return
        self._show_info(
            "导出完成",
            f"快视图已另存为新图层：\n{written}\n\n"
            "这是预览级 GeoTIFF；完整产品导出留到后续阶段。",
        )

    # ------------------------------------------------------------------
    # 辅助
    # ------------------------------------------------------------------
    def _show_error(self, title: str, message: str) -> None:
        QMessageBox.warning(self, title, message)

    def _show_info(self, title: str, message: str) -> None:
        QMessageBox.information(self, title, message)

    def _show_help(self) -> None:
        self._show_info(
            "使用说明",
            "1. 新建或打开任务，任务文件夹包含 input、results、reports、conversations。\n"
            "2. 打开 GeoTIFF 后，原图会登记为输入图层，快视图只做降采样读取。\n"
            "3. 「处理 → 计算指数 / NDVI…」可选 NDVI、NDWI、EVI、SAVI；为图层指定角色或 "
            "在多波段文件里选波段。系统先按文件头预检网格，不一致时询问重采样方向，"
            "整数影像先引导辐射定标。\n"
            "4. 「处理 → 大气校正 / 正射 / 配准」使用统一算法登记表，并在后台线程调用已有工具；"
            "6S 在当前平台不可用时会明确提示「当前平台不可用 / 需自备 6S」。\n"
            "5. 指数、定标、对齐与整景结果都写入任务 results/，不覆盖原图；结果会登记为新图层。\n"
            "6. 工具栏「对比」可在结果与来源之间切换分屏或滑动模式；处理完成后，"
            "对应结果消息下方可展开「这次用了什么」查看角色、网格、定标与输出路径。\n"
            "7. 「处理 → 生成报告…」把报告写入任务 reports/，可在内嵌预览或本机默认应用中打开。\n"
            f"8. {self._model_unavailable_reason() if not self._model_available else '已配置 MODEL，可在右侧对话中让助手调用已注册工具；输入 @ 可把任务文件选入本轮上下文。'}\n"
            "9. 每段对话保存在任务文件夹的 conversations/ 中，可在「历史」回看；"
            "「编辑 → 模型配置…」可写入项目本地 .env，密钥不会明文显示。",
        )

    def _show_about(self) -> None:
        self._show_info(
            "关于 rs-agent",
            "rs-agent 桌面影像工作站 · 第四阶段\n"
            "任务、图层、元数据、快视图、统一算法登记、任务报告与对话操作层。\n"
            "指数支持 NDVI、NDWI、EVI、SAVI；正射、配准、大气校正复用已有工具，"
            "计算在后台线程执行。\n"
            "报告写入任务 reports/，可在内嵌预览或本机默认应用中打开；"
            "6S 不可用时会明确提示，不伪造系数。\n"
            "对话只在配置 MODEL 后启用，并只从环境读取密钥；"
            "没有模型时处理、报告与其它浏览功能仍可使用。",
        )

    def _wait_cursor(self) -> "_WaitCursor":
        return _WaitCursor()

    def closeEvent(self, event: QCloseEvent) -> None:
        """关闭窗口时断开并等待后台 worker，避免线程对象随窗口提前销毁。"""
        self._closing = True
        self._detach_worker(wait_ms=3000)
        event.accept()


class _WaitCursor:
    """临时切换等待光标，保证读取异常时也能恢复。"""

    def __enter__(self) -> None:
        QApplication.setOverrideCursor(Qt.WaitCursor)

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> None:
        QApplication.restoreOverrideCursor()
