"""desktop-shell sidecar 本地计算接口的端到端测试。

测试会独立拉起 ``desktop-shell/sidecar/server.py``，通过 localhost 发 JSON
请求；夹具 GeoTIFF 全部写在临时目录，不依赖仓库里的样例大图。
"""

from __future__ import annotations

import json
import os
import select
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import rasterio

from rs_agent.desktop.preview import build_preview
from rs_algorithms.indices import calc_evi, calc_ndvi, calc_ndwi, calc_savi
from tests.raster_factory import write_tif

SERVER = Path(__file__).resolve().parents[1] / "desktop-shell" / "sidecar" / "server.py"
NAN = float("nan")


def _python_executable() -> str:
    return os.environ.get("RS_AGENT_PYTHON") or sys.executable


def _read_listening(proc: subprocess.Popen[bytes], timeout: float = 10.0) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise AssertionError("sidecar 启动超时，未打印 listening 握手")
        ready, _, _ = select.select([proc.stdout], [], [], remaining)
        if not ready:
            if proc.poll() is not None:
                raise AssertionError(f"sidecar 提前退出：{proc.returncode}")
            continue
        line = proc.stdout.readline()
        if not line:
            raise AssertionError(f"sidecar 提前关闭 stdout：{proc.returncode}")
        try:
            message = json.loads(line.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            continue
        if message.get("event") == "listening" and isinstance(message.get("port"), int):
            return message


@pytest.fixture(scope="module")
def sidecar(tmp_path_factory: pytest.TempPathFactory):
    work = tmp_path_factory.mktemp("sidecar-service")
    proc = subprocess.Popen(
        [_python_executable(), str(SERVER), "--host", "127.0.0.1", "--port", "0"],
        cwd=str(work),
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        env={**os.environ, "PYTHONUNBUFFERED": "1"},
    )
    try:
        listening = _read_listening(proc)
    except Exception:
        proc.kill()
        proc.wait(timeout=5)
        raise
    yield {"port": listening["port"], "work": work, "proc": proc}
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=5)


def _request(
    port: int,
    method: str,
    path: str,
    payload: dict[str, Any] | None = None,
) -> tuple[int, dict[str, Any]]:
    data = None
    headers = {"Accept": "application/json"}
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json; charset=utf-8"
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}", data=data, method=method, headers=headers
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            body = response.read()
            status = response.status
    except urllib.error.HTTPError as exc:
        body = exc.read()
        status = exc.code
    return status, json.loads(body.decode("utf-8"))


@pytest.fixture
def float_bands(tmp_path: Path) -> dict[str, str]:
    return {
        "blue": write_tif(
            tmp_path / "blue.tif",
            np.array([[0.1, 0.2], [0.15, 0.25]], dtype=np.float32),
        ),
        "green": write_tif(
            tmp_path / "green.tif",
            np.array([[0.2, 0.3], [0.25, 0.35]], dtype=np.float32),
        ),
        "red": write_tif(
            tmp_path / "red.tif",
            np.array([[0.2, 0.4], [0.3, 0.45]], dtype=np.float32),
        ),
        "nir": write_tif(
            tmp_path / "nir.tif",
            np.array([[0.6, 0.5], [0.55, 0.65]], dtype=np.float32),
        ),
    }


def _bands(*roles: str, paths: dict[str, str]) -> dict[str, str]:
    return {role: paths[role] for role in roles}


def _compute(
    sidecar: dict[str, Any],
    index: str,
    bands: dict[str, Any],
    *,
    output_path: str | None = None,
    results_dir: str | None = None,
    **extra: Any,
) -> tuple[int, dict[str, Any]]:
    payload: dict[str, Any] = {
        "index": index,
        "bands": bands,
        "roles_confirmed": True,
        **extra,
    }
    if output_path is not None:
        payload["output_path"] = output_path
    if results_dir is not None:
        payload["results_dir"] = results_dir
    return _request(sidecar["port"], "POST", "/index/compute", payload)


