"""不调用大模型的工具与智能体注册测试。"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from rs_agent.agent import INSTRUCTIONS, create_agent, tool_names
from rs_agent.cli import main

ROOT = Path(__file__).resolve().parents[1]
TOOLS_DIR = ROOT / "src" / "rs_agent" / "tools"


def test_agent_registers_ndvi_tool_without_model(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MODEL", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    agent = create_agent()
    assert agent.model is None
    assert "compute_ndvi" in tool_names(agent)


def test_model_identifier_comes_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setenv("MODEL", "openai:from-env")
    agent = create_agent()
    assert agent.model == "openai:from-env"


def test_explicit_model_overrides_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("MODEL", "openai:from-env")
    agent = create_agent("openai:from-argument")
    assert agent.model == "openai:from-argument"


def test_instructions_forbid_invented_raster_results() -> None:
    assert "工具" in INSTRUCTIONS
    assert "不要" in INSTRUCTIONS
    assert "栅格" in INSTRUCTIONS
    assert "辐射定标" in INSTRUCTIONS
    assert "scene_id" in INSTRUCTIONS


def test_ready_algorithms_are_registered_without_model(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MODEL", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    names = set(tool_names(create_agent()))
    required = {
        "compute_ndvi",
        "compute_ndwi",
        "compute_evi",
        "compute_savi",
        "radiometric_calibration",
        "band_math",
        "mlc_train",
        "mlc_predict",
        "kmeans_classify",
        "isodata_classify",
        "majority_filter",
        "remove_small_patches",
        "evaluate_accuracy_rasters",
        "svm_standardize",
        "svm_train",
        "mosaic_rasters",
        "feather_rasters",
        "clip_raster",
        "select_raster_bands",
        "raster_stats",
        "raster_percentile",
        "raster_histogram",
        "color_stretch",
        "run_sixs",
        "run_sixs_landsat8",
        "apply_landsat8_atmosphere",
        "apply_reflectance_atmosphere",
        "atmospheric_landsat8_scene",
        "rpc_fit_translation",
        "rpc_apply_bias",
        "point_in_polygon",
        "landsat_band_role",
        "atmospheric_correction_landsat8",
        "atmospheric_correction_sentinel2",
        "atmospheric_correction_gf",
        "orthorectify",
        "match_reference_image",
        "refine_with_gcps",
        "orthorectify_and_register",
        "list_algorithms",
    }
    assert required <= names


def test_tool_modules_do_not_import_agent() -> None:
    offenders: list[str] = []
    for path in sorted(TOOLS_DIR.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            imported: list[str] = []
            if isinstance(node, ast.Import):
                imported.extend(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                if node.module:
                    imported.append(node.module)
            for name in imported:
                if name == "pydantic_ai" or name.startswith("pydantic_ai."):
                    offenders.append(f"{path.name}: {name}")
                if name == "rs_agent.agent" or name.startswith("rs_agent.agent."):
                    offenders.append(f"{path.name}: {name}")
    assert offenders == []


def test_cli_tools_does_not_need_credentials(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("MODEL", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    assert main(["--tools"]) == 0
    output = capsys.readouterr().out
    assert "compute_ndvi" in output
    assert "radiometric_calibration" in output


def test_cli_help_does_not_need_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MODEL", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with pytest.raises(SystemExit) as exc:
        main(["--help"])
    assert exc.value.code == 0


def test_cli_prompt_requires_model_before_any_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("MODEL", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with pytest.raises(SystemExit, match="未设置 MODEL"):
        main(["计算 NDVI"])
