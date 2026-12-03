"""Phase 3 NDVI 桌面主路径测试：角色、网格预检、定标、结果与 worker。"""

from __future__ import annotations

import hashlib
import inspect
import json
from pathlib import Path

import numpy as np
import pytest
import rasterio
from rasterio.crs import CRS
from rasterio.transform import Affine

pytest.importorskip("PySide6")

from PySide6.QtCore import QThread  # noqa: E402

from rs_agent.desktop import main_window as main_window_module  # noqa: E402
from rs_agent.desktop import compute_worker as compute_worker_module  # noqa: E402
from rs_agent.desktop.canvas import LayerCard  # noqa: E402
from rs_agent.desktop.compute_worker import NdviComputeWorker  # noqa: E402
from rs_agent.desktop.conversation_context import capability_text  # noqa: E402
from rs_agent.desktop.grid_preflight import compare_grids  # noqa: E402
from rs_agent.desktop.main_window import MainWindow  # noqa: E402
from rs_agent.desktop.ndvi_dialog import NdviWizard  # noqa: E402
from rs_agent.desktop.ndvi_workflow import (  # noqa: E402
    CALIBRATION_CALIBRATE,
    CALIBRATION_CONFIRMED,
    BandSelection,
    CalibrationRequiredError,
    NdviJob,
    execute_ndvi_job,
    infer_ndvi_selection,
)
from rs_agent.desktop.raster_metadata import read_raster_metadata  # noqa: E402
from rs_agent.desktop.tasks import (  # noqa: E402
    create_task,
    list_layers,
    register_layer,
)
from rs_agent.io.raster import assert_same_grid, read_band  # noqa: E402
from rs_agent.tools.indices import compute_ndvi  # noqa: E402
from rs_agent.tools.radiometry import radiometric_calibration  # noqa: E402
from tests.raster_factory import write_tif  # noqa: E402


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _float_pair(tmp_path: Path) -> tuple[Path, Path]:
    red = tmp_path / "scene_red.tif"
    nir = tmp_path / "scene_nir.tif"
    write_tif(red, np.full((1, 24, 30), 0.2, dtype=np.float32))
    write_tif(nir, np.full((1, 24, 30), 0.4, dtype=np.float32))
    return red, nir


def _write_multiband(path: Path, values: dict[int, float], band_count: int = 8) -> None:
    """写一个带真实波段数的多波段浮点文件。"""
    data = np.zeros((band_count, 16, 20), dtype=np.float32)
    for band, value in values.items():
        data[band - 1, :, :] = value
    write_tif(path, data)


def _task_with_layers(tmp_path: Path, red: Path, nir: Path):
    task = create_task(tmp_path / "workspace", "NDVI 测试", task_id="ndvi-test")
    red_layer = register_layer(task, red, display_name=red.name)
    nir_layer = register_layer(task, nir, display_name=nir.name)
    return task, red_layer, nir_layer


def test_role_inference_and_explicit_user_selection(tmp_path: Path) -> None:
    """文件名能推断红光/近红外，用户显式交换角色时结果按用户选择计算。"""
    red, nir = _float_pair(tmp_path)
    task, _red_layer, _nir_layer = _task_with_layers(tmp_path, red, nir)

    inferred = infer_ndvi_selection(list_layers(task))
    assert inferred.red is not None and inferred.nir is not None
    assert inferred.red.path == str(red.resolve())
    assert inferred.nir.path == str(nir.resolve())

    # 用户显式把两幅文件对调：红光来自原近红外文件，结果应为负数。
    swapped = execute_ndvi_job(
        NdviJob(
            results_dir=task.results_dir,
            reports_dir=task.reports_dir,
            red=BandSelection(str(nir), 1, nir.name),
            nir=BandSelection(str(red), 1, red.name),
        )
    )
    with rasterio.open(swapped.output_path) as dataset:
        values = dataset.read(1)
    assert np.nanmean(values) == pytest.approx(-1 / 3, abs=1e-5)
    assert red.read_bytes() and nir.read_bytes()

    # 正常角色得到正 NDVI，证明显式选择确实生效。
    normal = execute_ndvi_job(
        NdviJob(
            results_dir=task.results_dir,
            reports_dir=task.reports_dir,
            red=inferred.red,
            nir=inferred.nir,
        )
    )
    with rasterio.open(normal.output_path) as dataset:
        normal_values = dataset.read(1)
    assert np.nanmean(normal_values) == pytest.approx(1 / 3, abs=1e-5)
    assert normal.output_path != swapped.output_path


