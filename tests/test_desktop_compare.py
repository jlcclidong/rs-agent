"""Phase 4 分屏与滑动对比、以及重活留在 worker 的静态检查。"""

from __future__ import annotations

import inspect
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import QPoint, QRect, Qt, QThread  # noqa: E402
from PySide6.QtGui import QImage  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

from rs_agent.desktop import main_window as main_window_module  # noqa: E402
from rs_agent.desktop.algorithm_worker import AlgorithmWorker  # noqa: E402
from rs_agent.desktop.canvas import (  # noqa: E402
    ComparisonView,
    PreviewCanvas,
    SwipeComparisonView,
)
from rs_agent.desktop.main_window import MainWindow  # noqa: E402
from rs_agent.desktop.preview import build_preview  # noqa: E402
from tests.raster_factory import write_tif  # noqa: E402


def _mean_brightness(image: QImage, rect: QRect) -> float:
    """取影像中央一小块的平均亮度，避开标题条、比例尺和手柄。"""
    region = image.copy(rect).convertToFormat(QImage.Format_RGB32)
    total = 0
    count = 0
    for y in range(0, region.height(), 4):
        for x in range(0, region.width(), 4):
            color = region.pixelColor(x, y)
            total += color.red() + color.green() + color.blue()
            count += 3
    assert count
    return total / count


def _sample_rect(rect: object) -> QRect:
    """在影像矩形中部选一块不受叠加元素影响的区域。"""
    x = rect.x() + rect.width() * 0.55  # type: ignore[attr-defined]
    y = rect.y() + rect.height() * 0.35  # type: ignore[attr-defined]
    width = rect.width() * 0.30  # type: ignore[attr-defined]
    height = rect.height() * 0.30  # type: ignore[attr-defined]
    return QRect(int(x), int(y), int(width), int(height))


def test_swipe_brightness_matches_single_preview(tmp_path: Path, qapp: object) -> None:
    """滑动对比的影像亮度应与单幅预览相当，不因深色画布合成而整幅偏暗。"""
    source = tmp_path / "bright.tif"
    write_tif(source, np.full((3, 60, 80), 128, dtype=np.uint8))
    preview = build_preview(source, bands=(1, 2, 3))

    canvas = PreviewCanvas()
    swipe = SwipeComparisonView()
    try:
        canvas.resize(720, 480)
        canvas.set_preview(preview, projected=False)
        canvas.show()

        swipe.resize(720, 480)
        swipe.set_pair(preview, preview, left_caption="结果", right_caption="来源")
        swipe.set_split_fraction(0.35)
        swipe.show()
        qapp.processEvents()  # type: ignore[attr-defined]
        qapp.processEvents()  # type: ignore[attr-defined]

        _, _, canvas_rect = canvas._draw_geometry()
        canvas_image = canvas.grab().toImage()
        swipe_image = swipe.grab().toImage()

        canvas_mean = _mean_brightness(canvas_image, _sample_rect(canvas_rect))
        swipe_mean = _mean_brightness(swipe_image, _sample_rect(swipe._image_rect()))
        assert canvas_mean > 100
        assert swipe_mean >= canvas_mean - 6
        assert abs(canvas_mean - swipe_mean) <= 6
    finally:
        canvas.close()
        swipe.close()