def test_health_reports_index_service_mode(sidecar: dict[str, Any]) -> None:
    status, payload = _request(sidecar["port"], "GET", "/health")
    assert status == 200
    assert payload["ok"] is True
    assert payload["service"] == "rs-agent-sidecar"
    assert payload["mode"] == "index-service"
    assert isinstance(payload["pid"], int)
    assert payload["time"]


def test_scene_open_reads_metadata_and_treats_identity_scale_offset_as_absent(
    sidecar: dict[str, Any], tmp_path: Path
) -> None:
    scene = tmp_path / "scene.tif"
    write_tif(
        scene,
        np.array(
            [
                [[8000, 12000], [9000, 0]],
                [[14000, 10000], [12000, 0]],
            ],
            dtype=np.uint16,
        ),
        nodata=0,
    )
    with rasterio.open(scene, "r+") as dataset:
        dataset.set_band_description(1, "red")
        dataset.set_band_description(2, "nir")
        dataset.scales = (0.0001, 1.0)
        dataset.offsets = (-0.1, 0.0)
        dataset.update_tags(ACQUISITION="unit-test")
        dataset.update_tags(1, ROLE="red")
        dataset.update_tags(2, ROLE="nir")

    status, payload = _request(
        sidecar["port"], "POST", "/scene/open", {"path": str(scene)}
    )
    assert status == 200
    assert payload["ok"] is True
    info = payload["scene"]["files"][0]["metadata"]
    assert Path(payload["scene"]["path"]).resolve() == scene.resolve()
    assert info["width"] == 2
    assert info["height"] == 2
    assert info["band_count"] == 2
    assert info["dtype"] == "uint16"
    assert info["crs_epsg"] == 32650
    assert info["nodata"] == 0
    assert info["band_descriptions"] == ["red", "nir"]
    assert info["tags"]["ACQUISITION"] == "unit-test"
    assert info["band_tags"][0]["ROLE"] == "red"
    # 第 1 波段有真实 scale/offset；第 2 波段的 1.0/0.0 只表示“没有标签”。
    assert info["band_scales"] == [0.0001, None]
    assert info["band_offsets"] == [-0.1, None]
    assert info["band_scale_offset_present"] == [True, False]
    assert payload["scene"]["bands"][0]["scale"] == pytest.approx(0.0001)
    assert payload["scene"]["bands"][0]["offset"] == pytest.approx(-0.1)
    assert payload["scene"]["bands"][1]["scale"] is None
    assert payload["scene"]["bands"][1]["offset"] is None

    role_status, role_payload = _request(
        sidecar["port"],
        "POST",
        "/scene/open",
        {
            "bands": {
                "red": {"path": str(scene), "band": 1},
                "nir": {"path": str(scene), "band": 2},
            }
        },
    )
    assert role_status == 200
    assert role_payload["scene"]["provided_roles"] == ["nir", "red"]
    assert set(role_payload["scene"]["available_indices"]) >= {"ndvi", "savi"}
    assert [entry["role"] for entry in role_payload["scene"]["bands"]] == ["red", "nir"]

    bad_status, bad_payload = _request(
        sidecar["port"], "POST", "/scene/open", {"path": str(tmp_path / "missing.tif")}
    )
    assert bad_status == 400
    assert bad_payload["ok"] is False
    assert bad_payload["error"] == "raster_unreadable"


def test_index_compute_stops_when_roles_are_not_confirmed(
    sidecar: dict[str, Any], float_bands: dict[str, str], tmp_path: Path
) -> None:
    output = tmp_path / "unconfirmed.tif"
    status, payload = _compute(
        sidecar,
        "ndvi",
        _bands("red", "nir", paths=float_bands),
        output_path=str(output),
        roles_confirmed=False,
    )
    assert status == 200
    assert payload["ok"] is False
    assert payload["needs_input"] is True
    assert payload["reason"] == "band_roles_unconfirmed"
    assert payload["missing"] == ["red", "nir"]
    assert payload["known"] == {"index": "ndvi"}
    assert not output.exists()