def test_multiband_inference_and_user_band_choice(tmp_path: Path) -> None:
    """多波段文件按哨兵 2 号提示预填 B4/B8，用户也可改用别的波段。"""
    path = tmp_path / "S2_tile.tif"
    _write_multiband(path, {1: 0.1, 2: 0.5, 4: 0.2, 8: 0.4})
    task = create_task(tmp_path / "workspace", "多波段", task_id="multi")
    layer = register_layer(task, path, display_name="S2_tile.tif")

    inferred = infer_ndvi_selection([layer])
    assert inferred.red is not None and inferred.nir is not None
    assert inferred.red.path == str(path.resolve())
    assert inferred.nir.path == str(path.resolve())
    assert (inferred.red.band, inferred.nir.band) == (4, 8)
    assert any("哨兵 2 号" in note for note in inferred.notes)

    inferred_result = execute_ndvi_job(
        NdviJob(
            results_dir=task.results_dir,
            reports_dir=task.reports_dir,
            red=inferred.red,
            nir=inferred.nir,
        )
    )
    with rasterio.open(inferred_result.output_path) as dataset:
        assert np.nanmean(dataset.read(1)) == pytest.approx(1 / 3, abs=1e-5)

    # 用户显式改选 B1/B2，结果应改变，而不是被推断值覆盖。
    explicit_result = execute_ndvi_job(
        NdviJob(
            results_dir=task.results_dir,
            reports_dir=task.reports_dir,
            red=BandSelection(str(path), 1, path.name),
            nir=BandSelection(str(path), 2, path.name),
        )
    )
    with rasterio.open(explicit_result.output_path) as dataset:
        assert np.nanmean(dataset.read(1)) == pytest.approx(2 / 3, abs=1e-5)
    assert explicit_result.output_path != inferred_result.output_path


def test_grid_preflight_detects_projection_resolution_and_size(tmp_path: Path) -> None:
    """预检只比较文件头，并能分别报告投影、分辨率/范围和行列数差异。"""
    same_red, same_nir = _float_pair(tmp_path)
    assert compare_grids(same_red, same_nir).consistent

    different = tmp_path / "different.tif"
    write_tif(
        different,
        np.full((1, 12, 15), 0.4, dtype=np.float32),
        transform=Affine(20.0, 0.0, 500000.0, 0.0, -20.0, 4000000.0),
        crs=CRS.from_epsg(4326),
    )
    preflight = compare_grids(same_red, different)
    assert not preflight.consistent
    assert preflight.difference.projection
    assert preflight.difference.resolution
    assert preflight.difference.transform
    assert preflight.difference.size
    assert "投影不同" in preflight.describe()
    assert "行列数不同" in preflight.describe()


