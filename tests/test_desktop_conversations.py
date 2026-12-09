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
    delete_conversation,
    list_conversations,
    list_layers,
    load_conversation,
    register_layer,
    set_conversation_cards,
    set_conversation_title,
)
from rs_agent.desktop.conversations import StaleCardWriteError, conversation_path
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


def test_first_user_message_replaces_numbered_title_once(tmp_path: Path) -> None:
    """首句用户话先替换「对话 N」占位；后续轮次不再改写标题。"""
    task = create_task(tmp_path, "标题任务", task_id="conversation-title")
    conversation = create_conversation(task)
    assert conversation.title == "对话 1"

    first = append_message(
        task,
        conversation.conversation_id,
        "user",
        "请帮我看看这一景影像里的植被生长情况并给出建议",
    )
    assert first.title != "对话 1"
    assert len(first.title) <= 16

    second = append_message(task, conversation.conversation_id, "user", "再换个说法")
    assert second.title == first.title

    renamed = set_conversation_title(task, conversation.conversation_id, "植被查看")
    assert renamed.title == "植被查看"
    summaries = list_conversations(task)
    assert summaries[0].title == "植被查看"
    assert summaries[0].message_count == 2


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


def test_old_conversation_without_cards_still_loads(tmp_path: Path) -> None:
    """旧会话 JSON 没有 cards 字段时按空列表恢复，不能因此打不开。"""
    task = create_task(tmp_path, "旧会话", task_id="legacy-cards")
    conversation = create_conversation(task, title="没有卡片")
    append_message(task, conversation.conversation_id, "user", "先打开影像")

    path = conversation_path(task, conversation.conversation_id)
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert "cards" in payload  # 新写入默认带空列表
    payload.pop("cards")
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    reloaded = load_conversation(task, conversation.conversation_id)
    assert reloaded.cards == []
    assert reloaded.messages[0].content == "先打开影像"


def test_conversation_cards_round_trip_without_data_urls(tmp_path: Path) -> None:
    """方案卡 / 结果卡按路径与摘要 round-trip，不把巨大 dataURL 写进 JSON。"""
    task = create_task(tmp_path, "卡片落盘", task_id="cards-round-trip")
    conversation = create_conversation(task, title="卡片")
    cards = [
        {
            "type": "plan",
            "id": "live-plan-1",
            "index": "ndvi",
            "indexChosen": True,
            "bands": {
                "red": {"path": "/data/scene.tif", "band": 3},
                "nir": {"path": "/data/scene.tif", "band": 4},
            },
            "confirmed": True,
        },
        {
            "type": "result",
            "planId": "live-plan-1",
            "indexKey": "ndvi",
            "outputPath": "/data/results/ndvi.tif",
            "previewPngPath": "/data/results/ndvi.png",
            "sourceLayerId": "/data/scene.tif",
            "sourceName": "scene.tif",
            "sourcePreviewPath": "/data/results/scene.png",
            "statistics": {"mean": 0.42, "min": -0.2, "max": 0.9},
        },
    ]

    updated = set_conversation_cards(task, conversation.conversation_id, cards)
    assert updated.cards == cards

    payload = json.loads(
        conversation_path(task, conversation.conversation_id).read_text(encoding="utf-8")
    )
    assert payload["cards"] == cards
    serialized = json.dumps(payload)
    assert "data:image" not in serialized

    reloaded = load_conversation(task, conversation.conversation_id)
    assert reloaded.cards == cards
    # 卡片不属于文本消息，索引里的 message_count 不能被它们改写。
    summaries = list_conversations(task)
    assert summaries[0].message_count == 0


