"""无显示器下的主窗口、任务登记与对话占位测试。"""

from __future__ import annotations

import inspect
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("PySide6")

from rs_agent.desktop import create_task, list_layers, open_task  # noqa: E402
from rs_agent.desktop import main_window as main_window_module  # noqa: E402
from rs_agent.desktop.app import main as desktop_main  # noqa: E402
from rs_agent.desktop.main_window import MainWindow  # noqa: E402
from tests.raster_factory import write_tif  # noqa: E402


def _write_sample(path: Path, rows: int = 120, columns: int = 160) -> np.ndarray:
    data = np.arange(3 * rows * columns, dtype=np.uint16).reshape(3, rows, columns)
    write_tif(path, data)
    return data


def test_create_and_open_task_has_expected_directories(tmp_path: Path) -> None:
    """新建后能重新打开，磁盘上固定存在 input/results/reports。"""
    task = create_task(tmp_path, "窗口任务", task_id="window-task")
    reloaded = open_task(task.root)

    assert reloaded == task
    assert task.input_dir.is_dir()
    assert task.results_dir.is_dir()
    assert task.reports_dir.is_dir()


def test_window_opens_raster_registers_layer_and_keeps_source(
    tmp_path: Path, qapp: object
) -> None:
    """打开 GeoTIFF 后登记到当前任务，显示真实元数据且不修改源文件。"""
    source = tmp_path / "scene.tif"
    _write_sample(source)
    before = source.read_bytes()

    window = MainWindow(workspace_root=tmp_path / "workspace")
    try:
        window.show()
        layer = window.open_raster(source)
        qapp.processEvents()  # type: ignore[attr-defined]

        assert window.current_task is not None
        task = window.current_task
        assert task.input_dir.is_dir()
        assert task.results_dir.is_dir()
        assert task.reports_dir.is_dir()
        registered = list_layers(task)
        assert [item.layer_id for item in registered] == [layer.layer_id]
        assert registered[0].path == str(source.resolve())
        assert source.read_bytes() == before

        assert window.current_preview is not None
        assert window.current_preview.array.shape[2] == 3
        assert window.metadata_panel.name_label.text() == "scene.tif"
        assert window.metadata_panel._values["size"].text() == "160 × 120 像元"
        assert window.metadata_panel._values["projection"].text() == "EPSG:32650"
        assert window.windowTitle() == "rs-agent — scene.tif"
        assert window.layer_count.text() == "1"
        assert window.status_label.text().startswith("预览 ")
        assert window.menu_bar.actions()[0].text() == "文件"
        assert [action.text() for action in window.menu_bar.actions()] == [
            "文件",
            "编辑",
            "视图",
            "处理",
            "窗口",
            "帮助",
        ]
    finally:
        window.close()


def test_window_auto_creates_task_before_registering(tmp_path: Path, qapp: object) -> None:
    """没有当前任务时打开影像会先在本地工作区创建任务。"""
    source = tmp_path / "auto.tif"
    _write_sample(source, rows=40, columns=50)

    window = MainWindow(workspace_root=tmp_path / "workspace")
    try:
        window.open_raster(source)
        task = window.current_task
        assert task is not None
        assert task.root.parent == (tmp_path / "workspace").resolve()
        assert [layer.path for layer in list_layers(task)] == [str(source.resolve())]
    finally:
        window.close()


def test_window_reopens_task_and_restores_layers(tmp_path: Path, qapp: object) -> None:
    """重新打开任务后，已登记图层仍可选中并生成快视图。"""
    source = tmp_path / "restore.tif"
    _write_sample(source, rows=60, columns=80)
    first = MainWindow(workspace_root=tmp_path / "workspace")
    try:
        first.open_raster(source)
        task = first.current_task
    finally:
        first.close()
    assert task is not None

    second = MainWindow(workspace_root=tmp_path / "workspace")
    try:
        second.open_task_from(task.root)
        assert second.current_layer is not None
        assert second.current_layer.path == str(source.resolve())
        assert second.current_preview is not None
        assert second.layer_count.text() == "1"
    finally:
        second.close()


def test_export_creates_new_result_layer_without_overwriting(
    tmp_path: Path, qapp: object
) -> None:
    """导出快视图会另存并登记为结果图层，输入影像字节保持不变。"""
    source = tmp_path / "input.tif"
    _write_sample(source, rows=80, columns=100)
    before = source.read_bytes()

    window = MainWindow(workspace_root=tmp_path / "workspace")
    try:
        window.open_raster(source)
        task = window.current_task
        assert task is not None
        written = window.export_preview()
        layers = list_layers(task)

        assert Path(written).is_file()
        assert Path(written).parent == task.results_dir
        assert source.read_bytes() == before
        assert len(layers) == 2
        assert [layer.role for layer in layers] == ["input", "result"]
        assert layers[1].path == str(Path(written).resolve())
        assert window.current_layer is not None
        assert window.current_layer.role == "result"
    finally:
        window.close()


def test_band_composition_controls_use_real_bands(tmp_path: Path, qapp: object) -> None:
    """波段下拉框只提供文件真实存在的波段，并能切换假彩色。"""
    source = tmp_path / "four.tif"
    data = np.arange(4 * 60 * 80, dtype=np.uint16).reshape(4, 60, 80)
    write_tif(source, data)

    window = MainWindow(workspace_root=tmp_path / "workspace")
    try:
        window.open_raster(source)
        texts = [window.bands_combo.itemText(index) for index in range(window.bands_combo.count())]
        assert "真彩色 · B1-B2-B3" in texts
        assert "假彩色 · B4-B3-B2" in texts
        assert "B5" not in " ".join(texts)
        index = window._find_bands_index((4, 3, 2))
        assert index >= 0
        window.bands_combo.setCurrentIndex(index)
        qapp.processEvents()  # type: ignore[attr-defined]

        assert window.current_preview is not None
        assert window.current_preview.bands == (4, 3, 2)
        assert "假彩色 · B4-B3-B2" in window.metadata_panel._values["composition"].text()
        assert all(not spin.isVisible() for spin in window.band_spins)
    finally:
        window.close()


def test_conversation_panel_is_disabled_placeholder(qapp: object) -> None:
    """第一阶段对话区禁用，且桌面模块不包含模型调用或对话线程。"""
    window = MainWindow()
    try:
        panel = window.conversation_panel
        assert panel.count() == 2
        assert [panel.tabText(index) for index in range(panel.count())] == [
            "对话",
            "履历",
        ]
        assert panel.conversation_input.isEnabled() is False
        assert panel.send_button.isEnabled() is False
        assert window.export_button.isEnabled() is False

        source = inspect.getsource(main_window_module)
        assert "pydantic_ai" not in source
        assert "create_agent" not in source
        assert "QThread" not in source
        assert not hasattr(window, "message_history")
    finally:
        window.close()


def test_desktop_entrypoint_smoke_returns_zero(qapp: object) -> None:
    """启动入口在 offscreen 下创建窗口并正常返回。"""
    assert desktop_main(["--smoke-test"]) == 0
    assert desktop_main(["--help"]) == 0
