"""对话写工具沙箱：覆盖输入、写到任务外与合法输出。

所有夹具影像都在 ``tmp_path`` 里现场生成；不触碰用户任务目录。
"""

from __future__ import annotations

import hashlib
import inspect
import os
from pathlib import Path

import numpy as np
import pytest
from pydantic_ai import ToolFailed
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart, ToolReturnPart
from pydantic_ai.models.function import FunctionModel

from rs_agent.agent import WRAPPED_TOOLS, tool_names
from rs_agent.desktop import chat_service
from rs_agent.desktop.chat_service import CHAT_TOOL_NAMES, create_chat_agent, run_chat_turn
from rs_agent.desktop.chat_write_guard import (
    CHAT_INDEX_PLAN_CARD_REPLY,
    WRITE_TOOL_INPUTS,
    ChatWriteRejected,
    is_index_compute_request,
    sandbox_chat_tools,
    validate_chat_write_path,
)
from rs_agent.desktop.conversations import create_conversation
from rs_agent.desktop.tasks import create_task
from tests.raster_factory import write_tif

_WRAPPED_BY_NAME = {tool.__name__: tool for tool in WRAPPED_TOOLS}


def _make_source(path: Path) -> Path:
    """写一幅两波段小影像，用于波段运算。"""
    array = np.array(
        [
            [[10, 20], [30, 40]],
            [[50, 60], [70, 80]],
        ],
        dtype=np.uint16,
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    write_tif(path, array)
    return path


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _function_model(tool_name: str, arguments: dict, seen: list) -> FunctionModel:
    """第一次请求发起指定工具调用；拿到工具结果后结束。"""

    def respond(messages, _info):
        tool_returns = [
            part
            for message in messages
            for part in getattr(message, "parts", ())
            if isinstance(part, ToolReturnPart)
        ]
        if tool_returns:
            seen.append(tool_returns[-1].content)
            return ModelResponse(parts=[TextPart("已处理")])
        return ModelResponse(parts=[ToolCallPart(tool_name, arguments)])

    return FunctionModel(respond, model_name="guard-test")


def _run_with_model(
    monkeypatch: pytest.MonkeyPatch,
    task,
    message: str,
    model: FunctionModel,
):
    monkeypatch.setattr(chat_service, "_build_model", lambda _name=None: model)
    conversation = create_conversation(task)
    return run_chat_turn(
        task,
        conversation.conversation_id,
        message,
        model_name="guard-test",
    )


def test_write_tool_mapping_matches_real_signatures() -> None:
    """所有被沙箱管理的工具都有真实 output_path 和声明的输入参数。"""
    for name, input_names in WRITE_TOOL_INPUTS.items():
        assert name in CHAT_TOOL_NAMES
        tool = _WRAPPED_BY_NAME[name]
        parameters = inspect.signature(tool).parameters
        assert "output_path" in parameters
        for input_name in input_names:
            assert input_name in parameters


def test_validate_rejects_input_and_outside_paths(tmp_path: Path) -> None:
    """校验函数直接拒绝覆盖输入、任务外路径和同一 inode 的写法。"""
    task = create_task(tmp_path / "workspace", "校验任务", task_id="guard-validate")
    source = _make_source(task.input_dir / "scene.tif")
    outside = tmp_path / "outside.tif"

    with pytest.raises(ChatWriteRejected, match="禁止覆盖输入"):
        validate_chat_write_path(task, source, [source])
    with pytest.raises(ChatWriteRejected, match="results"):
        validate_chat_write_path(task, outside, [source])
    with pytest.raises(ChatWriteRejected, match="input"):
        validate_chat_write_path(task, task.input_dir / "copy.tif", [source])

    hardlink = task.results_dir / "alias.tif"
    os.link(source, hardlink)
    with pytest.raises(ChatWriteRejected, match="禁止覆盖输入"):
        validate_chat_write_path(task, hardlink, [source])


def test_chat_band_math_rejects_writing_back_to_source(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """模型经真实 run_chat_turn 要求覆盖源文件时必须被拒绝，源文件不变。"""
    task = create_task(tmp_path / "workspace", "覆盖任务", task_id="guard-overwrite")
    source = _make_source(task.input_dir / "scene.tif")
    before_hash = _sha256(source)
    before_size = source.stat().st_size
    before_input = sorted(path.name for path in task.input_dir.iterdir())

    seen: list = []
    model = _function_model(
        "band_math",
        {
            "image_path": str(source),
            "expression": "B2-B1",
            "output_path": str(source),
        },
        seen,
    )
    result = _run_with_model(
        monkeypatch,
        task,
        "用波段运算把结果写回原文件",
        model,
    )

    assert result["reply"] == "已处理"
    assert seen and "禁止覆盖输入" in str(seen[-1])
    assert _sha256(source) == before_hash
    assert source.stat().st_size == before_size
    assert sorted(path.name for path in task.input_dir.iterdir()) == before_input
    assert not list(task.results_dir.iterdir())


def test_chat_band_math_rejects_output_outside_task(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """输出指向任务外的另一份源文件时拒绝，任务外文件哈希不变。"""
    task = create_task(tmp_path / "workspace", "任务外任务", task_id="guard-outside")
    source = _make_source(task.input_dir / "scene.tif")
    outside = _make_source(tmp_path / "outside" / "source.tif")
    outside_hash = _sha256(outside)

    seen: list = []
    model = _function_model(
        "band_math",
        {
            "image_path": str(source),
            "expression": "B2-B1",
            "output_path": str(outside),
        },
        seen,
    )
    _run_with_model(monkeypatch, task, "把波段运算结果写出去", model)

    assert seen and "results" in str(seen[-1])
    assert _sha256(outside) == outside_hash
    assert not list(task.results_dir.iterdir())


def test_chat_band_math_allows_output_in_task_results(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """输出落到当前任务 results/ 的新文件时仍可用，源文件不变。"""
    task = create_task(tmp_path / "workspace", "合法任务", task_id="guard-results")
    source = _make_source(task.input_dir / "scene.tif")
    source_hash = _sha256(source)
    destination = task.results_dir / "band_math_result.tif"

    seen: list = []
    model = _function_model(
        "band_math",
        {
            "image_path": str(source),
            "expression": "B2-B1",
            "output_path": str(destination),
        },
        seen,
    )
    result = _run_with_model(monkeypatch, task, "做一次波段运算", model)

    assert result["reply"] == "已处理"
    assert destination.is_file()
    assert seen and not str(seen[-1]).startswith("输出必须")
    assert _sha256(source) == source_hash


def test_index_request_does_not_reach_write_tools(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """「算 NDVI」在对话层被拦下，不造智能体、不调用写工具、不写盘。"""
    task = create_task(tmp_path / "workspace", "指数任务", task_id="guard-index")
    _make_source(task.input_dir / "scene.tif")
    built: list[object] = []

    def forbidden_build(_name=None):
        built.append(object())
        raise AssertionError("指数句子不应构造模型或调用写工具")

    monkeypatch.setattr(chat_service, "_build_model", forbidden_build)
    conversation = create_conversation(task)

    result = run_chat_turn(
        task,
        conversation.conversation_id,
        "帮我算一下 NDVI",
        model_name="guard-test",
    )

    assert result["reply"] == CHAT_INDEX_PLAN_CARD_REPLY
    assert "方案卡" in result["reply"]
    assert built == []
    assert not list(task.results_dir.iterdir())


def test_index_detection_only_matches_compute_requests() -> None:
    """指数探测只拦计算动作，不误伤名词解释和普通波段运算。"""
    for text in (
        "算 NDVI",
        "帮我计算一下 NDWI",
        "生成 EVI",
        "算指数",
        "求 SAVI",
        "算归一化植被指数",
    ):
        assert is_index_compute_request(text) is True
    for text in (
        "NDVI 是什么",
        "给我讲讲 NDVI 和 NDWI 的区别",
        "用波段运算把结果写回原文件",
        "看看这里的植被",
    ):
        assert is_index_compute_request(text) is False


def test_create_chat_agent_with_task_keeps_whitelist_names(tmp_path: Path) -> None:
    """带任务构造时工具名不变，沙箱不会把工具改名或增删。"""
    task = create_task(tmp_path / "workspace", "智能体任务", task_id="guard-agent")
    assert set(tool_names(create_chat_agent(task=task))) == set(CHAT_TOOL_NAMES)


def test_sandbox_wraps_every_write_tool(tmp_path: Path) -> None:
    """白名单里的每个栅格写工具都会经过沙箱，只读工具保持原样。"""
    task = create_task(tmp_path / "workspace", "包装任务", task_id="guard-wrap")
    source = _make_source(task.input_dir / "scene.tif")
    sandboxed = {tool.__name__: tool for tool in sandbox_chat_tools(task)}

    for name in WRITE_TOOL_INPUTS:
        tool = sandboxed[name]
        with pytest.raises(ToolFailed, match="禁止覆盖输入"):
            tool(**{"output_path": str(source), **{arg: str(source) for arg in WRITE_TOOL_INPUTS[name]}})

    assert sandboxed["raster_stats"].__name__ == "raster_stats"
    assert sandboxed["raster_stats"] is _WRAPPED_BY_NAME["raster_stats"]