def test_evi_without_blue_stops_and_does_not_downgrade_to_ndvi(
    sidecar: dict[str, Any], float_bands: dict[str, str], tmp_path: Path
) -> None:
    output = tmp_path / "evi.tif"
    status, payload = _compute(
        sidecar,
        "evi",
        _bands("red", "nir", paths=float_bands),
        output_path=str(output),
    )
    assert status == 200
    assert payload["ok"] is False
    assert payload["needs_input"] is True
    assert payload["reason"] == "evi_missing_blue"
    assert payload["missing"] == ["blue"]
    assert payload["known"]["index"] == "evi"
    assert "不会暗降为 NDVI" in payload["message"]
    assert not output.exists()


def test_volume_limit_returns_structured_needs_input(
    sidecar: dict[str, Any], float_bands: dict[str, str], tmp_path: Path
) -> None:
    output = tmp_path / "limited.tif"
    status, payload = _compute(
        sidecar,
        "ndvi",
        _bands("red", "nir", paths=float_bands),
        output_path=str(output),
        max_pixels=3,
    )
    assert status == 200
    assert payload["ok"] is False
    assert payload["needs_input"] is True
    assert payload["reason"] == "volume_limit_exceeded"
    assert payload["known"] == {"pixels": 4, "max_pixels": 3}
    assert not output.exists()


def test_output_cannot_overwrite_input(
    sidecar: dict[str, Any], float_bands: dict[str, str]
) -> None:
    before = Path(float_bands["red"]).read_bytes()
    status, payload = _compute(
        sidecar,
        "ndvi",
        _bands("red", "nir", paths=float_bands),
        output_path=float_bands["red"],
    )
    assert status == 200
    assert payload["ok"] is False
    assert payload["reason"] == "output_overwrites_input"
    assert Path(float_bands["red"]).read_bytes() == before


def test_four_indices_write_real_geotiffs_matching_kernels(
    sidecar: dict[str, Any], float_bands: dict[str, str], tmp_path: Path
) -> None:
    inputs = {role: Path(path).read_bytes() for role, path in float_bands.items()}
    nir = np.array([[0.6, 0.5], [0.55, 0.65]], dtype=np.float32)
    red = np.array([[0.2, 0.4], [0.3, 0.45]], dtype=np.float32)
    green = np.array([[0.2, 0.3], [0.25, 0.35]], dtype=np.float32)
    blue = np.array([[0.1, 0.2], [0.15, 0.25]], dtype=np.float32)
    cases = {
        "ndvi": (
            _bands("red", "nir", paths=float_bands),
            calc_ndvi(nir, red, NAN),
        ),
        "ndwi": (
            _bands("green", "nir", paths=float_bands),
            calc_ndwi(green, nir, NAN),
        ),
        "evi": (
            _bands("blue", "red", "nir", paths=float_bands),
            calc_evi(nir, red, blue, NAN),
        ),
        "savi": (
            _bands("red", "nir", paths=float_bands),
            calc_savi(nir, red, NAN, soil_l=0.5),
        ),
    }

    for name, (bands, expected) in cases.items():
        output = tmp_path / f"{name}.tif"
        status, payload = _compute(
            sidecar,
            name,
            bands,
            output_path=str(output),
            chunk_size=1,
        )
        assert status == 200, payload
        assert payload["ok"] is True, payload
        assert payload["index"] == name.upper()
        assert Path(payload["output_path"]) == output
        assert payload["width"] == 2
        assert payload["height"] == 2
        assert payload["output_nodata"] == -9999.0
        assert output.is_file()
        with rasterio.open(output) as dataset:
            assert dataset.dtypes[0] == "float32"
            assert dataset.nodata == pytest.approx(-9999.0)
            assert dataset.descriptions[0] == name.upper()
            np.testing.assert_array_equal(
                dataset.read(1), np.asarray(expected, dtype=np.float32)
            )

    for role, path in float_bands.items():
        assert Path(path).read_bytes() == inputs[role], f"{role} 输入被覆盖"


