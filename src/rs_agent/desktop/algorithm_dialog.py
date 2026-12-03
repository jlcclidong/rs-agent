"""按统一登记表启动的通用算法向导。

本阶段为指数（NDWI/EVI/SAVI）、正射、配准和大气校正提供真正可走通的
桌面流程：收集带角色的输入 → 只读预检 → 在 QThread 中调用已有工具 →
结果写入任务 results/ 或 reports/。其它已登记能力也能从登记表启动，并在
本向导里看到专业中文说明；尚未提供完整向导时会明确说明原因，而不是假装
可以运行。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QRadioButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from rs_agent.desktop.algorithm_registry import (
    CATEGORY_ATMOSPHERE,
    CATEGORY_INDEX,
    CATEGORY_ORTHO,
    CATEGORY_REGISTRATION,
    ROLE_KIND_DIRECTORY,
    ROLE_KIND_FILE,
    ROLE_KIND_RASTER,
    ROLE_KIND_TEXT,
    AlgorithmRole,
    AlgorithmSpec,
    get_algorithm,
)
from rs_agent.desktop.algorithm_worker import AlgorithmWorker
from rs_agent.desktop.algorithm_workflow import (
    AlgorithmInputInspection,
    IndexJob,
    SceneJob,
    inspect_index_inputs,
)
from rs_agent.desktop.ndvi_workflow import (
    CALIBRATION_CALIBRATE,
    CALIBRATION_CONFIRMED,
    BandSelection,
)
from rs_agent.desktop.raster_metadata import RasterMetadata, read_raster_metadata
from rs_agent.desktop.sixs_availability import check_sixs_availability
from rs_agent.desktop.tasks import Layer, Task
from rs_agent.desktop.theme import Palette, current_palette

SUPPORTED_CATEGORIES = (
    CATEGORY_INDEX,
    CATEGORY_ORTHO,
    CATEGORY_REGISTRATION,
    CATEGORY_ATMOSPHERE,
)
BROWSE_DATA = "__browse__"
EMPTY_DATA = ""


def _metadata_for(
    path: str,
    cache: Mapping[str, RasterMetadata | None] | None,
) -> RasterMetadata | None:
    if cache is not None:
        for key in (path, str(Path(path))):
            if key in cache:
                return cache[key]
    try:
        return read_raster_metadata(path)
    except (OSError, ValueError):
        return None


class RolePicker(QWidget):
    """一个带角色的输入选择行。"""

    changed = Signal()

    def __init__(
        self,
        role: AlgorithmRole,
        layers: Sequence[Layer],
        *,
        metadata_by_path: Mapping[str, RasterMetadata | None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._role = role
        self._layers = list(layers)
        self._metadata_by_path = metadata_by_path
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(5)
        self.combo: QComboBox | None = None
        self.edit: QLineEdit | None = None
        self.text_edit: QPlainTextEdit | None = None
        self.band_spin: QSpinBox | None = None

        if role.kind == ROLE_KIND_RASTER:
            self.combo = QComboBox(self)
            self.combo.setMinimumWidth(260)
            self._populate_layers()
            self.combo.currentIndexChanged.connect(self._on_combo_changed)
            layout.addWidget(self.combo, 1)
            self.band_spin = QSpinBox(self)
            self.band_spin.setRange(1, 1)
            self.band_spin.setPrefix("B")
            self.band_spin.valueChanged.connect(lambda _value: self.changed.emit())
            layout.addWidget(self.band_spin)
            browse = QPushButton("选择文件…", self)
            browse.setObjectName("OutlineButton")
            browse.clicked.connect(self._browse_file)
            layout.addWidget(browse)
        elif role.kind == ROLE_KIND_TEXT:
            self.text_edit = QPlainTextEdit(self)
            self.text_edit.setFixedHeight(64)
            self.text_edit.textChanged.connect(self.changed.emit)
            layout.addWidget(self.text_edit, 1)
        else:
            self.edit = QLineEdit(self)
            self.edit.setPlaceholderText("选择文件夹…" if role.kind == ROLE_KIND_DIRECTORY else "选择文件…")
            self.edit.textChanged.connect(self.changed.emit)
            layout.addWidget(self.edit, 1)
            browse = QPushButton("选择…", self)
            browse.setObjectName("OutlineButton")
            browse.clicked.connect(self._browse_other)
            layout.addWidget(browse)

    def _populate_layers(self) -> None:
        assert self.combo is not None
        self.combo.blockSignals(True)
        self.combo.clear()
        label = "（可选，不指定）" if self._role.optional else "请选择图层或文件…"
        self.combo.addItem(label, EMPTY_DATA)
        for layer in self._layers:
            metadata = _metadata_for(layer.path, self._metadata_by_path)
            count = metadata.band_count if metadata is not None else 1
            self.combo.addItem(
                f"{layer.display_name} · {count} 波段",
                layer.path,
            )
        self.combo.addItem("浏览文件…", BROWSE_DATA)
        self.combo.blockSignals(False)

    def _on_combo_changed(self, _index: int) -> None:
        assert self.combo is not None
        data = self.combo.currentData()
        if data == BROWSE_DATA:
            self._browse_file()
            return
        if data and self.band_spin is not None:
            metadata = _metadata_for(str(data), self._metadata_by_path)
            count = max(1, metadata.band_count if metadata is not None else 1)
            self.band_spin.blockSignals(True)
            self.band_spin.setRange(1, count)
            if self.band_spin.value() > count:
                self.band_spin.setValue(count)
            self.band_spin.blockSignals(False)
        self.changed.emit()

    def _browse_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self,
            f"选择{self._role.label}",
            str(Path.home()),
            "栅格影像 (*.tif *.tiff *.TIF *.TIFF);;所有文件 (*)",
        )
        if path:
            self.set_path(path)
        elif self.combo is not None:
            self.combo.blockSignals(True)
            self.combo.setCurrentIndex(0)
            self.combo.blockSignals(False)
        self.changed.emit()

    def _browse_other(self) -> None:
        if self.edit is None:
            return
        if self._role.kind == ROLE_KIND_DIRECTORY:
            path = QFileDialog.getExistingDirectory(
                self, f"选择{self._role.label}", self.edit.text() or str(Path.home())
            )
        else:
            path, _ = QFileDialog.getOpenFileName(
                self,
                f"选择{self._role.label}",
                self.edit.text() or str(Path.home()),
                "所有文件 (*)",
            )
        if path:
            self.edit.setText(path)

    def set_path(self, path: str, band: int = 1) -> None:
        """为测试和程序化调用设置输入路径。"""
        target = str(Path(path).expanduser())
        if self.combo is not None:
            index = self.combo.findData(target)
            if index < 0:
                self.combo.addItem(Path(target).name, target)
                index = self.combo.count() - 1
            self.combo.setCurrentIndex(index)
            if self.band_spin is not None:
                metadata = _metadata_for(target, self._metadata_by_path)
                count = max(1, metadata.band_count if metadata is not None else 1)
                self.band_spin.setRange(1, count)
                self.band_spin.setValue(max(1, min(count, int(band))))
        elif self.edit is not None:
            self.edit.setText(target)
        elif self.text_edit is not None:
            self.text_edit.setPlainText(target)

    def path(self) -> str:
        """当前输入路径或文本。"""
        if self.combo is not None:
            data = self.combo.currentData()
            return "" if data in {EMPTY_DATA, BROWSE_DATA, None} else str(data)
        if self.edit is not None:
            return self.edit.text().strip()
        if self.text_edit is not None:
            return self.text_edit.toPlainText()
        return ""

    def band(self) -> int:
        """当前波段号，非栅格角色返回 1。"""
        return int(self.band_spin.value()) if self.band_spin is not None else 1

    def selection(self) -> BandSelection | None:
        """返回带波段的栅格选择。"""
        path = self.path()
        if not path:
            return None
        return BandSelection(path=path, band=self.band(), display_name=Path(path).name)


class AlgorithmWizard(QDialog):
    """按算法登记表收集输入并在后台执行的通用向导。"""

    runCompleted = Signal(object)

    def __init__(
        self,
        task: Task,
        layers: Sequence[Layer],
        algorithm_id: str,
        *,
        metadata_by_path: Mapping[str, RasterMetadata | None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._task = task
        self._layers = list(layers)
        self._metadata_by_path = metadata_by_path
        self._spec = get_algorithm(algorithm_id)
        self._worker: AlgorithmWorker | None = None
        self._inspection: AlgorithmInputInspection | None = None
        self._last_result: object | None = None
        self._run_succeeded = False
        self._building = True
        self.role_pickers: dict[str, RolePicker] = {}
        self._supported = self._spec.category in SUPPORTED_CATEGORIES

        self.setWindowTitle(f"{self._spec.name} · 桌面处理")
        self.setMinimumWidth(660)
        self.resize(740, 760)
        self.setModal(True)
        self._build_ui()
        self._building = False
        self._refresh_state()

    # ------------------------------------------------------------------
    # 界面
    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(9)

        heading = QLabel(self._spec.name, self)
        heading.setObjectName("SectionTitle")
        layout.addWidget(heading)
        summary = QLabel(self._spec.summary, self)
        summary.setObjectName("PlaceholderNote")
        summary.setWordWrap(True)
        layout.addWidget(summary)

        meta = QLabel(
            f"网格要求：{self._spec.grid_text}\n"
            f"定标要求：{self._spec.calibration_text}\n"
            f"结果类型：{self._spec.result_text}",
            self,
        )
        meta.setObjectName("PlaceholderNote")
        meta.setWordWrap(True)
        meta.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(meta)

        self.sixs_label = QLabel(self)
        self.sixs_label.setObjectName("PlaceholderNote")
        self.sixs_label.setWordWrap(True)
        self.sixs_label.setVisible(self._spec.requires_sixs)
        layout.addWidget(self.sixs_label)

        self.roles_group = QGroupBox("输入角色", self)
        form = QFormLayout(self.roles_group)
        for role in self._spec.roles:
            picker = RolePicker(
                role,
                self._layers,
                metadata_by_path=self._metadata_by_path,
                parent=self.roles_group,
            )
            picker.changed.connect(self._refresh_state)
            suffix = "（可选）" if role.optional else ""
            form.addRow(f"{role.label}{suffix}", picker)
            hint = QLabel(role.description, self.roles_group)
            hint.setObjectName("PlaceholderNote")
            hint.setWordWrap(True)
            form.addRow("", hint)
            self.role_pickers[role.role_id] = picker
        layout.addWidget(self.roles_group)

        self.preflight_group = QGroupBox("预检", self)
        preflight_layout = QVBoxLayout(self.preflight_group)
        self.preflight_label = QLabel(self.preflight_group)
        self.preflight_label.setObjectName("PlaceholderNote")
        self.preflight_label.setWordWrap(True)
        self.preflight_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        preflight_layout.addWidget(self.preflight_label)
        self.alignment_group = QGroupBox("网格不一致：请选择对齐方式", self.preflight_group)
        align_form = QFormLayout(self.alignment_group)
        self.alignment_combo = QComboBox(self.alignment_group)
        self._populate_alignment_combo()
        self.alignment_combo.currentIndexChanged.connect(self._refresh_state)
        align_form.addRow("对齐参考", self.alignment_combo)
        note = QLabel(
            "只有在你明确选择后才会写出对齐后的新文件；源文件不会被覆盖。",
            self.alignment_group,
        )
        note.setObjectName("PlaceholderNote")
        note.setWordWrap(True)
        align_form.addRow(note)
        self.alignment_group.setVisible(False)
        preflight_layout.addWidget(self.alignment_group)
        layout.addWidget(self.preflight_group)

        self.calibration_group = QGroupBox("定标", self)
        calibration_layout = QVBoxLayout(self.calibration_group)
        self.integer_warning = QLabel(self.calibration_group)
        self.integer_warning.setObjectName("PlaceholderNote")
        self.integer_warning.setWordWrap(True)
        calibration_layout.addWidget(self.integer_warning)
        self.calibrate_radio = QRadioButton(
            "先辐射定标（推荐）：先写出 float32 反射率，再计算指数",
            self.calibration_group,
        )
        self.confirmed_radio = QRadioButton(
            "高级：直接计算，我确认已考虑定标（把下方数值作为 scale / offset）",
            self.calibration_group,
        )
        self.pause_radio = QRadioButton("暂不计算：先检查文件或更换输入", self.calibration_group)
        for radio in (self.calibrate_radio, self.confirmed_radio, self.pause_radio):
            calibration_layout.addWidget(radio)
            radio.toggled.connect(self._refresh_state)
        coeffs = QFormLayout()
        self.gain_spin = QDoubleSpinBox(self.calibration_group)
        self.gain_spin.setDecimals(8)
        self.gain_spin.setRange(-1e9, 1e9)
        self.gain_spin.setValue(0.0001)
        self.gain_spin.setSingleStep(0.0001)
        self.offset_spin = QDoubleSpinBox(self.calibration_group)
        self.offset_spin.setDecimals(8)
        self.offset_spin.setRange(-1e9, 1e9)
        self.offset_spin.setValue(0.0)
        coeffs.addRow("增益 / scale", self.gain_spin)
        coeffs.addRow("偏移 / offset", self.offset_spin)
        calibration_layout.addLayout(coeffs)
        self.calibrate_radio.setChecked(True)
        self.calibration_group.setVisible(False)
        layout.addWidget(self.calibration_group)

        self.options_group = QGroupBox("处理参数", self)
        options = QFormLayout(self.options_group)
        self.soil_spin = QDoubleSpinBox(self.options_group)
        self.soil_spin.setDecimals(4)
        self.soil_spin.setRange(0.0, 10.0)
        self.soil_spin.setValue(1.0 if self._spec.algorithm_id == "evi" else 0.5)
        self.soil_spin.setVisible(self._spec.algorithm_id in {"savi", "evi"})
        options.addRow("土壤调节系数 L", self.soil_spin)
        self.resolution_spin = QDoubleSpinBox(self.options_group)
        self.resolution_spin.setDecimals(6)
        self.resolution_spin.setRange(0.0, 1e9)
        self.resolution_spin.setSpecialValueText("从参考影像或输入读取")
        self.resolution_spin.setVisible(
            self._spec.category in {CATEGORY_ORTHO, CATEGORY_REGISTRATION}
        )
        options.addRow("输出分辨率", self.resolution_spin)
        self.resample_combo = QComboBox(self.options_group)
        self.resample_combo.addItem("双线性", "bilinear")
        self.resample_combo.addItem("最近邻", "nearest")
        self.resample_combo.addItem("三次卷积", "cubic")
        self.resample_combo.setVisible(
            self._spec.category in {CATEGORY_ORTHO, CATEGORY_REGISTRATION}
        )
        options.addRow("重采样方法", self.resample_combo)
        self.model_combo = QComboBox(self.options_group)
        self.model_combo.addItem("平移", "translation")
        self.model_combo.addItem("相似", "similarity")
        self.model_combo.addItem("仿射", "affine")
        self.model_combo.setVisible(self._spec.category == CATEGORY_REGISTRATION)
        options.addRow("配准模型", self.model_combo)
        self.datum_combo = QComboBox(self.options_group)
        self.datum_combo.addItem("椭球高（不做垂直基准改正）", "ellipsoidal")
        self.datum_combo.addItem("正高（请求 GDAL 垂直基准转换）", "orthometric")
        self.datum_combo.setVisible(self._spec.category == CATEGORY_ORTHO)
        options.addRow("DEM 高程基准", self.datum_combo)
        layout.addWidget(self.options_group)

        self.unsupported_label = QLabel(self)
        self.unsupported_label.setObjectName("PlaceholderNote")
        self.unsupported_label.setWordWrap(True)
        if not self._supported:
            self.unsupported_label.setText(
                f"{self._spec.name} 已进入统一登记表，但本阶段的完整向导尚未接入。"
                f"当前可在对话中让助手调用已有工具 {self._spec.tool_names}，"
                "或使用命令行工具；不会在界面里伪造处理结果。"
            )
        self.unsupported_label.setVisible(not self._supported)
        layout.addWidget(self.unsupported_label)

        self.status_label = QLabel("", self)
        self.status_label.setObjectName("PlaceholderNote")
        self.status_label.setWordWrap(True)
        layout.addWidget(self.status_label)
        self.result_label = QLabel("", self)
        self.result_label.setObjectName("PlaceholderNote")
        self.result_label.setWordWrap(True)
        layout.addWidget(self.result_label)
        layout.addStretch(1)

        footer = QHBoxLayout()
        footer.addStretch(1)
        self.close_button = QPushButton("关闭", self)
        self.close_button.setObjectName("OutlineButton")
        self.close_button.clicked.connect(self.reject)
        footer.addWidget(self.close_button)
        self.run_button = QPushButton(f"开始{self._spec.name}", self)
        self.run_button.setObjectName("PrimaryButton")
        self.run_button.setMinimumWidth(150)
        self.run_button.clicked.connect(self._start_run)
        footer.addWidget(self.run_button)
        layout.addLayout(footer)

    def _populate_alignment_combo(self) -> None:
        self.alignment_combo.blockSignals(True)
        self.alignment_combo.clear()
        self.alignment_combo.addItem("先检查文件（中止计算）", "")
        for role in self._spec.raster_roles:
            self.alignment_combo.addItem(
                f"把其它输入重采样到{role.label}网格", role.role_id
            )
        self.alignment_combo.blockSignals(False)

    # ------------------------------------------------------------------
    # 状态与预检
    # ------------------------------------------------------------------
    def role_picker(self, role_id: str) -> RolePicker:
        """按角色标识返回输入选择行，供测试和窗口使用。"""
        return self.role_pickers[role_id]

    def set_role_path(self, role_id: str, path: str, band: int = 1) -> None:
        """程序化设置一个输入路径。"""
        self.role_pickers[role_id].set_path(path, band=band)

    @property
    def inspection(self) -> AlgorithmInputInspection | None:
        """最近一次指数预检结果。"""
        return self._inspection

    @property
    def last_result(self) -> object | None:
        """最近一次成功运行的结果。"""
        return self._last_result

    def _set_sixs_status(self) -> None:
        if not self._spec.requires_sixs:
            return
        executable = self.role_pickers.get("executable")
        chosen = executable.path() if executable is not None else ""
        availability = check_sixs_availability(executable=chosen or None)
        self.sixs_label.setText(availability.message)
        self.sixs_label.setStyleSheet(
            f"color: {current_palette().text_muted}; font-size: 12px;"
        )

    def apply_palette(self, palette: Palette) -> None:
        """主题切换时更新 6S 状态提示的内联颜色。"""
        if self.sixs_label.text():
            self.sixs_label.setStyleSheet(
                f"color: {palette.text_muted}; font-size: 12px;"
            )

    def _refresh_state(self, *args: object) -> None:
        if self._building:
            return
        if self._spec.requires_sixs:
            self._set_sixs_status()
        if not self._supported:
            self.run_button.setEnabled(False)
            return
        required_missing = [
            role.label
            for role in self._spec.required_roles
            if not self.role_pickers[role.role_id].path()
        ]
        if required_missing:
            self.preflight_label.setText("请先选择：" + "、".join(required_missing) + "。")
            self.run_button.setEnabled(False)
            self.calibration_group.setVisible(False)
            self.alignment_group.setVisible(False)
            return

        if self._spec.category == CATEGORY_INDEX:
            self._inspect_index()
        else:
            self._inspect_scene()

    def _inspect_index(self) -> None:
        inputs: dict[str, BandSelection] = {}
        for role in self._spec.roles:
            picker = self.role_pickers[role.role_id]
            selection = picker.selection()
            if selection is not None:
                inputs[role.role_id] = selection
        try:
            inspection = inspect_index_inputs(self._spec.algorithm_id, inputs)
        except (OSError, ValueError) as exc:
            self._inspection = None
            self.preflight_label.setText(f"无法预检：{exc}")
            self.run_button.setEnabled(False)
            return
        self._inspection = inspection
        self.preflight_label.setText(inspection.grid_description)
        inconsistent = not inspection.grid_consistent
        self.alignment_group.setVisible(inconsistent)
        if inconsistent and self.alignment_combo.currentData() in {"", None}:
            self.preflight_label.setText(
                inspection.grid_description
                + "\n\n请选择对齐参考，或保持「先检查文件」并中止计算。"
            )
        self.calibration_group.setVisible(inspection.integer)
        if inspection.integer:
            self.integer_warning.setText(
                "输入包含整数 DN，不能直接当反射率计算指数。"
                "推荐先定标为 float32；高级选项会直接把下方数值作为 scale/offset。"
            )
        self._update_run_enabled(inspection)

    def _inspect_scene(self) -> None:
        self._inspection = None
        self.alignment_group.setVisible(False)
        self.calibration_group.setVisible(False)
        if self._spec.requires_sixs:
            executable = self.role_pickers.get("executable")
            availability = check_sixs_availability(
                executable=(executable.path() if executable else "") or None
            )
            if not availability.available:
                self.preflight_label.setText(availability.message)
                self.run_button.setEnabled(False)
                return
        lines = [f"{role.label}：{self.role_pickers[role.role_id].path()}" for role in self._spec.roles if self.role_pickers[role.role_id].path()]
        self.preflight_label.setText(
            "输入已收集。\n" + "\n".join(lines) + "\n处理将在后台线程执行。"
        )
        self.run_button.setEnabled(True)

    def _update_run_enabled(self, inspection: AlgorithmInputInspection) -> None:
        running = self._worker is not None and self._worker.isRunning()
        if running:
            self.run_button.setEnabled(False)
            return
        inconsistent = not inspection.grid_consistent
        abort = inconsistent and self.alignment_combo.currentData() in {"", None}
        paused = inspection.integer and self.pause_radio.isChecked()
        if self._spec.requires_sixs:
            executable = self.role_pickers.get("executable")
            availability = check_sixs_availability(
                executable=(executable.path() if executable else "") or None
            )
            if not availability.available:
                self.run_button.setEnabled(False)
                return
        self.run_button.setEnabled(not abort and not paused)

    # ------------------------------------------------------------------
    # 构建请求与运行
    # ------------------------------------------------------------------
    def build_job(self) -> IndexJob | SceneJob:
        """根据界面选择生成后台 worker 请求。"""
        if not self._supported:
            raise ValueError(
                f"{self._spec.name} 的完整桌面向导尚未接入；请使用对话或命令行工具。"
            )
        if self._spec.category == CATEGORY_INDEX:
            inputs: dict[str, BandSelection] = {}
            for role in self._spec.roles:
                picker = self.role_pickers[role.role_id]
                selection = picker.selection()
                if selection is None:
                    if role.optional:
                        continue
                    raise ValueError(f"请先选择{role.label}")
                inputs[role.role_id] = selection
            if self._inspection is None:
                raise ValueError("尚未完成输入预检")
            inspection = self._inspection
            if inspection.integer:
                if self.pause_radio.isChecked():
                    raise ValueError("当前选择为暂不计算")
                mode = (
                    CALIBRATION_CONFIRMED
                    if self.confirmed_radio.isChecked()
                    else CALIBRATION_CALIBRATE
                )
            else:
                mode = "auto"
            alignment_reference: str | None = None
            if not inspection.grid_consistent:
                chosen = self.alignment_combo.currentData()
                if chosen in {"", None}:
                    raise ValueError("当前选择为先检查文件并中止计算")
                alignment_reference = str(chosen)
            return IndexJob(
                algorithm_id=self._spec.algorithm_id,
                results_dir=self._task.results_dir,
                reports_dir=self._task.reports_dir,
                inputs=inputs,
                calibration_mode=mode,
                gain=float(self.gain_spin.value()),
                offset=float(self.offset_spin.value()),
                alignment_reference=alignment_reference,
                resampling=str(self.resample_combo.currentData()),
                output_name=self._spec.algorithm_id.upper(),
                soil_l=(
                    float(self.soil_spin.value())
                    if self._spec.algorithm_id in {"savi", "evi"}
                    else None
                ),
            )

        inputs: dict[str, str] = {}
        for role in self._spec.roles:
            picker = self.role_pickers[role.role_id]
            value = picker.path()
            if value:
                inputs[role.role_id] = value
            elif not role.optional:
                raise ValueError(f"请先选择{role.label}")
        if self._spec.requires_sixs:
            availability = check_sixs_availability(
                executable=inputs.get("executable") or None
            )
            if not availability.available:
                raise ValueError(availability.message)
        options = {
            "resolution": float(self.resolution_spin.value()),
            "resample": str(self.resample_combo.currentData()),
            "model": str(self.model_combo.currentData()),
            "dem_height_datum": str(self.datum_combo.currentData()),
        }
        return SceneJob(
            algorithm_id=self._spec.algorithm_id,
            results_dir=self._task.results_dir,
            reports_dir=self._task.reports_dir,
            inputs=inputs,
            options=options,
            output_name=self._spec.algorithm_id,
        )

    def _start_run(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            return
        try:
            job = self.build_job()
        except (OSError, ValueError) as exc:
            self.status_label.setText(f"无法开始：{exc}")
            return
        self.result_label.clear()
        self.status_label.setText("进行中：正在后台执行已登记算法…")
        self.run_button.setEnabled(False)
        self._run_succeeded = False
        worker = AlgorithmWorker(job, self)
        worker.progress.connect(self._on_progress)
        worker.completed.connect(self._on_completed)
        worker.failed.connect(self._on_failed)
        worker.finished.connect(self._on_finished)
        self._worker = worker
        worker.start()

    def _on_progress(self, message: str) -> None:
        self.status_label.setText(message)

    def _on_completed(self, result: object) -> None:
        self._last_result = result
        self._run_succeeded = True
        output = getattr(result, "output_path", None)
        report = getattr(result, "report_path", None)
        if output:
            self.status_label.setText(f"完成：{output}")
            self.result_label.setText("结果已写入 " + str(output))
        elif report:
            self.status_label.setText(f"完成：{report}")
            self.result_label.setText("报告已写入 " + str(report))
        else:
            self.status_label.setText("完成。")
        self.runCompleted.emit(result)

    def _on_failed(self, message: str) -> None:
        self.status_label.setText(f"处理失败：{message}")
        self.run_button.setEnabled(True)

    def _on_finished(self) -> None:
        worker = self.sender()
        if isinstance(worker, AlgorithmWorker):
            if worker is self._worker:
                self._worker = None
            worker.deleteLater()
        if self._inspection is not None:
            self._update_run_enabled(self._inspection)
        elif self._supported:
            self.run_button.setEnabled(True)
        if self._run_succeeded:
            self.accept()

    def closeEvent(self, event: object) -> None:  # noqa: N802 - Qt 命名
        """处理进行中不销毁线程，提示用户等待。"""
        if self._worker is not None and self._worker.isRunning():
            QMessageBox.information(
                self,
                "处理进行中",
                "后台处理仍在进行，请等待完成后再关闭。",
            )
            event.ignore()  # type: ignore[attr-defined]
            return
        super().closeEvent(event)  # type: ignore[arg-type]
