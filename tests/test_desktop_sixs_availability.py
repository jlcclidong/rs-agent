"""Phase 4 6S 平台可用性与不可用提示测试。"""

from __future__ import annotations

import os
import platform
from pathlib import Path

import pytest

from rs_agent.desktop import algorithm_workflow
from rs_agent.desktop.algorithm_workflow import SceneJob, execute_scene_job
from rs_agent.desktop.sixs_availability import (
    SixsAvailability,
    SixsUnavailableError,
    check_sixs_availability,
    default_bundled_path,
    ensure_sixs_available,
)
from rs_agent.desktop.tasks import create_task
from rs_algorithms.sixs import _VENDOR


def test_windows_or_non_x86_64_reports_unavailable_without_coefficients(tmp_path: Path) -> None:
    """非 Linux x86_64 或缺少捆绑程序时明确提示「当前平台不可用 / 需自备 6S」。"""
    cases = [
        ("Windows", "AMD64"),
        ("Darwin", "arm64"),
        ("Linux", "aarch64"),
    ]
    for system, machine in cases:
        availability = check_sixs_availability(
            system=system,
            machine=machine,
            bundled_path=tmp_path / "not-there" / "sixs",
            path_lookup=lambda _name: None,
        )
        assert availability.available is False
        assert "当前平台不可用" in availability.message
        assert "需自备 6S" in availability.message
        assert availability.executable is None
        assert availability.to_dict()["available"] is False

    missing_binary = check_sixs_availability(
        system="Linux",
        machine="x86_64",
        bundled_path=tmp_path / "missing-sixs",
        path_lookup=lambda _name: None,
    )
    assert missing_binary.available is False
    assert "当前平台不可用 / 需自备 6S" in missing_binary.status_text


def test_default_bundled_path_matches_algorithm_layer() -> None:
    """不注入任何路径时，默认捆绑路径应与 rs_algorithms.sixs 的定位一致。"""
    if platform.system() != "Linux" or platform.machine() not in {"x86_64", "AMD64"}:
        pytest.skip("默认捆绑 6S 只在 Linux x86_64 上可用")
    expected = _VENDOR / "sixs"
    if not expected.is_file():
        pytest.skip("捆绑 6S 二进制不存在")

    assert default_bundled_path() == expected

    availability = check_sixs_availability()
    assert availability.available is True
    assert availability.executable is not None
    executable = Path(availability.executable)
    assert executable == expected
    assert executable.is_file()
    assert os.access(executable, os.X_OK)


def test_monkeypatched_platform_is_used(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """即使不传参数，monkeypatch 平台与捆绑路径也能得到不可用结果。"""
    monkeypatch.setattr("rs_agent.desktop.sixs_availability._platform.system", lambda: "Windows")
    monkeypatch.setattr("rs_agent.desktop.sixs_availability._platform.machine", lambda: "AMD64")
    monkeypatch.setattr(
        "rs_agent.desktop.sixs_availability._default_bundled_path",
        lambda: tmp_path / "missing",
    )
    monkeypatch.setattr(
        "rs_agent.desktop.sixs_availability._default_which",
        lambda _name: None,
    )
    availability = check_sixs_availability()
    assert availability.available is False
    assert "当前平台不可用 / 需自备 6S" in availability.message


def test_user_executable_is_allowed_on_other_platforms(tmp_path: Path) -> None:
    """用户自备并存在的可执行文件可以在其它平台使用。"""
    executable = tmp_path / "sixsV1.1"
    executable.write_text("#!/bin/sh\n", encoding="utf-8")
    availability = check_sixs_availability(
        executable=str(executable),
        system="Windows",
        machine="AMD64",
        bundled_path=tmp_path / "missing",
        path_lookup=lambda _name: None,
    )
    assert availability.available is True
    assert availability.executable == str(executable)
    assert "用户自备" in availability.source


def test_ensure_sixs_raises_clear_message(tmp_path: Path) -> None:
    """不可用时 ensure 抛错，而不是返回伪造系数。"""
    with pytest.raises(SixsUnavailableError) as excinfo:
        ensure_sixs_available(
            system="Windows",
            machine="AMD64",
            bundled_path=tmp_path / "missing",
            path_lookup=lambda _name: None,
        )
    assert "当前平台不可用 / 需自备 6S" in str(excinfo.value)


def test_atmospheric_job_is_blocked_before_tool_call(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """桌面大气校正 API 在 6S 不可用时立即失败，不写出任何结果。"""
    task = create_task(tmp_path / "workspace", "6S 受限", task_id="sixs-blocked")
    product = tmp_path / "LC08"
    product.mkdir()
    unavailable = SixsAvailability(
        available=False,
        message="当前平台不可用 / 需自备 6S：测试模拟。",
        system="Windows",
        machine="AMD64",
    )
    monkeypatch.setattr(
        algorithm_workflow,
        "check_sixs_availability",
        lambda **_kwargs: unavailable,
    )
    with pytest.raises(SixsUnavailableError) as excinfo:
        execute_scene_job(
            SceneJob(
                algorithm_id="atmospheric_landsat8",
                results_dir=task.results_dir,
                reports_dir=task.reports_dir,
                inputs={"product_dir": str(product)},
            )
        )
    assert "当前平台不可用 / 需自备 6S" in str(excinfo.value)
    assert not list(task.results_dir.iterdir())
    assert not list(task.reports_dir.iterdir())