def test_index_compute_returns_statistics_from_written_result(
    sidecar: dict[str, Any], float_bands: dict[str, str], tmp_path: Path
) -> None:
    output = tmp_path / "ndvi-with-stats.tif"
    status, payload = _compute(
        sidecar,
        "ndvi",
        _bands("red", "nir", paths=float_bands),
        output_path=str(output),
    )
    assert status == 200 and payload["ok"] is True
    with rasterio.open(output) as dataset:
        values = dataset.read(1)
    stats = payload["statistics"]
    assert stats["valid_pixels"] == values.size
    assert stats["total_pixels"] == values.size
    assert stats["valid_ratio"] == pytest.approx(1.0)
    assert stats["min"] == pytest.approx(float(np.min(values)))
    assert stats["max"] == pytest.approx(float(np.max(values)))
    assert stats["mean"] == pytest.approx(float(np.mean(values)))
    assert stats["std"] == pytest.approx(float(np.std(values)))


def test_default_results_are_unique_and_not_inputs(
    sidecar: dict[str, Any], float_bands: dict[str, str], tmp_path: Path
) -> None:
    results_dir = tmp_path / "results"
    first_status, first = _compute(
        sidecar,
        "ndvi",
        _bands("red", "nir", paths=float_bands),
        results_dir=str(results_dir),
    )
    second_status, second = _compute(
        sidecar,
        "ndvi",
        _bands("red", "nir", paths=float_bands),
        results_dir=str(results_dir),
    )
    assert first_status == 200 and first["ok"] is True
    assert second_status == 200 and second["ok"] is True
    first_path = Path(first["output_path"])
    second_path = Path(second["output_path"])
    assert first_path.parent == results_dir
    assert second_path.parent == results_dir
    assert first_path != second_path
    assert first_path.exists() and second_path.exists()
    inputs = {Path(path).resolve() for path in float_bands.values()}
    assert first_path.resolve() not in inputs
    assert second_path.resolve() not in inputs


def _read_preview(path: Path) -> np.ndarray:
    with rasterio.open(path) as dataset:
        return dataset.read()


def test_preview_of_compute_result_uses_build_preview_and_new_file(
    sidecar: dict[str, Any], float_bands: dict[str, str], tmp_path: Path
) -> None:
    status, result = _compute(
        sidecar,
        "ndvi",
        _bands("red", "nir", paths=float_bands),
        output_path=str(tmp_path / "ndvi.tif"),
    )
    assert status == 200 and result["ok"] is True
    source = Path(result["output_path"])
    before = source.read_bytes()

    status, payload = _request(
        sidecar["port"],
        "POST",
        "/preview",
        {
            "source_path": str(source),
            "max_size": 64,
            "bands": [1],
            "results_dir": str(tmp_path / "previews"),
        },
    )
    assert status == 200, payload
    assert payload["ok"] is True
    assert Path(payload["source_path"]).resolve() == source.resolve()
    preview_path = Path(payload["preview_path"])
    assert preview_path.is_file()
    assert preview_path != source
    assert preview_path.parent == tmp_path / "previews"
    assert payload["source_width"] == 2
    assert payload["source_height"] == 2
    assert payload["width"] == 2
    assert payload["height"] == 2
    assert payload["bands"] == [1]
    assert payload["mode"] == "gray"
    assert source.read_bytes() == before

    expected = build_preview(source, max_size=64, bands=[1])
    np.testing.assert_array_equal(_read_preview(preview_path), expected.array[np.newaxis, ...])