def test_explicit_alignment_writes_new_file_and_sidecar(tmp_path: Path) -> None:
    """确认方向后写出新对齐文件，源文件不变，侧车记录来源与重采样参数。"""
    red, nir = _float_pair(tmp_path)
    target = tmp_path / "target.tif"
    write_tif(
        target,
        np.full((1, 12, 15), 0.4, dtype=np.float32),
        transform=Affine(20.0, 0.0, 500000.0, 0.0, -20.0, 4000000.0),
    )
    task, _red_layer, _nir_layer = _task_with_layers(tmp_path, red, target)
    red_before = _digest(red)
    target_before = _digest(target)

    result = execute_ndvi_job(
        NdviJob(
            results_dir=task.results_dir,
            reports_dir=task.reports_dir,
            red=BandSelection(str(red), 1, red.name),
            nir=BandSelection(str(target), 1, target.name),
            alignment_direction="red_to_nir",
            resampling="bilinear",
        )
    )

    assert result.alignment is not None
    aligned = Path(result.alignment.path)
    sidecar = Path(result.alignment.metadata_path)
    assert aligned.is_file()
    assert sidecar.is_file()
    assert aligned.parent == task.results_dir
    assert _digest(red) == red_before
    assert _digest(target) == target_before

    aligned_meta = read_raster_metadata(aligned)
    target_meta = read_raster_metadata(target)
    assert (aligned_meta.width, aligned_meta.height) == (
        target_meta.width,
        target_meta.height,
    )
    assert aligned_meta.transform == target_meta.transform
    assert aligned_meta.crs_epsg == target_meta.crs_epsg

    payload = json.loads(sidecar.read_text(encoding="utf-8"))
    assert payload["source_path"] == str(red.resolve())
    assert payload["reference_path"] == str(target.resolve())
    assert payload["direction"] == "red_to_nir"
    assert payload["method"] == "bilinear"
    assert payload["target_grid"]["width"] == target_meta.width
    assert "把红光重采样到近红外网格" in "\n".join(result.summary_lines)


def test_integer_input_requires_calibration_and_prefers_float_output(tmp_path: Path) -> None:
    """整数 DN 未定标不能直接算；优先路径先生成 float32 定标文件。"""
    red = tmp_path / "red_dn.tif"
    nir = tmp_path / "nir_dn.tif"
    write_tif(red, np.full((1, 20, 20), 1000, dtype=np.uint16))
    write_tif(nir, np.full((1, 20, 20), 3000, dtype=np.uint16))
    task, _red_layer, _nir_layer = _task_with_layers(tmp_path, red, nir)
    red_before = _digest(red)
    nir_before = _digest(nir)

    with pytest.raises(CalibrationRequiredError):
        execute_ndvi_job(
            NdviJob(
                results_dir=task.results_dir,
                reports_dir=task.reports_dir,
                red=BandSelection(str(red), 1, red.name),
                nir=BandSelection(str(nir), 1, nir.name),
                calibration_mode="auto",
            )
        )
    assert not list(task.results_dir.glob("*.tif")), "未定标时不应写出 NDVI"

    result = execute_ndvi_job(
        NdviJob(
            results_dir=task.results_dir,
            reports_dir=task.reports_dir,
            red=BandSelection(str(red), 1, red.name),
            nir=BandSelection(str(nir), 1, nir.name),
            calibration_mode=CALIBRATION_CALIBRATE,
            gain=0.0001,
            offset=0.0,
        )
    )
    assert len(result.calibrated) == 2
    for path in result.calibrated:
        assert read_raster_metadata(path).dtype == "float32"
    with rasterio.open(result.output_path) as dataset:
        values = dataset.read(1)
    assert np.nanmean(values) == pytest.approx(0.5, abs=1e-5)
    assert _digest(red) == red_before
    assert _digest(nir) == nir_before
    assert "radiometric_calibration" in "\n".join(result.summary_lines)


