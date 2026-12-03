"""Phase 4 NDWI/EVI/SAVI 桌面逻辑与通用向导测试。"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import numpy as np
import pytest

pytest.importorskip("PySide6")

from rs_agent.desktop.algorithm_dialog import AlgorithmWizard  # noqa: E402
from rs_agent.desktop.algorithm_workflow import (  # noqa: E402
    AlgorithmRunResult,
    IndexJob,
    inspect_index_inputs,
)
from rs_agent.desktop.algorithm_workflow import execute_index_job  # noqa: E402
from rs_agent.desktop.grid_preflight import compare_grids  # noqa: E402
from rs_agent.desktop.ndvi_workflow import (  # noqa: E402
    CALIBRATION_CALIBRATE,
    BandSelection,
    CalibrationRequiredError,
    GridMismatchError,
)
from rs_agent.desktop.raster_metadata import read_raster_metadata  # noqa: E402
from rs_agent.desktop.tasks import create_task, list_layers, register_layer  # noqa: E402
from tests.raster_factory import write_tif  # noqa: E402


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _make_inputs(tmp_path: Path) -> tuple[dict[str, Path], object]:
    task = create_task(tmp_path / "workspace", "指数任务", task_id="phase4-index")
    green = tmp_path / "green.tif"
    red = tmp_path / "red.tif"
    blue = tmp_path / "blue.tif"
    nir = tmp_path / "nir.tif"
    write_tif(green, np.full((1, 20, 24), 0.6, dtype=np.float32))
    write_tif(red, np.full((1, 20, 24), 0.2, dtype=np.float32))
    write_tif(blue, np.full((1, 20, 24), 0.1, dtype=np.float32))
    write_tif(nir, np.full((1, 20, 24), 0.4, dtype=np.float32))
    return {"green": green, "red": red, "blue": blue, "nir": nir}, task


def _selection(path: Path, band: int = 1) -> BandSelection:
    return BandSelection(str(path), band, path.name)


def test_ndwi_evi_savi_write_results_without_touching_sources(tmp_path: Path) -> None:
    """三种指数都写出到 results/，数值符合各自公式，源文件字节不变。"""
    paths, task = _make_inputs(tmp_path)
    before = {key: _digest(value) for key, value in paths.items()}
    results: list[AlgorithmRunResult] = []

    ndwi = execute_index_job(
        IndexJob(
            algorithm_id="ndwi",
            results_dir=task.results_dir,
            reports_dir=task.reports_dir,
            inputs={"green": _selection(paths["green"]), "nir": _selection(paths["nir"])},
        )
    )
    assert isinstance(ndwi, AlgorithmRunResult)
    results.append(ndwi)

    evi = execute_index_job(
        IndexJob(
            algorithm_id="evi",
            results_dir=task.results_dir,
            reports_dir=task.reports_dir,
            inputs={
                "blue": _selection(paths["blue"]),
                "red": _selection(paths["red"]),
                "nir": _selection(paths["nir"]),
            },
        )
    )
    assert isinstance(evi, AlgorithmRunResult)
    results.append(evi)

    savi = execute_index_job(
        IndexJob(
            algorithm_id="savi",
            results_dir=task.results_dir,
            reports_dir=task.reports_dir,
            inputs={"red": _selection(paths["red"]), "nir": _selection(paths["nir"])},
        )
    )
    assert isinstance(savi, AlgorithmRunResult)
    results.append(savi)

    import rasterio

    expected = {
        "ndwi": (0.6 - 0.4) / (0.6 + 0.4),
        "evi": 2.5 * (0.4 - 0.2) / (0.4 + 6 * 0.2 - 7.5 * 0.1 + 1.0),
        "savi": 1.5 * (0.4 - 0.2) / (0.4 + 0.2 + 0.5),
    }
    for result in results:
        output = Path(result.output_path)
        assert output.is_file()
        assert output.parent == task.results_dir
        with rasterio.open(output) as dataset:
            assert float(dataset.read(1)[0, 0]) == pytest.approx(
                expected[result.algorithm_id], abs=1e-5
            )
        assert result.report_path is not None
        payload = json.loads(Path(result.report_path).read_text(encoding="utf-8"))
        assert payload["algorithm_id"] == result.algorithm_id
        assert payload["output_path"] == result.output_path
        assert payload["grid_consistent"] is True
        assert payload["calibration"]["mode"] == "auto"

    assert {key: _digest(value) for key, value in paths.items()} == before
    source_paths = {path.resolve() for path in paths.values()}
    assert all(Path(result.output_path).resolve() not in source_paths for result in results)


def test_integer_index_requires_calibration_and_can_calibrate(tmp_path: Path) -> None:
    """整数 DN 未定标必须报错；选择定标后写出 float32 中间文件。"""
    task = create_task(tmp_path / "workspace", "定标指数", task_id="phase4-cal")
    green = tmp_path / "green_dn.tif"
    nir = tmp_path / "nir_dn.tif"
    write_tif(green, np.full((1, 16, 18), 1000, dtype=np.uint16))
    write_tif(nir, np.full((1, 16, 18), 3000, dtype=np.uint16))

    with pytest.raises(CalibrationRequiredError):
        execute_index_job(
            IndexJob(
                algorithm_id="ndwi",
                results_dir=task.results_dir,
                reports_dir=task.reports_dir,
                inputs={"green": _selection(green), "nir": _selection(nir)},
            )
        )
    assert not list(task.results_dir.glob("*.tif"))

    result = execute_index_job(
        IndexJob(
            algorithm_id="ndwi",
            results_dir=task.results_dir,
            reports_dir=task.reports_dir,
            inputs={"green": _selection(green), "nir": _selection(nir)},
            calibration_mode=CALIBRATION_CALIBRATE,
            gain=0.0001,
            offset=0.0,
        )
    )
    assert isinstance(result, AlgorithmRunResult)
    assert len(result.calibrated) == 2
    for path in result.calibrated:
        assert read_raster_metadata(path).dtype == "float32"
    assert Path(result.output_path).is_file()
    assert "radiometric_calibration" in "\n".join(result.summary_lines)


def test_grid_mismatch_requires_explicit_alignment_reference(tmp_path: Path) -> None:
    """网格不一致时不自动重采样；明确参考角色后写出对齐新文件。"""
    task = create_task(tmp_path / "workspace", "对齐指数", task_id="phase4-align")
    green = tmp_path / "green_big.tif"
    nir = tmp_path / "nir_small.tif"
    write_tif(green, np.full((1, 24, 30), 0.6, dtype=np.float32))
    write_tif(
        nir,
        np.full((1, 12, 15), 0.4, dtype=np.float32),
        transform=__import__("rasterio").transform.Affine(
            20.0, 0.0, 500000.0, 0.0, -20.0, 4000000.0
        ),
    )
    before = (_digest(green), _digest(nir))
    inputs = {"green": _selection(green), "nir": _selection(nir)}
    inspection = inspect_index_inputs("ndwi", inputs)
    assert not inspection.grid_consistent
    assert not compare_grids(green, nir).consistent

    with pytest.raises(GridMismatchError):
        execute_index_job(
            IndexJob(
                algorithm_id="ndwi",
                results_dir=task.results_dir,
                reports_dir=task.reports_dir,
                inputs=inputs,
            )
        )
    assert not list(task.results_dir.glob("*.tif"))

    result = execute_index_job(
        IndexJob(
            algorithm_id="ndwi",
            results_dir=task.results_dir,
            reports_dir=task.reports_dir,
            inputs=inputs,
            alignment_reference="nir",
            resampling="bilinear",
        )
    )
    assert isinstance(result, AlgorithmRunResult)
    assert list(task.results_dir.glob("*对齐*.tif"))
    assert (_digest(green), _digest(nir)) == before
    assert "对齐" in "\n".join(result.summary_lines)


def test_algorithm_wizard_builds_index_job_for_ndwi(tmp_path: Path, qapp: object) -> None:
    """通用向导为 NDWI 收集绿光/近红外角色并构建后台请求。"""
    paths, task = _make_inputs(tmp_path)
    register_layer(task, paths["green"], display_name="绿光.tif", role="green")
    register_layer(task, paths["nir"], display_name="近红外.tif", role="nir")
    wizard = AlgorithmWizard(task, list_layers(task), "ndwi")
    try:
        wizard.set_role_path("green", str(paths["green"]), band=1)
        wizard.set_role_path("nir", str(paths["nir"]), band=1)
        qapp.processEvents()  # type: ignore[attr-defined]
        assert wizard.inspection is not None
        assert wizard.inspection.grid_consistent
        assert wizard.run_button.isEnabled()
        job = wizard.build_job()
        assert isinstance(job, IndexJob)
        assert job.algorithm_id == "ndwi"
        assert set(job.inputs) == {"green", "nir"}
        assert job.calibration_mode == "auto"
    finally:
        wizard.close()