def test_stale_card_write_generation_does_not_overwrite_newer_cards(
    tmp_path: Path,
) -> None:
    """两路在途写盘：更晚拿到锁的旧 IPC 不得盖掉已落盘的新卡。"""
    task = create_task(tmp_path, "卡片代数", task_id="cards-generation")
    conversation = create_conversation(task, title="代数")
    conversation_id = conversation.conversation_id

    new_cards = [
        {
            "type": "result",
            "planId": "live-plan-1",
            "outputPath": "/data/results/new.tif",
            "sourceLayerId": "/data/scene.tif",
            "sourceName": "scene.tif",
            "sourcePreviewPath": "/data/results/new-source.png",
        },
    ]
    # 模拟旧 IPC：没有 sourcePreviewPath，若晚到会破坏来源对比。
    old_cards = [
        {
            "type": "result",
            "planId": "live-plan-1",
            "outputPath": "/data/results/new.tif",
            "sourceLayerId": "",
            "sourceName": "",
            "sourcePreviewPath": "",
        },
    ]

    # 新卡先以更大的写代数落盘。
    set_conversation_cards(task, conversation_id, new_cards, write_generation=2)

    # 旧 IPC 更晚拿到锁：代数更小，必须拒绝且不改盘。
    with pytest.raises(StaleCardWriteError):
        set_conversation_cards(task, conversation_id, old_cards, write_generation=1)
    # 同代数的重复写也不能盖掉已接受的卡。
    with pytest.raises(StaleCardWriteError):
        set_conversation_cards(task, conversation_id, old_cards, write_generation=2)

    reloaded = load_conversation(task, conversation_id)
    assert reloaded.cards == new_cards
    assert reloaded.cards[0]["sourcePreviewPath"] == "/data/results/new-source.png"

    # 更大的代数仍可正常覆盖；之后带回旧代数的写继续被拒绝。
    newest_cards = [
        {
            **new_cards[0],
            "outputPath": "/data/results/newest.tif",
            "sourcePreviewPath": "/data/results/newest-source.png",
        },
    ]
    set_conversation_cards(task, conversation_id, newest_cards, write_generation=3)
    assert load_conversation(task, conversation_id).cards == newest_cards
    with pytest.raises(StaleCardWriteError):
        set_conversation_cards(task, conversation_id, new_cards, write_generation=2)
    assert load_conversation(task, conversation_id).cards == newest_cards

    # 不传代数保持旧行为：总是写入，也不更新进程内最大序号。
    legacy_cards = [{"type": "plan", "id": "legacy"}]
    set_conversation_cards(task, conversation_id, legacy_cards)
    assert load_conversation(task, conversation_id).cards == legacy_cards
    with pytest.raises(StaleCardWriteError):
        set_conversation_cards(task, conversation_id, old_cards, write_generation=3)
    assert load_conversation(task, conversation_id).cards == legacy_cards


def test_delete_conversation_removes_file_and_index_entry(tmp_path: Path) -> None:
    """删除空对话与有内容对话都同时删 JSON 和 index.json。"""
    task = create_task(tmp_path, "删除对话", task_id="delete-conversation")
    empty = create_conversation(task, title="空对话")
    full = create_conversation(task, title="有内容")
    append_message(task, full.conversation_id, "user", "保留前半段")
    assert len(list_conversations(task)) == 2

    remaining = delete_conversation(task, empty.conversation_id)
    assert [item.conversation_id for item in remaining] == [full.conversation_id]
    assert not conversation_path(task, empty.conversation_id).exists()
    assert [item.conversation_id for item in list_conversations(task)] == [full.conversation_id]

    remaining = delete_conversation(task, full.conversation_id)
    assert remaining == []
    assert not conversation_path(task, full.conversation_id).exists()
    index = json.loads(
        (task.conversations_dir / "index.json").read_text(encoding="utf-8")
    )
    assert index == {"conversations": []}


def test_corrupt_card_entries_are_skipped(tmp_path: Path) -> None:
    """cards 里混入非字典条目时只跳过坏条目，不让整段会话失效。"""
    task = create_task(tmp_path, "损坏卡片", task_id="cards-corrupt")
    conversation = create_conversation(task, title="混入坏条目")
    path = conversation_path(task, conversation.conversation_id)
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["cards"] = [{"type": "plan", "id": "ok"}, "坏条目", 3]
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    reloaded = load_conversation(task, conversation.conversation_id)
    assert reloaded.cards == [{"type": "plan", "id": "ok"}]
