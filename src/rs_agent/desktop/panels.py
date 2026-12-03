"""左侧元数据面板与右侧「对话 / 历史」操作层。"""

from __future__ import annotations

import html
import re
from collections.abc import Sequence
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QTabBar,
    QTabWidget,
    QTextBrowser,
    QTextEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from rs_agent.desktop.conversations import (
    ConversationMessage,
    ConversationSummary,
)
from rs_agent.desktop.ndvi_workflow import ROLE_LABELS
from rs_agent.desktop.raster_metadata import RasterMetadata
from rs_agent.desktop.theme import Palette, current_palette


def _driver_text(metadata: RasterMetadata) -> str:
    """把 GDAL 驱动名转换成中文界面可读文字。"""
    if metadata.driver.upper() == "GTIFF":
        return "GeoTIFF · GTiff"
    return metadata.driver or "未知"


def _resolution_text(metadata: RasterMetadata) -> str:
    """按真实坐标系单位显示像元分辨率。"""
    x_res, y_res = metadata.resolution
    if metadata.crs is None:
        unit = ""
    elif metadata.crs.is_projected:
        unit = " m"
    elif metadata.crs.is_geographic:
        unit = "°"
    else:
        unit = ""
    return f"{x_res:.4g} × {y_res:.4g}{unit}"


def _projection_text(metadata: RasterMetadata) -> str:
    """只显示元数据中确实存在的投影信息。"""
    epsg = metadata.crs_epsg
    if epsg is not None:
        return f"EPSG:{epsg}"
    if metadata.crs is not None:
        return "已定义（无 EPSG）"
    return "未定义"


class MetadataPanel(QFrame):
    """显示当前图层的真实元数据，不虚构获取日期等字段。"""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("MetadataPanel")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 14)
        layout.setSpacing(7)

        title_row = QHBoxLayout()
        title = QLabel("当前图层", self)
        title.setObjectName("MetadataTitle")
        title_row.addWidget(title)
        title_row.addStretch(1)
        layout.addLayout(title_row)

        self.name_label = QLabel("未选择图层", self)
        self.name_label.setObjectName("SectionTitle")
        self.name_label.setWordWrap(False)
        layout.addWidget(self.name_label)

        divider = QFrame(self)
        divider.setObjectName("PanelDivider")
        layout.addWidget(divider)

        self.grid = QGridLayout()
        self.grid.setContentsMargins(0, 2, 0, 0)
        self.grid.setHorizontalSpacing(10)
        self.grid.setVerticalSpacing(5)
        self.grid.setColumnStretch(1, 1)
        layout.addLayout(self.grid)

        self._values: dict[str, QLabel] = {}
        fields = [
            ("类型 / 驱动", "driver"),
            ("尺寸", "size"),
            ("波段数", "bands"),
            ("数据类型", "dtype"),
            ("分辨率", "resolution"),
            ("投影", "projection"),
            ("NoData", "nodata"),
            ("合成方式", "composition"),
        ]
        for row, (label_text, key) in enumerate(fields):
            key_label = QLabel(label_text, self)
            key_label.setObjectName("MetadataKey")
            value_label = QLabel("—", self)
            value_label.setObjectName("MetadataValue")
            value_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
            self.grid.addWidget(key_label, row, 0, Qt.AlignTop)
            self.grid.addWidget(value_label, row, 1, Qt.AlignTop)
            self._values[key] = value_label

        self._empty_hint = QLabel("打开图层后显示真实元数据。", self)
        self._empty_hint.setObjectName("EmptyHint")
        self._empty_hint.setVisible(False)
        layout.addWidget(self._empty_hint)
        self.set_metadata_visible(False)

    def set_metadata_visible(self, visible: bool) -> None:
        """没有选中图层时隐藏字段，只保留提示。"""
        for index in range(self.grid.count()):
            widget = self.grid.itemAt(index).widget()
            if widget is not None:
                widget.setVisible(visible)
        self._empty_hint.setVisible(not visible)
        if not visible:
            self.name_label.setText("未选择图层")

    def set_metadata(
        self,
        name: str,
        metadata: RasterMetadata,
        composition: str,
    ) -> None:
        """填入由 read_raster_metadata 返回的真实字段。"""
        self.set_metadata_visible(True)
        self.name_label.setText(name)
        self.name_label.setToolTip(name)
        dtype = metadata.dtype
        if dtype == "mixed":
            dtype = " / ".join(dict.fromkeys(metadata.band_dtypes))
        values = {
            "driver": _driver_text(metadata),
            "size": f"{metadata.width} × {metadata.height} 像元",
            "bands": f"{metadata.band_count}",
            "dtype": dtype,
            "resolution": _resolution_text(metadata),
            "projection": _projection_text(metadata),
            "nodata": "未设置" if metadata.nodata is None else f"{metadata.nodata:g}",
            "composition": composition,
        }
        for key, text in values.items():
            label = self._values[key]
            label.setText(text)
            label.setToolTip(text)

    def clear(self) -> None:
        """回到未选择图层状态。"""
        self.set_metadata_visible(False)
        for label in self._values.values():
            label.setText("—")
            label.setToolTip("")