def test_advanced_confirmation_records_scale_and_offset(tmp_path: Path) -> None:
    """高级确认路径必须把 scale/offset 写进结果与报告。"""
    red = tmp_path / "red_dn.tif"
    nir = tmp_path / "nir_dn.tif"
    write_tif(red, np.full((1, 20, 20), 1000, dtype=np.uint16))
    write_tif(nir, np.full((1, 20, 20), 3000, dtype=np.uint16))
    task, _red_layer, _nir_layer = _task_with_layers(tmp_path, red, nir)

    result = execute_ndvi_job(
        NdviJob(
            results_dir=task.results_dir,
            reports_dir=task.reports_dir,
            red=BandSelection(str(red), 1, red.name),
            nir=BandSelection(str(nir), 1, nir.name),
            calibration_mode=CALIBRATION_CONFIRMED,
            gain=0.0001,
            offset=0.0,
        )
    )
    summary = "\n".join(result.summary_lines)
    assert "scale=0.0001" in summary
    assert "offset=0" in summary
    assert result.report_path is not None
    payload = json.loads(Path(result.report_path).read_text(encoding="utf-8"))
    assert payload["calibration"]["mode"] == CALIBRATION_CONFIRMED
    assert payload["calibration"]["gain"] == pytest.approx(0.0001)
    assert payload["calibration"]["offset"] == 0.0
    assert payload["calibration"]["input_integer"] is True
    assert payload["output_path"] == result.output_path


def test_results_are_unique_in_task_results_and_sources_untouched(tmp_path: Path) -> None:
    """重复运行会生成唯一文件名，结果只在 results/，源文件内容不变。"""
    red, nir = _float_pair(tmp_path)
    task, _red_layer, _nir_layer = _task_with_layers(tmp_path, red, nir)
    red_before = _digest(red)
    nir_before = _digest(nir)

    first = execute_ndvi_job(
        NdviJob(results_dir=task.results_dir, reports_dir=task.reports_dir, red=BandSelection(str(red), 1, red.name), nir=BandSelection(str(nir), 1, nir.name))
    )
    second = execute_ndvi_job(
        NdviJob(results_dir=task.results_dir, reports_dir=task.reports_dir, red=BandSelection(str(red), 1, red.name), nir=BandSelection(str(nir), 1, nir.name))
    )
    assert first.output_path != second.output_path
    for result in (first, second):
        output = Path(result.output_path)
        assert output.is_file()
        assert output.parent == task.results_dir
        assert output.resolve() not in {red.resolve(), nir.resolve()}
    assert _digest(red) == red_before
    assert _digest(nir) == nir_before


def test_ndvi_worker_runs_in_qthread_and_gui_does_not_compute(
    tmp_path: Path, qapp: object
) -> None:
    """worker 是 QThread；主窗口源码不直接调用指数、定标、重投影或 run_sync。"""
    assert issubclass(NdviComputeWorker, QThread)
    window_source = inspect.getsource(main_window_module)
    assert "run_sync" not in window_source
    assert "compute_ndvi" not in window_source
    assert "radiometric_calibration" not in window_source
    assert "reproject" not in window_source
    worker_source = inspect.getsource(compute_worker_module)
    assert "execute_ndvi_job" in worker_source

    red, nir = _float_pair(tmp_path)
    task, _red_layer, _nir_layer = _task_with_layers(tmp_path, red, nir)
    worker = NdviComputeWorker(
        NdviJob(
            results_dir=task.results_dir,
            reports_dir=task.reports_dir,
            red=BandSelection(str(red), 1, red.name),
            nir=BandSelection(str(nir), 1, nir.name),
        )
    )
    completed: list[object] = []
    failed: list[str] = []
    worker.completed.connect(completed.append)
    worker.failed.connect(failed.append)
    worker.start()
    assert worker.wait(15_000)
    qapp.processEvents()  # type: ignore[attr-defined]

    assert failed == []
    assert completed
    assert Path(completed[0].output_path).is_file()  # type: ignore[attr-defined]


def test_chip_role_selection_emits_red_and_nir(qapp: object) -> None:
    """左侧图层卡片的角色下拉可以分别选出红光与近红外。"""
    red_card = LayerCard("red", "红光.tif", "单波段", role="input")
    nir_card = LayerCard("nir", "近红外.tif", "单波段", role="input")
    changes: list[tuple[str, str]] = []
    red_card.roleChanged.connect(lambda layer_id, role: changes.append((layer_id, role)))
    nir_card.roleChanged.connect(lambda layer_id, role: changes.append((layer_id, role)))

    red_card.role_combo.setCurrentIndex(red_card.role_combo.findData("red"))
    nir_card.role_combo.setCurrentIndex(nir_card.role_combo.findData("nir"))

    assert ("red", "red") in changes
    assert ("nir", "nir") in changes
    assert red_card.role == "red"
    assert nir_card.role == "nir"
    red_card.close()
    nir_card.close()


