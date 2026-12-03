"""NDVI 桌面向导：角色绑定、网格预检、定标引导与后台计算。

窗口只收集选择并在后台 worker 中计算。预检只读文件头；只有用户确认后才会
产生对齐新文件。没有配置 ``MODEL`` 时本向导仍可完整使用。
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from rs_agent.desktop.alignment import ALIGN_NIR_TO_RED, ALIGN_RED_TO_NIR
from rs_agent.desktop.compute_worker import NdviComputeWorker
from rs_agent.desktop.ndvi_workflow import (
    CALIBRATION_AUTO,
    CALIBRATION_CALIBRATE,
    CALIBRATION_CONFIRMED,
    BandSelection,
    NdviInputInspection,
    NdviJob,
    NdviRunResult,
    infer_ndvi_selection,
    inspect_ndvi_inputs,
)
from rs_agent.desktop.raster_metadata import RasterMetadata, read_raster_metadata
from rs_agent.desktop.tasks import Layer, Task

MODE_TWO_FILES = "two_files"
MODE_MULTIBAND = "multiband"

ALIGN_INSPECT_ONLY = "inspect_only"


def _metadata_for(
    layer: Layer,
    metadata_by_path: Mapping[str, RasterMetadata | None] | None,
) -> RasterMetadata | None:
    if metadata_by_path is not None:
        for key in (layer.path, str(Path(layer.path))):
            if key in metadata_by_path:
                return metadata_by_path[key]
    try:
        return read_raster_metadata(layer.path)
    except ValueError:
        return None


class NdviWizard(QDialog):
    """两个单波段文件或一个多波段文件的 NDVI 桌面流程。"""

    runCompleted = Signal(object)

    def __init__(
        self,
        task: Task,
        layers: Sequence[Layer],
        *,
        metadata_by_path: Mapping[str, RasterMetadata | None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._task = task
        self._layers = list(layers)
        self._metadata_by_path = metadata_by_path
        self._metadata = {
            layer.layer_id: _metadata_for(layer, metadata_by_path)
            for layer in self._layers
        }
        self._layers_by_path = {layer.path: layer for layer in self._layers}
        self._inspection: NdviInputInspection | None = None
        self._worker: NdviComputeWorker | None = None
        self._last_result: NdviRunResult | None = None
        self._run_succeeded = False
        self._building = True

        self.setWindowTitle("计算 NDVI · 红光与近红外")
        self.setMinimumWidth(620)
        self.resize(680, 720)
        self.setModal(True)
        self._build_ui()
        self._apply_inference()
        self._building = False
        self._on_sources_changed()

    # ------------------------------------------------------------------
    # 界面
    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(10)

        heading = QLabel("计算 NDVI", self)
        heading.setObjectName("SectionTitle")
        layout.addWidget(heading)
        explanation = QLabel(
            "NDVI = (近红外 − 红光) / (近红外 + 红光)。先指定两个角色，再检查网格和定标。",
            self,
        )
        explanation.setObjectName("PlaceholderNote")
        explanation.setWordWrap(True)
        layout.addWidget(explanation)

        self.mode_combo = QComboBox(self)
        self.mode_combo.addItem("两个单波段文件（或分别选择文件）", MODE_TWO_FILES)
        self.mode_combo.addItem("一个多波段文件（同一文件内选波段）", MODE_MULTIBAND)
        self.mode_combo.currentIndexChanged.connect(self._on_mode_changed)
        layout.addWidget(self.mode_combo)

        self.mode_stack = QStackedWidget(self)
        self.mode_stack.addWidget(self._build_two_file_page())
        self.mode_stack.addWidget(self._build_multiband_page())
        layout.addWidget(self.mode_stack)

        self.assumption_label = QLabel(self)
        self.assumption_label.setObjectName("PlaceholderNote")
        self.assumption_label.setWordWrap(True)
        layout.addWidget(self.assumption_label)

        self.grid_frame = QFrame(self)
        grid_layout = QVBoxLayout(self.grid_frame)
        grid_layout.setContentsMargins(0, 0, 0, 0)
        grid_layout.setSpacing(5)
        grid_title = QLabel("网格预检", self.grid_frame)
        grid_title.setObjectName("MetadataTitle")
        grid_layout.addWidget(grid_title)
        self.grid_label = QLabel(self.grid_frame)
        self.grid_label.setObjectName("PlaceholderNote")
        self.grid_label.setWordWrap(True)
        self.grid_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        grid_layout.addWidget(self.grid_label)

        self.alignment_group = QGroupBox("网格不一致：请选择对齐方式", self.grid_frame)
        align_form = QFormLayout(self.alignment_group)
        self.alignment_combo = QComboBox(self.alignment_group)
        self.alignment_combo.addItem("先检查文件（中止计算）", ALIGN_INSPECT_ONLY)
        self.alignment_combo.addItem("把红光重采样到近红外网格", ALIGN_RED_TO_NIR)
        self.alignment_combo.addItem("把近红外重采样到红光网格", ALIGN_NIR_TO_RED)
        self.alignment_combo.currentIndexChanged.connect(self._on_sources_changed)
        align_form.addRow("对齐方向", self.alignment_combo)
        self.resampling_combo = QComboBox(self.alignment_group)
        self.resampling_combo.addItem("双线性（连续反射率常用）", "bilinear")
        self.resampling_combo.addItem("最近邻（保留原始 DN）", "nearest")
        self.resampling_combo.addItem("三次卷积（更平滑）", "cubic")
        self.resampling_combo.currentIndexChanged.connect(self._on_sources_changed)
        align_form.addRow("重采样方法", self.resampling_combo)
        align_note = QLabel(
            "确认后会先写出对齐后的新文件到任务 results/，源文件不会被覆盖。",
            self.alignment_group,
        )
        align_note.setObjectName("PlaceholderNote")
        align_note.setWordWrap(True)
        align_form.addRow(align_note)
        grid_layout.addWidget(self.alignment_group)
        layout.addWidget(self.grid_frame)

        self.calibration_group = QGroupBox("定标", self)
        calibration_layout = QVBoxLayout(self.calibration_group)
        self.integer_warning = QLabel(self.calibration_group)
        self.integer_warning.setObjectName("PlaceholderNote")
        self.integer_warning.setWordWrap(True)
        calibration_layout.addWidget(self.integer_warning)
        self.calibrate_radio = QRadioButton(
            "先辐射定标（推荐）：先写出 float32 反射率，再计算 NDVI",
            self.calibration_group,
        )
        self.confirmed_radio = QRadioButton(
            "高级：直接计算，我确认已考虑定标（把下方数值作为 scale / offset）",
            self.calibration_group,
        )
        self.pause_radio = QRadioButton("暂不计算：先检查文件或更换输入", self.calibration_group)
        calibration_layout.addWidget(self.calibrate_radio)
        calibration_layout.addWidget(self.confirmed_radio)
        calibration_layout.addWidget(self.pause_radio)

        coeff_row = QFormLayout()
        self.gain_spin = QDoubleSpinBox(self.calibration_group)
        self.gain_spin.setDecimals(8)
        self.gain_spin.setRange(-1e9, 1e9)
        self.gain_spin.setValue(0.0001)
        self.gain_spin.setSingleStep(0.0001)
        self.offset_spin = QDoubleSpinBox(self.calibration_group)
        self.offset_spin.setDecimals(8)
        self.offset_spin.setRange(-1e9, 1e9)
        self.offset_spin.setValue(0.0)
        coeff_row.addRow("增益 / scale", self.gain_spin)
        coeff_row.addRow("偏移 / offset", self.offset_spin)
        calibration_layout.addLayout(coeff_row)
        self.calibration_hint = QLabel(
            "预填常见哨兵 2 号 L2A 的增益 0.0001、偏移 0；请按实际数据核对后确认。"
            "Landsat Collection 2 常用 0.0000275 / -0.2。",
            self.calibration_group,
        )
        self.calibration_hint.setObjectName("PlaceholderNote")
        self.calibration_hint.setWordWrap(True)
        calibration_layout.addWidget(self.calibration_hint)
        self.calibrate_radio.toggled.connect(self._on_calibration_changed)
        self.confirmed_radio.toggled.connect(self._on_calibration_changed)
        self.pause_radio.toggled.connect(self._on_calibration_changed)
        layout.addWidget(self.calibration_group)

        self.float_label = QLabel(self)
        self.float_label.setObjectName("PlaceholderNote")
        self.float_label.setWordWrap(True)
        layout.addWidget(self.float_label)

        self.result_label = QLabel(self)
        self.result_label.setObjectName("PlaceholderNote")
        self.result_label.setWordWrap(True)
        layout.addWidget(self.result_label)
        layout.addStretch(1)

        footer = QHBoxLayout()
        self.status_label = QLabel("", self)
        self.status_label.setObjectName("PlaceholderNote")
        self.status_label.setWordWrap(True)
        footer.addWidget(self.status_label, 1)
        self.close_button = QPushButton("关闭", self)
        self.close_button.setObjectName("OutlineButton")
        self.close_button.clicked.connect(self.reject)
        footer.addWidget(self.close_button)
        self.run_button = QPushButton("开始计算 NDVI", self)
        self.run_button.setObjectName("PrimaryButton")
        self.run_button.setMinimumWidth(128)
        self.run_button.clicked.connect(self._start_run)
        footer.addWidget(self.run_button)
        layout.addLayout(footer)
        self.calibrate_radio.setChecked(True)

    def _build_two_file_page(self) -> QWidget:
        page = QWidget(self)
        layout = QFormLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(7)

        self.red_file_combo = QComboBox(page)
        self.red_band_spin = QSpinBox(page)
        self.red_band_spin.setRange(1, 1)
        self.red_band_spin.setPrefix("B")
        self.red_file_combo.currentIndexChanged.connect(self._on_two_file_changed)
        self.red_band_spin.valueChanged.connect(self._on_sources_changed)
        red_row = QHBoxLayout()
        red_row.addWidget(self.red_file_combo, 1)
        red_row.addWidget(self.red_band_spin)
        layout.addRow("红光", self._row_widget(red_row, page))

        self.nir_file_combo = QComboBox(page)
        self.nir_band_spin = QSpinBox(page)
        self.nir_band_spin.setRange(1, 1)
        self.nir_band_spin.setPrefix("B")
        self.nir_file_combo.currentIndexChanged.connect(self._on_two_file_changed)
        self.nir_band_spin.valueChanged.connect(self._on_sources_changed)
        nir_row = QHBoxLayout()
        nir_row.addWidget(self.nir_file_combo, 1)
        nir_row.addWidget(self.nir_band_spin)
        layout.addRow("近红外", self._row_widget(nir_row, page))

        hint = QLabel(
            "红光：叶绿素吸收最强的可见光波段；近红外：叶片结构反射最强的波段。"
            "文件名或波段描述里的 red / nir 只用于预填，角色以你的选择为准。",
            page,
        )
        hint.setObjectName("PlaceholderNote")
        hint.setWordWrap(True)
        layout.addRow(hint)
        return page

    def _build_multiband_page(self) -> QWidget:
        page = QWidget(self)
        layout = QFormLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(7)
        self.multi_file_combo = QComboBox(page)
        self.multi_file_combo.currentIndexChanged.connect(self._on_multi_file_changed)
        layout.addRow("多波段文件", self.multi_file_combo)

        self.multi_red_spin = QSpinBox(page)
        self.multi_red_spin.setRange(1, 1)
        self.multi_red_spin.setPrefix("B")
        self.multi_red_spin.valueChanged.connect(self._on_sources_changed)
        layout.addRow("红光波段", self.multi_red_spin)

        self.multi_nir_spin = QSpinBox(page)
        self.multi_nir_spin.setRange(1, 1)
        self.multi_nir_spin.setPrefix("B")
        self.multi_nir_spin.valueChanged.connect(self._on_sources_changed)
        layout.addRow("近红外波段", self.multi_nir_spin)

        hint = QLabel(
            "同一文件的不同波段天然共用网格。若文件有 8 个以上波段且没有波段描述，"
            "系统会先按哨兵 2 号 B4/B8 预填，请核对。",
            page,
        )
        hint.setObjectName("PlaceholderNote")
        hint.setWordWrap(True)
        layout.addRow(hint)
        return page

    @staticmethod
    def _row_widget(layout: QHBoxLayout, parent: QWidget) -> QWidget:
        widget = QWidget(parent)
        widget.setLayout(layout)
        layout.setContentsMargins(0, 0, 0, 0)
        return widget

    # ------------------------------------------------------------------
    # 预填与联动
    # ------------------------------------------------------------------
    def _populate_file_combo(self, combo: QComboBox) -> None:
        combo.blockSignals(True)
        combo.clear()
        for layer in self._layers:
            metadata = self._metadata.get(layer.layer_id)
            if metadata is None:
                continue
            combo.addItem(
                f"{layer.display_name} · {metadata.band_count} 波段",
                layer.layer_id,
            )
        combo.blockSignals(False)

    def _apply_inference(self) -> None:
        for combo in (
            self.red_file_combo,
            self.nir_file_combo,
            self.multi_file_combo,
        ):
            self._populate_file_combo(combo)

        suggestion = infer_ndvi_selection(
            self._layers, metadata_by_path=self._metadata
        )
        notes = list(suggestion.notes)
        if suggestion.red is not None and suggestion.nir is not None:
            same_file = suggestion.red.path == suggestion.nir.path
            self.mode_combo.blockSignals(True)
            self.mode_combo.setCurrentIndex(1 if same_file else 0)
            self.mode_combo.blockSignals(False)
            self.mode_stack.setCurrentIndex(1 if same_file else 0)
            if same_file:
                self._select_path(self.multi_file_combo, suggestion.red.path)
                self._set_band(self.multi_red_spin, suggestion.red.band)
                self._set_band(self.multi_nir_spin, suggestion.nir.band)
            else:
                self._select_path(self.red_file_combo, suggestion.red.path)
                self._set_band(self.red_band_spin, suggestion.red.band)
                self._select_path(self.nir_file_combo, suggestion.nir.path)
                self._set_band(self.nir_band_spin, suggestion.nir.band)
        else:
            # 至少为两个下拉框挑一个可用文件，避免界面空白。
            if suggestion.red is not None:
                self._select_path(self.red_file_combo, suggestion.red.path)
            if suggestion.nir is not None:
                self._select_path(self.nir_file_combo, suggestion.nir.path)
            if suggestion.red is not None:
                self._select_path(self.multi_file_combo, suggestion.red.path)
        self.assumption_label.setText(
            "系统假设：" + ("；".join(notes) if notes else "按文件名、图层角色与波段描述预填，请确认后计算。")
        )

    def _select_path(self, combo: QComboBox, path: str) -> None:
        for index in range(combo.count()):
            layer_id = combo.itemData(index)
            layer = next(
                (item for item in self._layers if item.layer_id == layer_id), None
            )
            if layer is not None and layer.path == path:
                combo.setCurrentIndex(index)
                return

    @staticmethod
    def _set_band(spin: QSpinBox, band: int) -> None:
        spin.blockSignals(True)
        spin.setValue(max(1, min(spin.maximum(), int(band))))
        spin.blockSignals(False)

    def _selected_layer(self, combo: QComboBox) -> Layer | None:
        layer_id = combo.currentData()
        return next((item for item in self._layers if item.layer_id == layer_id), None)

    def _sync_band_range(self, combo: QComboBox, spin: QSpinBox) -> None:
        layer = self._selected_layer(combo)
        metadata = self._metadata.get(layer.layer_id) if layer is not None else None
        count = max(1, metadata.band_count if metadata is not None else 1)
        spin.blockSignals(True)
        spin.setRange(1, count)
        if spin.value() > count:
            spin.setValue(count)
        spin.blockSignals(False)

    def _on_mode_changed(self, index: int) -> None:
        self.mode_stack.setCurrentIndex(index)
        self._on_sources_changed()

    def _on_two_file_changed(self, index: int) -> None:
        self._sync_band_range(self.red_file_combo, self.red_band_spin)
        self._sync_band_range(self.nir_file_combo, self.nir_band_spin)
        self._on_sources_changed()

    def _on_multi_file_changed(self, index: int) -> None:
        self._sync_band_range(self.multi_file_combo, self.multi_red_spin)
        self._sync_band_range(self.multi_file_combo, self.multi_nir_spin)
        self._on_sources_changed()

    def current_selection(self) -> tuple[BandSelection, BandSelection]:
        """返回界面当前选择的红光与近红外。"""
        mode = self.mode_combo.currentData()
        if mode == MODE_MULTIBAND:
            layer = self._selected_layer(self.multi_file_combo)
            if layer is None:
                raise ValueError("请先选择多波段文件")
            return (
                BandSelection(layer.path, self.multi_red_spin.value(), layer.display_name),
                BandSelection(layer.path, self.multi_nir_spin.value(), layer.display_name),
            )
        red_layer = self._selected_layer(self.red_file_combo)
        nir_layer = self._selected_layer(self.nir_file_combo)
        if red_layer is None or nir_layer is None:
            raise ValueError("请先选择红光和近红外文件")
        return (
            BandSelection(red_layer.path, self.red_band_spin.value(), red_layer.display_name),
            BandSelection(nir_layer.path, self.nir_band_spin.value(), nir_layer.display_name),
        )

    @property
    def inspection(self) -> NdviInputInspection | None:
        """最近一次只读预检结果。"""
        return self._inspection

    @property
    def last_result(self) -> NdviRunResult | None:
        """最近一次成功运行的结果。"""
        return self._last_result

    def _on_sources_changed(self, *args: object) -> None:
        if self._building:
            return
        try:
            red, nir = self.current_selection()
            inspection = inspect_ndvi_inputs(red, nir)
        except (OSError, ValueError) as exc:
            self._inspection = None
            self.grid_label.setText(f"无法预检：{exc}")
            self.run_button.setEnabled(False)
            return
        self._inspection = inspection
        self.grid_label.setText(inspection.grid.describe())
        inconsistent = not inspection.grid.consistent
        self.alignment_group.setVisible(inconsistent)
        if inconsistent:
            self.grid_label.setText(
                inspection.grid.describe()
                + "\n\n请选择方向：把谁重采样到谁的网格，或先检查文件并中止计算。"
            )
        self._apply_calibration_ui(inspection)
        self._update_run_enabled()

    def _apply_calibration_ui(self, inspection: NdviInputInspection) -> None:
        self.calibration_group.setVisible(inspection.integer)
        self.float_label.setVisible(not inspection.integer)
        if inspection.integer:
            self.float_label.setText("")
            self.integer_warning.setText(
                "整数 DN 不能直接当反射率计算 NDVI。"
                "推荐先定标为 float32；高级选项会直接把下方数值作为 scale/offset。"
            )
        else:
            self.float_label.setText(
                f"数据类型：{inspection.dtype_text}。浮点输入按 scale=1、offset=0 计算。"
            )
        self._on_calibration_changed()

    def _on_calibration_changed(self, *args: object) -> None:
        if not hasattr(self, "gain_spin"):
            return
        confirmed = self.confirmed_radio.isChecked()
        enabled = self.calibrate_radio.isChecked() or confirmed
        self.gain_spin.setEnabled(enabled)
        self.offset_spin.setEnabled(enabled)
        if confirmed:
            self.calibration_hint.setText(
                "高级选项：直接把 DN 按 value × scale + offset 处理。"
                "请确认这些参数与数据来源一致；本次参数会写入「这次用了什么」。"
            )
        elif self.calibrate_radio.isChecked():
            self.calibration_hint.setText(
                "先写出 float32 反射率，再计算 NDVI。"
                "预填常见哨兵 2 号 L2A 的 0.0001 / 0；Landsat C2 常用 0.0000275 / -0.2。"
            )
        self._update_run_enabled()

    def _update_run_enabled(self) -> None:
        running = self._worker is not None and self._worker.isRunning()
        if self._inspection is None or running:
            self.run_button.setEnabled(False)
            return
        inconsistent = not self._inspection.grid.consistent
        inspect_only = (
            inconsistent
            and self.alignment_combo.currentData() == ALIGN_INSPECT_ONLY
        )
        calibration_paused = (
            self._inspection.integer and self.pause_radio.isChecked()
        )
        self.run_button.setEnabled(not inspect_only and not calibration_paused)

    # ------------------------------------------------------------------
    # 计算
    # ------------------------------------------------------------------
    def build_job(self) -> NdviJob:
        """根据界面选择生成 worker 请求。"""
        red, nir = self.current_selection()
        inspection = self._inspection
        if inspection is None:
            raise ValueError("尚未完成输入预检")
        if inspection.integer:
            if self.pause_radio.isChecked():
                raise ValueError("当前选择为暂不计算")
            mode = (
                CALIBRATION_CONFIRMED
                if self.confirmed_radio.isChecked()
                else CALIBRATION_CALIBRATE
            )
        else:
            mode = CALIBRATION_AUTO
        direction: str | None = None
        if not inspection.grid.consistent:
            chosen = self.alignment_combo.currentData()
            if chosen == ALIGN_INSPECT_ONLY:
                raise ValueError("当前选择为先检查文件并中止计算")
            direction = str(chosen)
        return NdviJob(
            results_dir=self._task.results_dir,
            reports_dir=self._task.reports_dir,
            red=red,
            nir=nir,
            calibration_mode=mode,
            gain=float(self.gain_spin.value()),
            offset=float(self.offset_spin.value()),
            alignment_direction=direction,
            resampling=str(self.resampling_combo.currentData()),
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
        self.status_label.setText("进行中：正在检查文件、定标并对齐网格…")
        self.run_button.setEnabled(False)
        self._run_succeeded = False
        worker = NdviComputeWorker(job, self)
        worker.progress.connect(self._on_progress)
        worker.completed.connect(self._on_completed)
        worker.failed.connect(self._on_failed)
        worker.finished.connect(self._on_finished)
        self._worker = worker
        worker.start()

    def _on_progress(self, message: str) -> None:
        self.status_label.setText(message)

    def _on_completed(self, result: object) -> None:
        if not isinstance(result, NdviRunResult):
            self.status_label.setText("计算结束，但返回结果无法识别。")
            self.run_button.setEnabled(True)
            return
        self._last_result = result
        self._run_succeeded = True
        self.status_label.setText(f"完成：{result.output_path}")
        self.result_label.setText("结果已写入 " + result.output_path)
        self.runCompleted.emit(result)

    def _on_failed(self, message: str) -> None:
        self.status_label.setText(f"计算失败：{message}")
        self.run_button.setEnabled(True)

    def _on_finished(self) -> None:
        worker = self.sender()
        if isinstance(worker, NdviComputeWorker):
            if worker is self._worker:
                self._worker = None
            worker.deleteLater()
        self._update_run_enabled()
        if self._run_succeeded:
            self.accept()

    def closeEvent(self, event: object) -> None:  # noqa: N802 - Qt 命名
        """计算进行中不销毁线程，提示用户等待。"""
        if self._worker is not None and self._worker.isRunning():
            QMessageBox.information(
                self,
                "计算进行中",
                "定标、对齐或写结果仍在后台进行，请等待完成后再关闭。",
            )
            event.ignore()  # type: ignore[attr-defined]
            return
        super().closeEvent(event)  # type: ignore[arg-type]