def _short_title(title: str, limit: int = 10) -> str:
    """把会话标题压缩成右侧短标签。"""
    text = title.strip() or "未命名对话"
    return text if len(text) <= limit else f"{text[: limit - 1]}…"


def _inline_markdown(text: str) -> str:
    """在已转义文本上渲染行内代码、粗体与斜体，不生成链接或原始 HTML。"""
    code_spans: list[str] = []

    def _stash_code(match: re.Match[str]) -> str:
        code_spans.append(match.group(1))
        return f"\x00code{len(code_spans) - 1}\x00"

    rendered = re.sub(r"`([^`\n]+)`", _stash_code, text)
    rendered = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", rendered)
    rendered = re.sub(
        r"(?<!\*)\*([^*\n]+?)\*(?!\*)", r"<em>\1</em>", rendered
    )
    for index, code in enumerate(code_spans):
        rendered = rendered.replace(f"\x00code{index}\x00", f"<code>{code}</code>")
    return rendered


def _render_message_content(content: str) -> str:
    """把纯文本消息做有限、安全的 Markdown 渲染。

    先整体 ``html.escape``，再只替换行内代码、粗体、斜体与列表；
    链接、图片和原始 HTML 一律保持转义后的文本，避免模型输出被当成标签执行。
    """
    escaped = html.escape(content)
    lines: list[str] = []
    list_tag: str | None = None

    def close_list() -> None:
        nonlocal list_tag
        if list_tag is not None:
            lines.append(f"</{list_tag}>")
            list_tag = None

    for line in escaped.split("\n"):
        unordered = re.match(r"^\s*[*-]\s+(.*)$", line)
        ordered = re.match(r"^\s*\d+\.\s+(.*)$", line)
        if unordered is not None or ordered is not None:
            tag = "ul" if unordered is not None else "ol"
            item = (unordered or ordered).group(1)
            if list_tag != tag:
                close_list()
                lines.append(
                    f'<{tag} style="margin:0 0 8px 0; padding-left:20px;">'
                )
                list_tag = tag
            lines.append(f"<li>{_inline_markdown(item)}</li>")
            continue
        close_list()
        lines.append(f"{_inline_markdown(line)}<br/>")
    close_list()
    return "".join(lines)


def _messages_html(
    messages: Sequence[ConversationMessage],
    empty_hint: str,
    palette: Palette | None = None,
) -> str:
    """把消息渲染成紧凑的工作台文本，不使用大面积聊天气泡。"""
    colors = palette or current_palette()
    if not messages:
        return (
            f'<p style="color:{colors.text_faint}; margin:0;">'
            f"{html.escape(empty_hint)}</p>"
        )
    blocks: list[str] = []
    for message in messages:
        if message.role == "user":
            role, color = "你", colors.text_muted
        else:
            role, color = "助手", colors.sage_bright
        content = _render_message_content(message.content)
        blocks.append(
            f'<p style="margin:0 0 10px 0; color:{colors.text};">'
            f'<span style="color:{color}; font-weight:600;">{role}</span><br/>'
            f"{content}</p>"
        )
    return "".join(blocks)