def test_wizard_preflight_and_calibration_choices(tmp_path: Path, qapp: object) -> None:
    """向导预检区分一致/不一致网格，并把整数输入默认引导到定标路径。"""
    red, nir = _float_pair(tmp_path)
    task, _red_layer, _nir_layer = _task_with_layers(tmp_path, red, nir)
    wizard = NdviWizard(task, list_layers(task))
    try:
        assert wizard.inspection is not None
        assert "网格一致" in wizard.grid_label.text()
        assert wizard.run_button.isEnabled()
        job = wizard.build_job()
        assert job.alignment_direction is None
    finally:
        wizard.close()

    integer_red = tmp_path / "red_dn.tif"
    integer_nir = tmp_path / "nir_dn.tif"
    write_tif(integer_red, np.full((1, 20, 20), 1000, dtype=np.uint16))
    write_tif(integer_nir, np.full((1, 20, 20), 3000, dtype=np.uint16))
    integer_task, _layer, _layer2 = _task_with_layers(
        tmp_path / "second", integer_red, integer_nir
    )
    wizard = NdviWizard(integer_task, list_layers(integer_task))
    try:
        assert wizard.inspection is not None and wizard.inspection.integer
        assert not wizard.calibration_group.isHidden()
        assert wizard.build_job().calibration_mode == CALIBRATION_CALIBRATE
        wizard.confirmed_radio.setChecked(True)
        assert wizard.build_job().calibration_mode == CALIBRATION_CONFIRMED
    finally:
        wizard.close()

    target = tmp_path / "target.tif"
    write_tif(
        target,
        np.full((1, 12, 15), 0.4, dtype=np.float32),
        transform=Affine(20.0, 0.0, 500000.0, 0.0, -20.0, 4000000.0),
    )
    mismatch_task, _layer, _layer2 = _task_with_layers(
        tmp_path / "third", red, target
    )
    wizard = NdviWizard(mismatch_task, list_layers(mismatch_task))
    try:
        assert wizard.inspection is not None
        assert not wizard.inspection.grid.consistent
        assert not wizard.alignment_group.isHidden()
        wizard.alignment_combo.setCurrentIndex(
            wizard.alignment_combo.findData("inspect_only")
        )
        assert not wizard.run_button.isEnabled()
        wizard.alignment_combo.setCurrentIndex(
            wizard.alignment_combo.findData("red_to_nir")
        )
        assert wizard.run_button.isEnabled()
    finally:
        wizard.close()


def test_window_registers_ndvi_result_and_enables_comparison(
    tmp_path: Path, qapp: object
) -> None:
    """结果登记为新图层，源文件不变，并可用结果/来源分屏对比。"""
    red, nir = _float_pair(tmp_path)
    before = (_digest(red), _digest(nir))
    window = MainWindow(workspace_root=tmp_path / "workspace")
    try:
        window.create_task_in(tmp_path / "workspace", "窗口 NDVI", task_id="window-ndvi")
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
            )
        )
        window._on_ndvi_completed(result)
        qapp.processEvents()  # type: ignore[attr-defined]

        assert window.current_layer is not None
        assert window.current_layer.role == "result"
        assert Path(window.current_layer.path).parent == task.results_dir
        assert (_digest(red), _digest(nir)) == before
        panel = window.conversation_panel
        assert panel.run_summaries
        assert "输出" in panel.run_summaries[-1].body.toPlainText()
        assert not panel.composer.findChildren(type(panel.run_summaries[-1]))
        assert "完成一次 NDVI 后" not in panel.run_summaries[-1].body.toPlainText()
        assert window.compare_button.isEnabled()
        window.compare_button.setChecked(True)
        qapp.processEvents()  # type: ignore[attr-defined]
        assert window.preview_stack.currentWidget() is window.compare_view
        assert "对比" in window.status_label.text()
    finally:
        window.close()