def test_preview_of_real_scene_is_not_static_and_never_overwrites_source(
    sidecar: dict[str, Any], tmp_path: Path
) -> None:
    scene = tmp_path / "scene.tif"
    values = np.arange(3 * 40 * 50, dtype=np.uint16).reshape(3, 40, 50)
    write_tif(scene, values)
    before = scene.read_bytes()

    status, payload = _request(
        sidecar["port"],
        "POST",
        "/preview",
        {"path": str(scene), "max_size": 32, "bands": [1, 2, 3]},
    )
    assert status == 200, payload
    assert payload["ok"] is True
    assert Path(payload["source_path"]).resolve() == scene.resolve()
    assert payload["source_width"] == 50
    assert payload["source_height"] == 40
    assert payload["width"] == 32
    assert payload["height"] == 26
    assert payload["bands"] == [1, 2, 3]
    assert payload["mode"] == "rgb"
    preview_path = Path(payload["preview_path"])
    assert preview_path.is_file()
    assert preview_path.resolve() != scene.resolve()
    assert scene.read_bytes() == before
    with rasterio.open(preview_path) as dataset:
        assert dataset.count == 3
        assert dataset.dtypes[0] == "uint8"
        assert dataset.width == 32
        assert dataset.height == 26

    status, refused = _request(
        sidecar["port"],
        "POST",
        "/preview",
        {"path": str(scene), "max_size": 32, "bands": [1], "output_path": str(scene)},
    )
    assert status == 400
    assert refused["ok"] is False
    assert "原始影像" in refused["message"]
    assert scene.read_bytes() == before


def test_preview_can_also_return_displayable_png(
    sidecar: dict[str, Any], tmp_path: Path
) -> None:
    """Chromium 的 <img> 不能直接显示 GeoTIFF；png:true 应额外写出可直接显示的 PNG。"""
    scene = tmp_path / "scene-png.tif"
    values = np.arange(3 * 24 * 32, dtype=np.uint16).reshape(3, 24, 32)
    write_tif(scene, values)
    before = scene.read_bytes()
    results_dir = tmp_path / "preview-results"

    status, payload = _request(
        sidecar["port"],
        "POST",
        "/preview",
        {
            "source_path": str(scene),
            "max_size": 64,
            "bands": [1, 2, 3],
            "results_dir": str(results_dir),
            "png": True,
        },
    )
    assert status == 200, payload
    assert payload["ok"] is True
    geotiff = Path(payload["preview_path"])
    png = Path(payload["preview_png_path"])
    assert geotiff.is_file()
    assert png.is_file()
    assert geotiff.parent == results_dir
    assert png.parent == results_dir
    assert png.resolve() != scene.resolve()
    assert png.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
    assert scene.read_bytes() == before

    # 真正的 JSON 布尔才触发 PNG；字符串 "true" 保持旧返回，不悄悄扩展。
    status, legacy = _request(
        sidecar["port"],
        "POST",
        "/preview",
        {
            "source_path": str(scene),
            "max_size": 64,
            "bands": [1, 2, 3],
            "results_dir": str(results_dir),
            "png": "true",
        },
    )
    assert status == 200, legacy
    assert legacy["ok"] is True
    assert "preview_png_path" not in legacy


