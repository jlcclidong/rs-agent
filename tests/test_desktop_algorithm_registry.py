"""桌面算法登记表：只保留 NDVI / NDWI / EVI / SAVI。"""

from __future__ import annotations

from rs_agent.desktop.algorithm_registry import (
    ALGORITHMS,
    ATMOSPHERE_ALGORITHM_IDS,
    INDEX_ALGORITHM_IDS,
    all_algorithms,
    capability_text,
    get_algorithm,
)
from rs_agent.desktop.conversation_context import build_agent_context, capability_text as sidebar_text
from rs_agent.desktop.ndvi_workflow import ROLE_LABELS
from rs_agent.desktop.tasks import create_task


def test_registry_contains_only_four_indices() -> None:
    assert tuple(ALGORITHMS) == INDEX_ALGORITHM_IDS
    assert ATMOSPHERE_ALGORITHM_IDS == ()
    for algorithm_id in INDEX_ALGORITHM_IDS:
        spec = get_algorithm(algorithm_id)
        assert spec.algorithm_id == algorithm_id
        assert spec.name
        assert spec.summary
        assert spec.roles
        assert spec.grid_text
        assert spec.calibration_text
        assert spec.result_text
        assert spec.tools

    assert "归一化植被指数" in get_algorithm("ndvi").name
    assert {role.role_id for role in get_algorithm("ndvi").roles} == {"red", "nir"}
    assert {role.role_id for role in get_algorithm("ndwi").roles} == {"green", "nir"}
    assert {role.role_id for role in get_algorithm("evi").roles} == {"blue", "red", "nir"}
    assert {role.role_id for role in get_algorithm("savi").roles} == {"red", "nir"}


def test_removed_algorithms_are_no_longer_registered() -> None:
    for algorithm_id in (
        "ortho",
        "registration",
        "atmospheric_landsat8",
        "atmospheric_sentinel2",
        "atmospheric_gf",
        "sixs",
        "radiometric_calibration",
        "band_math",
        "clip",
        "mosaic",
        "stats",
        "classification",
        "color_stretch",
    ):
        assert algorithm_id not in ALGORITHMS


def test_role_labels_cover_green_blue_dem_and_reference() -> None:
    for role in ("red", "nir", "green", "blue", "dem", "reference"):
        assert role in ROLE_LABELS
        assert ROLE_LABELS[role]


def test_capability_text_uses_chinese_descriptions(tmp_path) -> None:
    task = create_task(tmp_path, "能力任务", task_id="capability")
    text = capability_text([], tool_names=("compute_ndvi", "compute_ndwi"))
    for keyword in (
        "归一化植被指数",
        "归一化水体指数",
        "增强型植被指数",
        "土壤调节植被指数",
        "网格预检",
        "辐射定标",
    ):
        assert keyword in text
    assert "正射" not in text
    assert "配准" not in text
    assert "大气校正" not in text
    assert text.count("compute_") <= 2
    assert text.startswith("当前任务还没有挂上文件。")

    context = build_agent_context(task, [], tool_names=("compute_ndvi", "compute_ndwi"))
    assert "归一化植被指数" in context
    assert "compute_ndvi" in context
    assert "已挂上的文件" in context

    sidebar = sidebar_text([], tool_names=("compute_ndvi",))
    assert "归一化植被指数" in sidebar


def test_registered_ids_are_stable_and_unique() -> None:
    identifiers = [spec.algorithm_id for spec in all_algorithms()]
    assert len(identifiers) == len(set(identifiers))
    assert set(identifiers) == set(ALGORITHMS)
