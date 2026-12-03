"""Phase 4 任务报告写入、内容与内嵌预览测试。"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("PySide6")

from rs_agent.desktop.main_window import MainWindow  # noqa: E402
from rs_agent.desktop.ndvi_workflow import (  # noqa: E402
    BandSelection,
    NdviJob,
    execute_ndvi_job,
)
from rs_agent.desktop.report_dialog import ReportViewerDialog  # noqa: E402
from rs_agent.desktop.reporting import generate_task_report  # noqa: E402
from rs_agent.desktop.tasks import create_task, list_layers, register_layer  # noqa: E402
from tests.raster_factory import write_tif  # noqa: E402


def test_report_without_recent_run_still_readable(tmp_path: Path) -> None:
    """没有最近运行记录时，报告仍写入 reports/ 并包含图层与元数据。"""
    task = create_task(tmp_path / "workspace", "无运行报告", task_id="report-basic")
    source = tmp_path / "scene.tif"
    write_tif(source, np.ones((3, 12, 16), dtype=np.float32))
    register_layer(task, source, display_name="场景影像.tif", role="red")

    report = generate_task_report(task, list_layers(task))
    path = Path(report.path)
    assert path.is_file()
    assert path.parent == task.reports_dir
    assert path.name.endswith(".md")
    text = path.read_text(encoding="utf-8")
    assert "# rs-agent 任务报告" in text
    assert "无运行报告" in text
    assert "场景影像.tif" in text
    assert "红光" in text
    assert "尚未记录最近一次处理运行" in text
    assert str(source.resolve()) in text

    second = generate_task_report(task, list_layers(task))
    assert second.path != report.path
    assert sorted(task.reports_dir.glob("*.md"))


def test_ndvi_run_details_are_written_to_report(tmp_path: Path, qapp: object) -> None:
    """报告记录最近一次 NDVI 的角色、网格、定标和输出路径，并可内嵌预览。"""
    red = tmp_path / "scene_red.tif"
    nir = tmp_path / "scene_nir.tif"
    write_tif(red, np.full((1, 20, 24), 1000, dtype=np.uint16))
    write_tif(nir, np.full((1, 20, 24), 3000, dtype=np.uint16))

    window = MainWindow(workspace_root=tmp_path / "workspace")
    try:
        window.open_raster(red)
        window.open_raster(nir)
        task = window.current_task
        assert task is not None
        result = execute_ndvi_job(
            NdviJob(
                results_dir=task.results_dir,
                reports_dir=task.reports_dir,
                red=BandSelection(str(red), 1, red.name),
                nir=BandSelection(str(nir), 1, nir.name),
                calibration_mode="calibrate",
                gain=0.0001,
                offset=0.0,
            )
        )
        window._on_ndvi_completed(result)
        qapp.processEvents()  # type: ignore[attr-defined]

        report = window.generate_report()
        assert report.path.startswith(str(task.reports_dir))
        text = Path(report.path).read_text(encoding="utf-8")
        assert "scene_red.tif" in text
        assert "scene_nir.tif" in text
        assert "红光" in text
        assert "近红外" in text
        assert "网格" in text
        assert "定标" in text
        assert result.output_path in text
        assert "gain=0.0001" in text
        assert window.last_report is not None
        assert window.last_report.path == report.path

        dialog = window._show_report(report.path, report.text)
        qapp.processEvents()  # type: ignore[attr-defined]
        assert "任务报告" in dialog.viewer.toPlainText()
        assert dialog.report_path == Path(report.path)
        dialog.close()
    finally:
        window.close()


def test_report_viewer_loads_text_without_external_application(tmp_path: Path) -> None:
    """offscreen 下内嵌预览能载入报告正文，不需要真的弹出外部 GUI。"""
    report = tmp_path / "报告.md"
    report.write_text("# 标题\n\n角色：红光\n", encoding="utf-8")
    dialog = ReportViewerDialog(report)
    try:
        assert "标题" in dialog.viewer.toPlainText()
        assert "角色：红光" in dialog.viewer.toPlainText()
        assert dialog.open_button.text() == "用默认应用打开"
    finally:
        dialog.close()