def test_capability_text_describes_ndvi_in_chinese() -> None:
    """能力文案是专业中文说明，不只是英文工具名拼接。"""
    text = capability_text([], tool_names=("compute_ndvi",))
    for keyword in ("归一化植被指数", "红光", "近红外", "网格预检", "辐射定标"):
        assert keyword in text
    assert "compute_ndvi" in text
    assert len(text) > 60


def test_tool_signatures_and_assert_same_grid_remain_strict(tmp_path: Path) -> None:
    """Phase 3 不修改工具签名，网格不一致时 assert_same_grid 仍抛 ValueError。"""
    ndvi_params = inspect.signature(compute_ndvi).parameters
    assert list(ndvi_params) == [
        "red_path",
        "nir_path",
        "output_path",
        "scale",
        "offset",
        "calibration_confirmed",
        "red_band",
        "nir_band",
        "output_nodata",
    ]
    calibration_params = inspect.signature(radiometric_calibration).parameters
    assert list(calibration_params) == [
        "input_path",
        "output_path",
        "gain",
        "offset",
        "band",
        "input_nodata",
    ]

    first = tmp_path / "a.tif"
    second = tmp_path / "b.tif"
    write_tif(first, np.ones((1, 10, 10), dtype=np.float32))
    write_tif(second, np.ones((1, 10, 10), dtype=np.float32), crs=CRS.from_epsg(4326))
    with pytest.raises(ValueError, match="坐标系不一致"):
        assert_same_grid(read_band(str(first)), read_band(str(second)))


def test_window_chip_roles_persist_and_prefill_wizard(
    tmp_path: Path, qapp: object
) -> None:
    """左侧图层卡片能把红光/近红外角色写回任务，并用于下一次预填。"""
    first = tmp_path / "a.tif"
    second = tmp_path / "b.tif"
    write_tif(first, np.full((1, 16, 20), 0.2, dtype=np.float32))
    write_tif(second, np.full((1, 16, 20), 0.4, dtype=np.float32))

    window = MainWindow(workspace_root=tmp_path / "workspace")
    try:
        window.create_task_in(tmp_path / "workspace", "角色任务", task_id="roles")
        first_layer = window.open_raster(first)
        second_layer = window.open_raster(second)
        task = window.current_task
        assert task is not None
        assert not hasattr(window.conversation_panel, "role_combo")

        first_card = window._cards[first_layer.layer_id]
        second_card = window._cards[second_layer.layer_id]
        first_card.role_combo.setCurrentIndex(first_card.role_combo.findData("red"))
        second_card = window._cards[second_layer.layer_id]
        second_card.role_combo.setCurrentIndex(second_card.role_combo.findData("nir"))
        qapp.processEvents()  # type: ignore[attr-defined]

        roles = {Path(layer.path).name: layer.role for layer in list_layers(task)}
        assert roles == {"a.tif": "red", "b.tif": "nir"}
        # 同一任务内改角色不应清掉用户正在输入的草稿。
        window.conversation_panel.conversation_input.setPlainText("保留这段草稿")
        first_card = window._cards[first_layer.layer_id]
        first_card.role_combo.setCurrentIndex(first_card.role_combo.findData("input"))
        assert window.conversation_panel.input_text() == "保留这段草稿"
        first_card.role_combo.setCurrentIndex(first_card.role_combo.findData("red"))
        suggestion = infer_ndvi_selection(list_layers(task))
        assert suggestion.red is not None and suggestion.nir is not None
        assert suggestion.red.path == str(first.resolve())
        assert suggestion.nir.path == str(second.resolve())
    finally:
        window.close()
