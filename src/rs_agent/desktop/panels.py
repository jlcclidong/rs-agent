"""左侧元数据面板与右侧占位面板。"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from rs_agent.desktop.raster_metadata import RasterMetadata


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


class ConversationPanel(QTabWidget):
    """右侧「对话 / 履历」占位面板。

    第一阶段只提供禁用占位，不创建线程、消息历史，也不导入任何模型代码。
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("PanelTab")
        self.setTabToolTip(0, "下一阶段再接入对话")
        self.addTab(self._build_conversation_tab(), "对话")
        self.addTab(self._build_history_tab(), "履历")

    def _build_conversation_tab(self) -> QWidget:
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(14, 12, 14, 14)
        layout.setSpacing(10)

        heading = QLabel("工作台助手", page)
        heading.setObjectName("SectionTitle")
        layout.addWidget(heading)

        note = QLabel(
            "下一阶段再接入对话。本版本只提供任务、图层与快视图，"
            "不会调用模型，也不会发送请求。",
            page,
        )
        note.setObjectName("PlaceholderNote")
        note.setWordWrap(True)
        layout.addWidget(note)

        chips = QGridLayout()
        chips.setHorizontalSpacing(6)
        chips.setVerticalSpacing(6)
        actions = [
            "计算指数 / NDVI",
            "大气校正",
            "正射",
            "配准",
            "导出",
            "生成报告",
        ]
        for index, text in enumerate(actions):
            chip = QPushButton(text, page)
            chip.setObjectName("ActionChip")
            chip.setEnabled(False)
            chip.setToolTip("第一阶段尚未实现；算法接线留到后续阶段。")
            chips.addWidget(chip, index // 2, index % 2)
        layout.addLayout(chips)
        layout.addStretch(1)

        self.conversation_input = QTextEdit(page)
        self.conversation_input.setObjectName("conversation_input")
        self.conversation_input.setPlaceholderText("下一阶段再接入对话")
        self.conversation_input.setFixedHeight(78)
        self.conversation_input.setEnabled(False)
        layout.addWidget(self.conversation_input)

        footer = QHBoxLayout()
        status = QLabel("模型未连接 · 本阶段禁用", page)
        status.setObjectName("PlaceholderNote")
        footer.addWidget(status)
        footer.addStretch(1)
        self.send_button = QPushButton("发送", page)
        self.send_button.setEnabled(False)
        self.send_button.setToolTip("下一阶段再接入对话。")
        footer.addWidget(self.send_button)
        layout.addLayout(footer)
        return page

    def _build_history_tab(self) -> QWidget:
        page = QWidget(self)
        layout = QVBoxLayout(page)
        layout.setContentsMargins(14, 12, 14, 14)
        layout.setSpacing(8)
        heading = QLabel("处理履历", page)
        heading.setObjectName("SectionTitle")
        layout.addWidget(heading)
        note = QLabel(
            "暂无处理履历。后续阶段会在这里记录任务操作和运行结果。",
            page,
        )
        note.setObjectName("PlaceholderNote")
        note.setWordWrap(True)
        layout.addWidget(note)
        layout.addStretch(1)
        return page
