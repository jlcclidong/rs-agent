"""桌面任务文件夹与图层注册表测试。"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from rs_agent.desktop import create_task, list_layers, open_task, register_layer
from tests.raster_factory import write_tif


def test_create_task_makes_directories_and_persists_metadata(tmp_path: Path) -> None:
    """创建任务后应生成三个固定子目录，并能重新读出元数据。"""
    task = create_task(tmp_path, "示例任务", task_id="task-demo")

    assert task.root == (tmp_path / "task-demo").resolve()
    assert task.input_dir.is_dir()
    assert task.results_dir.is_dir()
    assert task.reports_dir.is_dir()
    assert task.metadata_path.is_file()

    reloaded = open_task(task.root)
    assert reloaded == task
    assert reloaded.name == "示例任务"
    assert reloaded.created_at == task.created_at
    assert open_task(task.metadata_path) == task


def test_register_layer_persists_and_does_not_overwrite_source(tmp_path: Path) -> None:
    """登记图层只保存路径，源文件内容保持不变，重启后仍能列出。"""
    task = create_task(tmp_path, "图层任务", task_id="task-layers")
    source = tmp_path / "red.tif"
    write_tif(source, np.arange(12, dtype=np.float32).reshape(3, 4))
    before = source.read_bytes()

    first = register_layer(task, source, display_name="红光")
    second = register_layer(
        task,
        source,
        display_name="红光结果",
        role="result",
    )

    assert source.read_bytes() == before
    assert first.path == str(source.resolve())
    assert first.display_name == "红光"
    assert first.role == "input"
    assert second.role == "result"
    assert task.layer_registry_path.is_file()

    reloaded = open_task(task.root)
    layers = list_layers(reloaded)
    assert [layer.layer_id for layer in layers] == [first.layer_id, second.layer_id]
    assert [layer.display_name for layer in layers] == ["红光", "红光结果"]
    assert [layer.role for layer in layers] == ["input", "result"]


def test_register_layer_rejects_missing_file(tmp_path: Path) -> None:
    """不存在的文件不能被登记为图层。"""
    task = create_task(tmp_path, "缺文件任务", task_id="task-missing")
    with pytest.raises(ValueError, match="不是可读文件"):
        register_layer(task, tmp_path / "missing.tif")