class MessageView(QFrame):
    """消息流中的一条消息；助手/用户内容共用同一套安全 Markdown 渲染。"""

    def __init__(
        self,
        role: str,
        content: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("MessageView")
        self.role = role
        self.summary_panel: RunSummaryPanel | None = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(3)

        if role == "user":
            role_text, color = "你", current_palette().text_muted
        elif role == "result":
            role_text, color = "处理结果", current_palette().sage_bright
        else:
            role_text, color = "助手", current_palette().sage_bright
        self.role_label = QLabel(role_text, self)
        self.role_label.setObjectName("MessageRole")
        self.role_label.setStyleSheet(f"color: {color}; font-weight: 600;")
        layout.addWidget(self.role_label)

        self.content_label = QLabel(self)
        self.content_label.setObjectName("MessageBody")
        self.content_label.setTextFormat(Qt.RichText)
        self.content_label.setWordWrap(True)
        self.content_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.content_label.setText(_render_message_content(content))
        self.content_label.setSizePolicy(
            QSizePolicy.Expanding, QSizePolicy.Minimum
        )
        layout.addWidget(self.content_label)
        self._layout = layout

    def attach_summary(self, lines: Sequence[str], *, expand: bool = False) -> None:
        """在该条消息下方附加可展开的「这次用了什么」。"""
        panel = RunSummaryPanel(self)
        panel.set_summary(lines, expand=expand)
        self._layout.addWidget(panel)
        self.summary_panel = panel

    def apply_palette(self, palette: Palette) -> None:
        """主题切换时更新角色标签颜色。"""
        color = palette.text_muted if self.role == "user" else palette.sage_bright
        self.role_label.setStyleSheet(f"color: {color}; font-weight: 600;")


class ConversationPanel(QTabWidget):
    """右侧对话与历史操作层。

    面板本身不导入智能体、不创建线程；主窗口通过信号把输入交给后台 worker。
    没有模型时输入与发送按钮禁用，但任务文件仍可通过 ``@`` 查看和引用。
    输入 ``@`` 会弹出任务文件列表，选中的文件以可关闭芯片进入本轮引用，
    并随消息进入上下文；角色绑定只在左侧图层卡片上完成。
    """

    sendRequested = Signal(str)
    newConversationRequested = Signal()
    conversationSelected = Signal(str)
    historyConversationSelected = Signal(str)

    INPUT_MIN_HEIGHT = 64
    INPUT_MAX_HEIGHT = 180
    MENTION_ROW_HEIGHT = 28
    MENTION_MAX_HEIGHT = 148

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._model_available = False
        self._model_reason = "未配置 MODEL，对话已禁用。"
        self._running = False
        self._messages: list[ConversationMessage] = []
        self._conversation_ids: list[str] = []
        self.attached_labels: list[QLabel] = []
        self._available_files: list[tuple[str, str, str]] = []
        self._mentioned_paths: list[str] = []
        self._reference_chips: dict[str, QFrame] = {}
        self.message_widgets: list[MessageView] = []
        self.run_summaries: list[RunSummaryPanel] = []
        self._empty_hint: QLabel | None = None
        self._history_messages: list[ConversationMessage] = []
        self._history_title = ""

        self.setObjectName("PanelTab")
        self.setTabToolTip(0, "在当前任务中向助手描述操作；输入 @ 选入任务文件")
        self.setTabToolTip(1, "回看任务内保存的多段对话历史")
        self.addTab(self._build_conversation_tab(), "对话")
        self.addTab(self._build_history_tab(), "历史")
        self._refresh_interaction()

    # ------------------------------------------------------------------
    # 对话页
    # ------------------------------------------------------------------
    def _build_conversation_tab(self) -> QWidget:
        page = QWidget(self)
        page.setObjectName("PanelPage")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(12, 10, 12, 12)
        layout.setSpacing(8)

        heading_row = QHBoxLayout()
        heading = QLabel("工作台助手", page)
        heading.setObjectName("SectionTitle")
        heading_row.addWidget(heading)
        heading_row.addStretch(1)
        self.new_conversation_button = QPushButton("＋ 新对话", page)
        self.new_conversation_button.setObjectName("OutlineButton")
        self.new_conversation_button.setToolTip("在当前任务中新开一段对话，已挂图层保持不变")
        self.new_conversation_button.clicked.connect(
            self.newConversationRequested.emit
        )
        heading_row.addWidget(self.new_conversation_button)
        layout.addLayout(heading_row)

        self.conversation_tabs = QTabBar(page)
        self.conversation_tabs.setObjectName("ConversationTabBar")
        self.conversation_tabs.setExpanding(False)
        self.conversation_tabs.setDrawBase(False)
        self.conversation_tabs.setUsesScrollButtons(True)
        self.conversation_tabs.setElideMode(Qt.ElideRight)
        self.conversation_tabs.tabBarClicked.connect(self._on_conversation_tab)
        self.conversation_tabs.setVisible(False)
        layout.addWidget(self.conversation_tabs)

        # 消息流占主要高度：逐条消息控件与对应结果摘要都放在这里。
        self.transcript_scroll = QScrollArea(page)
        self.transcript_scroll.setObjectName("MessageScroll")
        self.transcript_scroll.setWidgetResizable(True)
        self.transcript_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.transcript_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.transcript_container = QWidget(self.transcript_scroll)
        self.transcript_container.setObjectName("MessageContainer")
        self.transcript_layout = QVBoxLayout(self.transcript_container)
        self.transcript_layout.setContentsMargins(8, 7, 8, 7)
        self.transcript_layout.setSpacing(12)
        self.transcript_layout.addStretch(1)
        self.transcript_scroll.setWidget(self.transcript_container)
        layout.addWidget(self.transcript_scroll, 1)

        # 只有输入 @ 时才出现的候选浮层，位于消息流和组合框之间。
        self.mention_list = QListWidget(page)
        self.mention_list.setObjectName("MentionList")
        self.mention_list.setFixedHeight(0)
        self.mention_list.setVisible(False)
        self.mention_list.itemClicked.connect(self._on_mention_clicked)
        self.mention_list.itemActivated.connect(self._on_mention_clicked)
        layout.addWidget(self.mention_list)

        # 模型状态只保留输入组合框上方这一条淡提示。
        self.model_status_label = QLabel(page)
        self.model_status_label.setObjectName("ComposerStatus")
        self.model_status_label.setWordWrap(True)
        layout.addWidget(self.model_status_label)

        self.composer = QFrame(page)
        self.composer.setObjectName("Composer")
        composer_layout = QVBoxLayout(self.composer)
        composer_layout.setContentsMargins(8, 7, 8, 7)
        composer_layout.setSpacing(5)

        # 已通过 @ 引用的文件芯片贴在文本区上方；没有引用时不占位置。
        self.reference_container = QWidget(self.composer)
        self.reference_container.setObjectName("ReferenceContainer")
        self.reference_layout = QHBoxLayout(self.reference_container)
        self.reference_layout.setContentsMargins(0, 0, 0, 0)
        self.reference_layout.setSpacing(4)
        self.reference_container.setVisible(False)
        composer_layout.addWidget(self.reference_container)

        self.conversation_input = QTextEdit(self.composer)
        self.conversation_input.setObjectName("conversation_input")
        self.conversation_input.setAttribute(Qt.WA_InputMethodEnabled, True)
        self.conversation_input.setSizePolicy(
            QSizePolicy.Expanding, QSizePolicy.Fixed
        )
        self.conversation_input.textChanged.connect(self._on_input_changed)
        composer_layout.addWidget(self.conversation_input)

        composer_footer = QHBoxLayout()
        composer_footer.setContentsMargins(0, 0, 0, 0)
        composer_footer.addStretch(1)
        self.send_button = QPushButton("发送", self.composer)
        self.send_button.setObjectName("PrimaryButton")
        self.send_button.setMinimumWidth(68)
        self.send_button.clicked.connect(self._on_send_clicked)
        composer_footer.addWidget(self.send_button)
        composer_layout.addLayout(composer_footer)
        layout.addWidget(self.composer)

        self._refresh_reference_chips()
        self._adjust_input_height()
        return page

    def _on_conversation_tab(self, index: int) -> None:
        if index < 0:
            return
        conversation_id = self.conversation_tabs.tabData(index)
        if conversation_id is None:
            self.newConversationRequested.emit()
            return
        self.conversationSelected.emit(str(conversation_id))

    def _on_send_clicked(self) -> None:
        text = self.conversation_input.toPlainText().strip()
        if not text or not self.send_button.isEnabled():
            return
        self.sendRequested.emit(text)

    def _on_input_changed(self) -> None:
        """输入变化时更新发送态、输入高度，并在 ``@`` 后弹出任务文件列表。"""
        self._update_send_enabled()
        self._adjust_input_height()
        self._refresh_mentions()

    def _adjust_input_height(self) -> None:
        """按内容行数增高文本区，超过上限后在文本区内部滚动。"""
        text = self.conversation_input.toPlainText()
        line_count = max(1, text.count("\n") + 1)
        target = self.INPUT_MIN_HEIGHT + (line_count - 1) * 18
        document_height = int(self.conversation_input.document().size().height())
        target = max(target, document_height + 14)
        target = min(self.INPUT_MAX_HEIGHT, max(self.INPUT_MIN_HEIGHT, target))
        self.conversation_input.setFixedHeight(target)

    def _active_mention_span(self) -> tuple[int, int, str] | None:
        """返回光标前 ``@查询`` 的起止位置与查询文本。"""
        text = self.conversation_input.toPlainText()
        cursor_position = self.conversation_input.textCursor().position()
        # setPlainText 在部分 Qt 版本会把光标留在 0；按“末尾 @”处理更符合输入场景。
        if cursor_position == 0 and text:
            cursor_position = len(text)
        prefix = text[:cursor_position]
        match = re.search(r"(?:^|\s)@([^\s@]*)$", prefix)
        if match is None:
            return None
        start = prefix.rfind("@", 0, cursor_position)
        if start < 0:
            return None
        return start, cursor_position, match.group(1)

    def _mention_list_height(self, count: int) -> int:
        """按候选条数收缩列表高度，避免一两条也占满对话区。"""
        if count <= 0:
            return 0
        return min(self.MENTION_MAX_HEIGHT, count * self.MENTION_ROW_HEIGHT + 2)

    def _refresh_mentions(self) -> None:
        """按当前 ``@`` 查询过滤任务文件并显示/隐藏候选列表。"""
        # 先清掉旧候选项，避免切换任务后仍残留上一任务的文件。
        self.mention_list.clear()
        self.mention_list.setFixedHeight(0)
        if not self._model_available:
            self.mention_list.setVisible(False)
            return
        span = self._active_mention_span()
        if span is None or not self._available_files:
            self.mention_list.setVisible(False)
            return
        query = span[2].strip().lower()
        matches = [
            item
            for item in self._available_files
            if not query or query in item[0].lower() or query in item[1].lower()
        ]
        self.mention_list.clear()
        for display_name, path, role in matches:
            role_text = ROLE_LABELS.get(role, role)
            item = QListWidgetItem(f"@ {display_name}    · {role_text}", self.mention_list)
            item.setToolTip(path)
            item.setData(Qt.UserRole, (display_name, path))
        if self.mention_list.count():
            self.mention_list.setCurrentRow(0)
            self.mention_list.setFixedHeight(
                self._mention_list_height(self.mention_list.count())
            )
            self.mention_list.setVisible(True)
        else:
            self.mention_list.setVisible(False)

    def _on_mention_clicked(self, item: QListWidgetItem) -> None:
        payload = item.data(Qt.UserRole)
        if isinstance(payload, tuple) and len(payload) == 2:
            self._insert_mention(str(payload[0]), str(payload[1]))

    def _insert_mention(self, display_name: str, path: str) -> None:
        """把 ``@文件名`` 插入输入框，并记录本轮要注入上下文的路径。"""
        cursor = self.conversation_input.textCursor()
        span = self._active_mention_span()
        if span is not None:
            cursor.setPosition(span[0])
            cursor.setPosition(span[1], QTextCursor.KeepAnchor)
            cursor.insertText(f"@{display_name} ")
        else:
            cursor.insertText(f"@{display_name} ")
        self.conversation_input.setTextCursor(cursor)
        if path not in self._mentioned_paths:
            self._mentioned_paths.append(path)
        self._refresh_reference_chips()
        self.mention_list.setVisible(False)

    def select_mention(self, index: int = 0) -> None:
        """供测试或键盘选择调用：选入候选列表中的一项。"""
        item = self.mention_list.item(index)
        if item is not None:
            self._on_mention_clicked(item)

    def mentioned_paths(self) -> list[str]:
        """返回通过 ``@`` 选入本轮的绝对文件路径。"""
        return list(self._mentioned_paths)

    def _update_send_enabled(self) -> None:
        self.send_button.setEnabled(
            self._model_available
            and not self._running
            and bool(self.conversation_input.toPlainText().strip())
        )

    def _refresh_interaction(self) -> None:
        editable = self._model_available and not self._running
        self.conversation_input.setEnabled(editable)
        if self._model_available:
            self.conversation_input.setPlaceholderText(
                "询问关于当前影像的问题，或输入 @ 引用文件"
            )
        else:
            self.conversation_input.setPlaceholderText("未配置 MODEL，对话已禁用")
        self.new_conversation_button.setEnabled(not self._running)
        self._update_send_enabled()
        if not self._model_available:
            status = self._model_reason or "未配置 MODEL，对话已禁用。"
        elif self._running:
            status = "助手正在后台处理，界面可继续浏览图层。"
        else:
            status = "模型已配置 · 密钥只从环境读取，不会显示在界面。"
        # 只保留组合框上方这一处模型状态，避免同一句话上下重复。
        self.model_status_label.setText(status)

    def input_text(self) -> str:
        """返回输入框中的文本。"""
        return self.conversation_input.toPlainText()

    def clear_input(self) -> None:
        """清空输入框与本轮 @ 选入状态，发送成功后由主窗口调用。"""
        self.conversation_input.clear()
        self._mentioned_paths = []
        self._refresh_reference_chips()
        self._refresh_mentions()

    def reset_for_task_switch(self) -> None:
        """切换或新建任务时清空草稿、@ 提及、候选与旧引用芯片。"""
        self.conversation_input.clear()
        self._mentioned_paths = []
        self._available_files = []
        self.mention_list.clear()
        self.mention_list.setFixedHeight(0)
        self.mention_list.setVisible(False)
        self._refresh_reference_chips()
        self._clear_messages()

    def set_status(self, text: str) -> None:
        """在输入组合框上方显示简短状态或中文错误。"""
        self.model_status_label.setText(text)

    def apply_palette(self, palette: Palette) -> None:
        """主题切换时刷新消息、摘要与历史页里的内联颜色。"""
        for view in self.message_widgets:
            view.apply_palette(palette)
        for summary in self.run_summaries:
            summary.apply_palette(palette)
        if self._history_messages or self._history_title:
            self._render_history(self._history_messages, self._history_title, palette)

    # ------------------------------------------------------------------
    # 会话、消息与上下文
    # ------------------------------------------------------------------
    def set_model_available(self, available: bool, reason: str = "") -> None:
        """更新模型可用状态；只显示「已配置/未配置」，不显示任何密钥。"""
        self._model_available = bool(available)
        if reason:
            self._model_reason = reason
        self._refresh_interaction()

    def set_running(self, running: bool) -> None:
        """在后台运行期间禁用发送，避免并发请求。"""
        self._running = bool(running)
        self._refresh_interaction()

    def set_conversations(
        self,
        summaries: Sequence[ConversationSummary],
        current_id: str | None,
    ) -> None:
        """用短标签展示任务内的多段对话；空态不显示单独的「＋」标签。"""
        self._conversation_ids = [item.conversation_id for item in summaries]
        self.conversation_tabs.blockSignals(True)
        while self.conversation_tabs.count():
            self.conversation_tabs.removeTab(0)
        current_index = -1
        for summary in summaries:
            index = self.conversation_tabs.addTab(_short_title(summary.title))
            self.conversation_tabs.setTabData(index, summary.conversation_id)
            self.conversation_tabs.setTabToolTip(
                index,
                f"{summary.title}\n{summary.updated_at}\n{summary.message_count} 条消息",
            )
            if summary.conversation_id == current_id:
                current_index = index
        if current_index < 0 and summaries:
            current_index = 0
        self.conversation_tabs.setCurrentIndex(current_index)
        self.conversation_tabs.setVisible(bool(summaries))
        self.conversation_tabs.blockSignals(False)

    def set_messages(self, messages: Sequence[ConversationMessage]) -> None:
        """显示当前会话的消息；每条消息都走同一套安全 Markdown 渲染。"""
        self._messages = list(messages)
        self._clear_messages()
        for message in self._messages:
            view = MessageView(message.role, message.content, self.transcript_container)
            self.message_widgets.append(view)
            self._append_transcript_widget(view)
        if not self._messages:
            self._show_empty_hint(
                "还没有消息。在下方输入问题，或输入 @ 引用任务文件。"
            )
        self._scroll_to_bottom(self.transcript_scroll)

    def add_result_summary(
        self,
        lines: Sequence[str],
        *,
        title: str = "处理已完成",
    ) -> MessageView | None:
        """在消息流末尾附加一条结果说明和可展开的「这次用了什么」。"""
        if not lines:
            return None
        self._remove_empty_hint()
        view = MessageView("result", title, self.transcript_container)
        view.attach_summary(list(lines), expand=False)
        self.message_widgets.append(view)
        if view.summary_panel is not None:
            self.run_summaries.append(view.summary_panel)
        self._append_transcript_widget(view)
        self._scroll_to_bottom(self.transcript_scroll)
        return view

    def set_available_files(
        self,
        layers: Sequence[tuple[str, str, str] | tuple[str, str, str, int]],
    ) -> None:
        """更新当前任务可供 ``@`` 引用的文件，不生成常驻附件条或角色下拉。"""
        self._available_files = [
            (entry[0], entry[1], entry[2]) for entry in layers
        ]
        # 任务内文件变化时，已不存在的引用不再保留。
        available_paths = {entry[1] for entry in self._available_files}
        self._mentioned_paths = [
            path for path in self._mentioned_paths if path in available_paths
        ]
        self._refresh_reference_chips()
        # 文件列表更新后立即按当前 @ 查询重建候选，避免显示切换前的旧文件。
        if hasattr(self, "mention_list"):
            self._refresh_mentions()

    def set_attached_layers(
        self,
        layers: Sequence[tuple[str, str, str] | tuple[str, str, str, int]],
    ) -> None:
        """兼容旧调用：只更新可引用文件，不再自动铺满附件芯片。"""
        self.set_available_files(layers)

    def available_files(self) -> list[tuple[str, str, str]]:
        """返回当前任务可被 ``@`` 引用的文件。"""
        return list(self._available_files)

    def _clear_reference_chip_widgets(self) -> None:
        while self.reference_layout.count():
            item = self.reference_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                # 先隐藏并脱离父容器，避免旧任务芯片继续绘制或留在子控件树里。
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()
        self.attached_labels = []
        self._reference_chips = {}

    def _display_name_for_path(self, path: str) -> str:
        """优先使用任务登记名，其次使用磁盘文件名。"""
        for name, available_path, _role in self._available_files:
            if available_path == path:
                return name
        return Path(path).name

    def _refresh_reference_chips(self) -> None:
        """只渲染本轮通过 ``@`` 选入的文件芯片，并带可关闭按钮。"""
        if not hasattr(self, "reference_layout"):
            return
        self._clear_reference_chip_widgets()
        for path in self._mentioned_paths:
            display_name = self._display_name_for_path(path)
            chip = QFrame(self.reference_container)
            chip.setObjectName("FileChip")
            chip_layout = QHBoxLayout(chip)
            chip_layout.setContentsMargins(6, 1, 2, 1)
            chip_layout.setSpacing(3)
            label = QLabel(f"◈ {display_name}", chip)
            label.setObjectName("FileChipLabel")
            label.setToolTip(path)
            chip_layout.addWidget(label)
            close = QToolButton(chip)
            close.setObjectName("ChipClose")
            close.setText("×")
            close.setAutoRaise(True)
            close.setToolTip("从本轮引用中移除")
            close.clicked.connect(
                lambda _checked=False, chosen_path=path: self._remove_mention(
                    chosen_path
                )
            )
            chip_layout.addWidget(close)
            chip.close_button = close  # type: ignore[attr-defined]
            self.reference_layout.addWidget(chip)
            self.attached_labels.append(label)
            self._reference_chips[path] = chip
        self.reference_layout.addStretch(1)
        self.reference_container.setVisible(bool(self._mentioned_paths))

    def _remove_mention(self, path: str) -> None:
        """关闭引用芯片时同步移除路径和输入框里对应的 ``@文件名``。"""
        display_name = self._display_name_for_path(path)
        if path in self._mentioned_paths:
            self._mentioned_paths.remove(path)
        if display_name:
            text = self.conversation_input.toPlainText()
            updated, removed = re.subn(
                rf"@{re.escape(display_name)}[ \t]?", "", text, count=1
            )
            if removed:
                self.conversation_input.setPlainText(updated)
                cursor = self.conversation_input.textCursor()
                cursor.movePosition(QTextCursor.End)
                self.conversation_input.setTextCursor(cursor)
        self._refresh_reference_chips()

    def reference_chip(self, path: str) -> QFrame | None:
        """返回指定路径的引用芯片，供测试检查关闭按钮。"""
        return self._reference_chips.get(path)

    def _clear_messages(self) -> None:
        """清空消息控件、结果摘要和空态提示。"""
        self._empty_hint = None
        while self.transcript_layout.count():
            item = self.transcript_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()
        self.message_widgets = []
        self.run_summaries = []
        self.transcript_layout.addStretch(1)

    def _append_transcript_widget(self, widget: QWidget) -> None:
        self.transcript_layout.insertWidget(
            max(0, self.transcript_layout.count() - 1), widget
        )

    def _show_empty_hint(self, text: str) -> None:
        self._remove_empty_hint()
        hint = QLabel(text, self.transcript_container)
        hint.setObjectName("EmptyHint")
        hint.setWordWrap(True)
        self._empty_hint = hint
        self._append_transcript_widget(hint)

    def _remove_empty_hint(self) -> None:
        hint = self._empty_hint
        self._empty_hint = None
        if hint is not None:
            hint.hide()
            hint.setParent(None)
            hint.deleteLater()

    # ------------------------------------------------------------------
    # 历史页
    # ------------------------------------------------------------------
    def _build_history_tab(self) -> QWidget:
        page = QWidget(self)
        page.setObjectName("PanelPage")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(12, 10, 12, 12)
        layout.setSpacing(8)
        heading = QLabel("处理历史", page)
        heading.setObjectName("SectionTitle")
        layout.addWidget(heading)
        note = QLabel(
            "多段对话按任务保存在 conversations/ 中，点选左侧条目可回看。",
            page,
        )
        note.setObjectName("PlaceholderNote")
        note.setWordWrap(True)
        layout.addWidget(note)

        self.history_list = QListWidget(page)
        self.history_list.setObjectName("HistoryList")
        self.history_list.setMaximumHeight(132)
        self.history_list.itemClicked.connect(self._on_history_item)
        layout.addWidget(self.history_list)

        self.history_transcript = QTextBrowser(page)
        self.history_transcript.setObjectName("HistoryTranscript")
        self.history_transcript.setOpenExternalLinks(False)
        layout.addWidget(self.history_transcript, 1)
        return page

    def _on_history_item(self, item: QListWidgetItem) -> None:
        conversation_id = item.data(Qt.UserRole)
        if conversation_id:
            self.historyConversationSelected.emit(str(conversation_id))

    def set_history(
        self,
        summaries: Sequence[ConversationSummary],
        current_id: str | None,
    ) -> None:
        """在历史页列出任务内所有会话。"""
        self.history_list.blockSignals(True)
        self.history_list.clear()
        selected_row = -1
        for row, summary in enumerate(summaries):
            item = QListWidgetItem(self.history_list)
            item.setText(f"{summary.title} · {summary.message_count} 条")
            item.setToolTip(f"{summary.updated_at}\n{summary.conversation_id}")
            item.setData(Qt.UserRole, summary.conversation_id)
            if summary.conversation_id == current_id:
                selected_row = row
        if summaries and selected_row >= 0:
            self.history_list.setCurrentRow(selected_row)
        self.history_list.blockSignals(False)

    def set_history_messages(
        self,
        messages: Sequence[ConversationMessage],
        *,
        title: str = "",
    ) -> None:
        """在历史页显示某一会话的消息。"""
        self._history_messages = list(messages)
        self._history_title = title
        self._render_history(self._history_messages, self._history_title)

    def _render_history(
        self,
        messages: Sequence[ConversationMessage],
        title: str,
        palette: Palette | None = None,
    ) -> None:
        colors = palette or current_palette()
        prefix = f"{title}\n\n" if title else ""
        body = _messages_html(
            messages,
            "这段会话还没有消息。",
            colors,
        )
        prefix_html = (
            f'<p style="color:{colors.sage}; font-weight:600; margin:0 0 8px 0;">'
            f"{html.escape(prefix.strip())}</p>"
            if prefix.strip()
            else ""
        )
        self.history_transcript.setHtml(prefix_html + body)
        self._scroll_to_bottom(self.history_transcript)

    @staticmethod
    def _scroll_to_bottom(browser: QScrollArea | QTextBrowser) -> None:
        bar = browser.verticalScrollBar()
        bar.setValue(bar.maximum())


class RunSummaryPanel(QFrame):
    """可展开的「这次用了什么」记录。

    显示角色（文件与波段）、网格是否一致或如何对齐、定标参数与输出路径。
    面板只展示调用方传入的文本，不自行读取影像或发起模型请求。
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("RunSummary")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 6, 12, 8)
        layout.setSpacing(4)

        self.toggle_button = QToolButton(self)
        self.toggle_button.setObjectName("RunSummaryToggle")
        self.toggle_button.setText("这次用了什么")
        self.toggle_button.setCheckable(True)
        self.toggle_button.setChecked(False)
        self.toggle_button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.toggle_button.setArrowType(Qt.RightArrow)
        self.toggle_button.setToolTip("展开查看角色、网格、定标参数与输出路径")
        self.toggle_button.toggled.connect(self._on_toggled)
        layout.addWidget(self.toggle_button)

        self.body = QTextBrowser(self)
        self.body.setObjectName("RunSummaryBody")
        self.body.setOpenExternalLinks(False)
        self.body.setMinimumHeight(92)
        self.body.setMaximumHeight(220)
        self.body.setVisible(False)
        layout.addWidget(self.body)

        self._lines: list[str] = []
        self.set_summary([])

    def _on_toggled(self, checked: bool) -> None:
        self.body.setVisible(checked and bool(self._lines))
        self.toggle_button.setArrowType(Qt.DownArrow if checked else Qt.RightArrow)

    def _summary_html(self, palette: Palette | None = None) -> str:
        """按当前色板生成摘要 HTML，供首次展示与主题切换复用。"""
        colors = palette or current_palette()
        blocks = []
        for line in self._lines:
            text = html.escape(line)
            if "：" in text:
                key, value = text.split("：", 1)
                blocks.append(
                    f'<p style="margin:0 0 5px 0; color:{colors.text_muted};">'
                    f'<span style="color:{colors.sage_bright};">{key}：</span>{value}</p>'
                )
            else:
                blocks.append(
                    f'<p style="margin:0 0 5px 0; color:{colors.text_muted};">{text}</p>'
                )
        return "".join(blocks)

    def apply_palette(self, palette: Palette) -> None:
        """主题切换时重绘摘要正文里的内联颜色。"""
        if self._lines:
            self.body.setHtml(self._summary_html(palette))

    def set_summary(self, lines: Sequence[str], *, expand: bool = True) -> None:
        """填入一次运行的说明；空列表时整块隐藏，不再绘制旧占位文案。"""
        self._lines = [str(line) for line in lines]
        if not self._lines:
            self.body.clear()
            self.body.setVisible(False)
            self.toggle_button.blockSignals(True)
            self.toggle_button.setChecked(False)
            self.toggle_button.blockSignals(False)
            self.toggle_button.setArrowType(Qt.RightArrow)
            self.toggle_button.setToolTip("")
            self.toggle_button.setVisible(False)
            self.hide()
            return
        self.body.setHtml(self._summary_html())
        self.toggle_button.setToolTip("\n".join(self._lines))
        self.toggle_button.setVisible(True)
        self.show()
        self.toggle_button.blockSignals(True)
        self.toggle_button.setChecked(bool(expand))
        self.toggle_button.blockSignals(False)
        self.toggle_button.setArrowType(Qt.DownArrow if expand else Qt.RightArrow)
        self.body.setVisible(bool(expand))

    def summary_lines(self) -> list[str]:
        """返回当前摘要文本，便于窗口与测试检查。"""
        return list(self._lines)
