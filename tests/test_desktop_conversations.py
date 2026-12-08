"""任务内多段对话落盘与上下文注入测试。"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import numpy as np
import pytest

from rs_agent.desktop import (
    append_message,
    create_conversation,
    create_task,
    list_conversations,
    list_layers,
    load_conversation,
    register_layer,
)
from rs_agent.desktop.conversation_context import build_agent_context, capability_text
from tests.raster_factory import write_tif


def test_conversations_are_persisted_and_reloaded(tmp_path: Path) -> None:
    """会话索引与消息写入任务文件夹，重新读取后内容和顺序不变。"""
    task = create_task(tmp_path, "对话任务", task_id="conversation-task")
    conversation = create_conversation(task, title="第一段")
    append_message(task, conversation.conversation_id, "user", "先打开影像")
    append_message(task, conversation.conversation_id, "assistant", "已打开，请继续")

    assert task.conversations_dir.is_dir()
    assert (task.conversations_dir / "index.json").is_file()
    conversation_file = task.conversations_dir / f"{conversation.conversation_id}.json"
    assert conversation_file.is_file()
    payload = json.loads(conversation_file.read_text(encoding="utf-8"))
    assert payload["title"] == "第一段"
    assert [item["role"] for item in payload["messages"]] == ["user", "assistant"]

    summaries = list_conversations(task)
    assert [item.conversation_id for item in summaries] == [conversation.conversation_id]
    assert summaries[0].message_count == 2

    reloaded = load_conversation(task, conversation.conversation_id)
    assert reloaded.messages[0].content == "先打开影像"
    assert reloaded.messages[1].role == "assistant"


def test_one_task_can_have_multiple_conversations(tmp_path: Path) -> None:
    """同一任务可以新开多段对话，索引按创建顺序保存。"""
    task = create_task(tmp_path, "多段会话", task_id="multi-conversation")
    first = create_conversation(task, title="对话 A")
    second = create_conversation(task, title="对话 B")
    append_message(task, first.conversation_id, "user", "A 的问题")
    append_message(task, second.conversation_id, "user", "B 的问题")

    summaries = list_conversations(task)
    assert [item.title for item in summaries] == ["对话 A", "对话 B"]
    assert [load_conversation(task, item.conversation_id).messages[0].content for item in summaries] == [
        "A 的问题",
        "B 的问题",
    ]


def test_context_lists_attached_layers_and_tool_directory(tmp_path: Path) -> None:
    """上下文注入文本包含显示名、路径、角色、元数据和工具目录。"""
    task = create_task(tmp_path, "上下文任务", task_id="context-task")
    source = tmp_path / "scene.tif"
    data = np.arange(3 * 40 * 50, dtype=np.uint16).reshape(3, 40, 50)
    write_tif(source, data)
    layer = register_layer(task, source, display_name="场景影像", role="input")

    context = build_agent_context(
        task,
        [layer],
        tool_names=("compute_ndvi", "radiometric_calibration"),
    )

    assert "上下文任务" in context
    assert "场景影像" in context
    assert str(source.resolve()) in context
    assert "角色：input" in context
    assert "50 × 40 像元" in context
    assert "EPSG:32650" in context
    assert "compute_ndvi" in context
    assert "radiometric_calibration" in context
    assert "先向用户询问" in context

    capability = capability_text([layer], tool_names=("compute_ndvi",))
    assert "已挂上 1 个文件" in capability
    assert "归一化植被指数" in capability
    assert "网格预检" in capability


def test_list_and_load_conversations_do_not_create_directory(tmp_path: Path) -> None:
    """列举/读取缺失的对话目录时保持只读，不补建 conversations/。"""
    task = create_task(tmp_path, "只读列举", task_id="conversation-readonly")
    # create_task 会建好子目录；删掉后模拟外部任务只有 task.json 的情况。
    shutil.rmtree(task.conversations_dir)

    assert list_conversations(task) == []
    assert not task.conversations_dir.exists()

    with pytest.raises(ValueError):
        load_conversation(task, "missing")
    assert not task.conversations_dir.exists()


def test_conversation_rejects_path_traversal(tmp_path: Path) -> None:
    """会话标识不能逃出 conversations 目录。"""
    task = create_task(tmp_path, "安全检查", task_id="conversation-safety")
    with pytest.raises(ValueError):
        create_conversation(task, conversation_id="../outside")
    with pytest.raises(ValueError):
        load_conversation(task, "/etc/passwd")


def test_new_conversation_sees_existing_layers(tmp_path: Path) -> None:
    """新会话不复制图层，但仍能通过任务图层生成相同上下文。"""
    task = create_task(tmp_path, "沿用图层", task_id="reuse-layers")
    source = tmp_path / "reuse.tif"
    write_tif(source, np.ones((3, 20, 30), dtype=np.float32))
    register_layer(task, source, display_name="复用影像")

    first = create_conversation(task, title="对话 1")
    second = create_conversation(task, title="对话 2")
    assert first.conversation_id != second.conversation_id

    layers = list_layers(task)
    context = build_agent_context(task, layers, tool_names=("compute_ndvi",))
    assert "复用影像" in context
    assert str(source.resolve()) in context
