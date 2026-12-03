"""Phase 4 统一算法登记表与侧栏中文能力说明测试。"""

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


def test_registry_contains_index_ortho_registration_and_atmosphere() -> None:
    """登记表至少覆盖 NDVI/NDWI/EVI/SAVI、正射、配准与三种大气校正。"""
    for algorithm_id in (*INDEX_ALGORITHM_IDS, "ortho", "registration", *ATMOSPHERE_ALGORITHM_IDS):
        spec = get_algorithm(algorithm_id)
        assert spec.algorithm_id == algorithm_id
        assert spec.name
        assert spec.summary
        assert spec.roles
        assert spec.grid_text
        assert spec.calibration_text
        assert spec.result_text
        assert spec.tools

    ndvi = get_algorithm("ndvi")
    assert "归一化植被指数" in ndvi.name
    assert ndvi.requires_calibration is True
    assert ndvi.result_type == "raster"
    assert ndvi.requires_sixs is False
    assert {role.role_id for role in ndvi.roles} == {"red", "nir"}

    ndwi = get_algorithm("ndwi")
    assert {role.role_id for role in ndwi.roles} == {"green", "nir"}
    evi = get_algorithm("evi")
    assert {role.role_id for role in evi.roles} == {"blue", "red", "nir"}
    savi = get_algorithm("savi")
    assert {role.role_id for role in savi.roles} == {"red", "nir"}

    assert get_algorithm("ortho").tools[0] == "orthorectify"
    assert "match_reference_image" in get_algorithm("registration").tools
    for algorithm_id in ATMOSPHERE_ALGORITHM_IDS:
        assert get_algorithm(algorithm_id).requires_sixs is True


def test_registry_other_capabilities_are_registered_in_chinese() -> None:
    """其它已注册能力也要进入登记表，并给出中文说明。"""
    for algorithm_id in (
        "radiometric_calibration",
        "band_math",
        "clip",
        "mosaic",
        "stats",
        "classification",
        "color_stretch",
    ):
        spec = get_algorithm(algorithm_id)
        assert spec.name
        assert spec.summary
        assert any("\u4e00" <= char <= "\u9fff" for char in spec.summary)


def test_role_labels_cover_green_blue_dem_and_reference() -> None:
    """文件芯片角色集合扩展了绿光、蓝光、DEM 与参考影像。"""
    for role in ("red", "nir", "green", "blue", "dem", "reference"):
        assert role in ROLE_LABELS
        assert ROLE_LABELS[role]


def test_capability_text_uses_chinese_descriptions(tmp_path) -> None:
    """侧栏说明以中文能力说明为主，并覆盖登记表中的主要算法。"""
    task = create_task(tmp_path, "能力任务", task_id="capability")
    text = capability_text([], tool_names=("compute_ndvi", "compute_ndwi"))
    for keyword in (
        "归一化植被指数",
        "归一化水体指数",
        "增强型植被指数",
        "土壤调节植被指数",
        "正射",
        "配准",
        "大气校正",
        "网格预检",
        "辐射定标",
    ):
        assert keyword in text
    assert text.count("compute_") <= 2
    assert text.startswith("当前任务还没有挂上文件。")

    context = build_agent_context(task, [], tool_names=("compute_ndvi", "compute_ndwi"))
    assert "归一化植被指数" in context
    assert "compute_ndvi" in context
    assert "已挂上的文件" in context

    sidebar = sidebar_text([], tool_names=("compute_ndvi",))
    assert "归一化植被指数" in sidebar


def test_registered_ids_are_stable_and_unique() -> None:
    """算法标识必须稳定且无重复。"""
    identifiers = [spec.algorithm_id for spec in all_algorithms()]
    assert len(identifiers) == len(set(identifiers))
    assert set(identifiers) == set(ALGORITHMS)