def test_layer_list_reads_task_dirs_and_register_appends_without_copying(
    sidecar: dict[str, Any], tmp_path: Path
) -> None:
    """A3：/layer/list 按 input/results/reports 列真实文件；/layer/register 只登记路径。"""
    workspace = tmp_path / "layer-workspace"
    status, created = _request(
        sidecar["port"],
        "POST",
        "/task/create",
        {"workspace_root": str(workspace), "name": "图层任务"},
    )
    assert status == 200, created
    task_root = Path(created["task"]["root"])

    input_scene = task_root / "input" / "scene-in.tif"
    result_scene = task_root / "results" / "scene-out.tif"
    report = task_root / "reports" / "核对说明.txt"
    write_tif(input_scene, np.array([[1, 2], [3, 4]], dtype=np.uint16))
    write_tif(result_scene, np.array([[2, 3], [4, 5]], dtype=np.uint16))
    report.write_text("真实报告文件\n", encoding="utf-8")

    status, listed = _request(
        sidecar["port"],
        "POST",
        "/layer/list",
        {"workspace_root": str(workspace), "task_root": str(task_root)},
    )
    assert status == 200, listed
    assert listed["ok"] is True
    files = listed["files_by_kind"]
    assert [item["path"] for item in files["input"]] == [str(input_scene.resolve())]
    assert [item["path"] for item in files["results"]] == [str(result_scene.resolve())]
    assert [item["path"] for item in files["reports"]] == [str(report.resolve())]
    assert files["input"][0]["is_raster"] is True
    assert files["reports"][0]["is_raster"] is False
    assert all(item["kind"] == "input" for item in files["input"])
    # 打开/列出任务时只用 register_discovered_layers 扫任务自身 input/results。
    assert {Path(item["path"]).name for item in listed["layers"]} == {
        "scene-in.tif",
        "scene-out.tif",
    }

    external = tmp_path / "external" / "another.tif"
    external.parent.mkdir(parents=True, exist_ok=True)
    write_tif(external, np.array([[6, 7], [8, 9]], dtype=np.uint16))
    before = external.read_bytes()
    status, registered = _request(
        sidecar["port"],
        "POST",
        "/layer/register",
        {"task_root": str(task_root), "path": str(external), "display_name": "外部影像"},
    )
    assert status == 200, registered
    assert registered["ok"] is True
    assert registered["created"] is True
    assert registered["layer"]["path"] == str(external.resolve())
    assert registered["layer"]["display_name"] == "外部影像"
    assert external.read_bytes() == before
    assert external.is_file()
    assert not (task_root / "input" / external.name).exists()

    # 同一路径重复登记不再追加；图层数量保持 3。
    status, again = _request(
        sidecar["port"],
        "POST",
        "/layer/register",
        {"task_root": str(task_root), "path": str(external)},
    )
    assert status == 200, again
    assert again["created"] is False
    assert again["layer"]["layer_id"] == registered["layer"]["layer_id"]
    assert len(again["layers"]) == 3

    status, missing = _request(
        sidecar["port"],
        "POST",
        "/layer/register",
        {"task_root": str(task_root), "path": str(tmp_path / "不存在.tif")},
    )
    assert status == 400
    assert missing["ok"] is False
    assert missing["error"] == "task_error"


def test_external_task_open_and_layer_list_never_write_source(
    sidecar: dict[str, Any], tmp_path: Path
) -> None:
    """工作区外任务打开/列举时只读，不补子目录也不新建 layers.json。"""
    workspace = tmp_path / "external-workspace"
    external = tmp_path / "外部任务"
    external.mkdir()
    metadata = {
        "task_id": "external-task",
        "name": "外部任务",
        "root": str(external),
        "created_at": "2026-01-01T00:00:00+00:00",
    }
    (external / "task.json").write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    before = sorted(str(path.relative_to(external)) for path in external.rglob("*"))

    status, opened = _request(
        sidecar["port"],
        "POST",
        "/workspace/open",
        {"workspace_root": str(workspace), "task_dir": str(external)},
    )
    assert status == 200, opened
    assert opened["ok"] is True
    assert opened["external"] is True
    assert opened["conversations"] == []
    assert opened["layers"] == []
    assert opened["files_by_kind"] == {"input": [], "results": [], "reports": []}

    status, listed = _request(
        sidecar["port"],
        "POST",
        "/layer/list",
        {"workspace_root": str(workspace), "task_root": str(external)},
    )
    assert status == 200, listed
    assert listed["layers"] == []

    after = sorted(str(path.relative_to(external)) for path in external.rglob("*"))
    assert after == before, "打开/列举外部任务不得在源目录补建任何文件或子目录"
    for directory in ("input", "results", "reports", "conversations"):
        assert not (external / directory).exists()
    assert not (external / "layers.json").exists()