def test_comparison_view_keeps_split_and_adds_swipe(tmp_path: Path, qapp: object) -> None:
    """默认分屏仍可用，并可切到共享快视图的滑动对比。"""
    first = tmp_path / "result.tif"
    second = tmp_path / "source.tif"
    write_tif(first, np.full((1, 30, 40), 0.5, dtype=np.float32))
    write_tif(second, np.full((1, 30, 40), 0.2, dtype=np.float32))
    left = build_preview(first, bands=(1,))
    right = build_preview(second, bands=(1,))

    view = ComparisonView()
    try:
        view.set_pair(
            left,
            right,
            left_caption="结果 · NDWI",
            right_caption="来源 · 绿光",
            left_projected=True,
            right_projected=True,
        )
        assert view.mode == ComparisonView.MODE_SPLIT
        assert view.stack.currentWidget() is view.split_page
        assert view.left_canvas.preview is left
        assert view.right_canvas.preview is right
        assert view.left_label.text() == "结果 · NDWI"
        assert view.splitter.handleWidth() >= 6
        assert view.splitter.objectName() == "CompareSplitter"

        view.resize(720, 480)
        view.show()
        qapp.processEvents()  # type: ignore[attr-defined]
        view.swipe_view.set_split_fraction(0.3)
        assert view.swipe_view.split_fraction == pytest.approx(0.3)
        view.set_mode(ComparisonView.MODE_SWIPE)
        qapp.processEvents()  # type: ignore[attr-defined]
        assert view.mode == ComparisonView.MODE_SWIPE
        assert view.stack.currentWidget() is view.swipe_view
        view.swipe_view.repaint()

        split_x, handle = view.swipe_view.split_geometry()
        assert handle.width() >= 20
        assert handle.height() >= 60
        assert handle.center().x() == pytest.approx(split_x, abs=1.0)

        center_y = int(handle.center().y())
        QTest.mousePress(
            view.swipe_view, Qt.LeftButton, pos=QPoint(int(split_x), center_y)
        )
        assert view.swipe_view.is_dragging is True
        QTest.mouseMove(view.swipe_view, QPoint(int(split_x + 90), center_y))
        assert view.swipe_view.split_fraction > 0.3
        QTest.mouseRelease(
            view.swipe_view, Qt.LeftButton, pos=QPoint(int(split_x + 90), center_y)
        )
        assert view.swipe_view.is_dragging is False

        QTest.mouseMove(
            view.swipe_view,
            QPoint(int(view.swipe_view.split_x()), center_y),
        )
        assert view.swipe_view.cursor().shape() == Qt.SizeHorCursor

        view.set_mode(ComparisonView.MODE_SPLIT)
        assert view.stack.currentWidget() is view.split_page
        assert view.left_canvas.preview is left
    finally:
        view.close()


def test_window_toolbar_switches_compare_mode(tmp_path: Path, qapp: object) -> None:
    """主窗口工具栏能在分屏与滑动之间切换，分屏仍保留。"""
    first = tmp_path / "a.tif"
    second = tmp_path / "b.tif"
    write_tif(first, np.full((1, 24, 30), 0.4, dtype=np.float32))
    write_tif(second, np.full((1, 24, 30), 0.2, dtype=np.float32))
    window = MainWindow(workspace_root=tmp_path / "workspace")
    try:
        window.open_raster(first)
        window.open_raster(second)
        window.compare_button.setChecked(True)
        qapp.processEvents()  # type: ignore[attr-defined]
        assert window.preview_stack.currentWidget() is window.compare_view
        assert window.compare_view.mode == ComparisonView.MODE_SPLIT
        assert window.compare_mode_combo.isEnabled()
        assert window.compare_button.parent() is window.compare_group
        assert window.compare_mode_combo.parent() is window.compare_group
        assert window.compare_group.objectName() == "ToolbarCompareGroup"

        window.compare_mode_combo.setCurrentIndex(
            window.compare_mode_combo.findData(ComparisonView.MODE_SWIPE)
        )
        qapp.processEvents()  # type: ignore[attr-defined]
        assert window.compare_view.mode == ComparisonView.MODE_SWIPE
        assert window.compare_view.stack.currentWidget() is window.compare_view.swipe_view
        assert "滑动" in window.status_label.text()

        window.compare_mode_combo.setCurrentIndex(
            window.compare_mode_combo.findData(ComparisonView.MODE_SPLIT)
        )
        qapp.processEvents()  # type: ignore[attr-defined]
        assert window.compare_view.stack.currentWidget() is window.compare_view.split_page
    finally:
        window.close()


def test_heavy_algorithms_are_executed_by_worker() -> None:
    """主窗口源码不在槽函数里同步调用计算；通用算法使用 QThread worker。"""
    assert issubclass(AlgorithmWorker, QThread)
    window_source = inspect.getsource(main_window_module)
    for forbidden in (
        "run_sync",
        "execute_algorithm_job",
        "execute_index_job",
        "execute_scene_job",
        "execute_ndvi_job",
        "compute_ndwi",
        "compute_evi",
        "compute_savi",
        "orthorectify(",
        "atmospheric_correction_",
    ):
        assert forbidden not in window_source

    worker_source = inspect.getsource(
        __import__("rs_agent.desktop.algorithm_worker", fromlist=["AlgorithmWorker"])
    )
    assert "execute_algorithm_job" in worker_source
    assert "QThread" in worker_source
