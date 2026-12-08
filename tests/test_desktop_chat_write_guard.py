"""对话写工具沙箱：覆盖输入、写到任务外与合法输出。

所有夹具影像都在 ``tmp_path`` 里现场生成；不触碰用户任务目录。
"""

from __future__ import annotations

import hashlib
import inspect
import json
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
    WRITE_TOOL_OUTPUTS,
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


def _output_names(tool_name: str) -> tuple[str, ...]:
    """按沙箱映射取某个写工具的输出参数名，缺省与包装逻辑保持一致。"""
    return WRITE_TOOL_OUTPUTS.get(tool_name, ("output_path",))


def _write_json(path: Path, payload) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _write_mlc_samples(path: Path) -> Path:
    """两个类别、每类两个样本的轻量 MLC 训练样本。"""
    return _write_json(
        path,
        [
            {"class_id": 1, "features": [1.0, 1.0]},
            {"class_id": 1, "features": [1.2, 1.1]},
            {"class_id": 2, "features": [5.0, 5.0]},
            {"class_id": 2, "features": [5.2, 4.9]},
        ],
    )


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
    """所有被沙箱管理的工具都有真实的输入参数和声明的输出参数。"""
    for name, input_names in WRITE_TOOL_INPUTS.items():
        assert name in CHAT_TOOL_NAMES
        tool = _WRAPPED_BY_NAME[name]
        parameters = inspect.signature(tool).parameters
        for input_name in input_names:
            assert input_name in parameters
        for output_name in _output_names(name):
            assert output_name in parameters
    # 只声明输出、没有声明输入的工具不应该出现。
    assert set(WRITE_TOOL_OUTPUTS) <= set(WRITE_TOOL_INPUTS)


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
    """白名单里的每个写工具、每个输出参数都会经过沙箱，只读工具保持原样。"""
    task = create_task(tmp_path / "workspace", "包装任务", task_id="guard-wrap")
    source = _make_source(task.input_dir / "scene.tif")
    sandboxed = {tool.__name__: tool for tool in sandbox_chat_tools(task)}

    for name in WRITE_TOOL_INPUTS:
        tool = sandboxed[name]
        # 按各工具真实的输出参数名逐个构造“把输出写回输入”的调用，
        # 不能假设所有写工具都叫 output_path。
        for output_name in _output_names(name):
            kwargs = {arg: str(source) for arg in WRITE_TOOL_INPUTS[name]}
            kwargs[output_name] = str(source)
            with pytest.raises(ToolFailed, match="禁止覆盖输入"):
                tool(**kwargs)

    assert sandboxed["raster_stats"].__name__ == "raster_stats"
    assert sandboxed["raster_stats"] is _WRAPPED_BY_NAME["raster_stats"]


def test_sandbox_mlc_train_guards_json_output(tmp_path: Path) -> None:
    """mlc_train 写签名 JSON 时同样受沙箱约束，合法 results/ 输出仍可用。"""
    task = create_task(tmp_path / "workspace", "MLC 训练任务", task_id="guard-mlc")
    samples = _write_mlc_samples(task.input_dir / "samples.json")
    samples_hash = _sha256(samples)
    sandboxed = {tool.__name__: tool for tool in sandbox_chat_tools(task)}
    tool = sandboxed["mlc_train"]

    # 写回样本文件本身：拒绝，且样本内容不变。
    with pytest.raises(ToolFailed, match="禁止覆盖输入"):
        tool(samples_path=str(samples), signatures_path=str(samples))
    assert _sha256(samples) == samples_hash

    # 写到任务外：拒绝，目标不产生。
    outside = tmp_path / "outside" / "signatures.json"
    with pytest.raises(ToolFailed, match="results"):
        tool(samples_path=str(samples), signatures_path=str(outside))
    assert not outside.exists()

    # 写到当前任务 input/：拒绝，不产生新文件。
    in_input = task.input_dir / "signatures.json"
    with pytest.raises(ToolFailed, match="input"):
        tool(samples_path=str(samples), signatures_path=str(in_input))
    assert not in_input.exists()

    # 写到当前任务 results/：允许，签名 JSON 正常生成。
    destination = task.results_dir / "signatures.json"
    result = tool(samples_path=str(samples), signatures_path=str(destination))
    assert Path(result) == destination
    payload = json.loads(destination.read_text(encoding="utf-8"))
    assert {item["class_id"] for item in payload} == {1, 2}
    assert _sha256(samples) == samples_hash


def test_sandbox_svm_standardize_guards_output(tmp_path: Path) -> None:
    """svm_standardize 的输出既拒绝写回输入，也允许写到 results/。"""
    task = create_task(tmp_path / "workspace", "标准化任务", task_id="guard-std")
    samples = _write_json(task.input_dir / "samples.json", {"rows": [[1.0, 2.0], [3.0, 4.0]]})
    samples_hash = _sha256(samples)
    sandboxed = {tool.__name__: tool for tool in sandbox_chat_tools(task)}
    tool = sandboxed["svm_standardize"]

    with pytest.raises(ToolFailed, match="禁止覆盖输入"):
        tool(samples_path=str(samples), output_path=str(samples))
    outside = tmp_path / "outside" / "scaler.json"
    with pytest.raises(ToolFailed, match="results"):
        tool(samples_path=str(samples), output_path=str(outside))
    assert not outside.exists()

    destination = task.results_dir / "scaler.json"
    result = tool(samples_path=str(samples), output_path=str(destination))
    assert Path(result) == destination
    payload = json.loads(destination.read_text(encoding="utf-8"))
    assert payload["mean"] == [2.0, 3.0]
    assert _sha256(samples) == samples_hash


def test_sandbox_svm_train_guards_model_and_standardization(tmp_path: Path) -> None:
    """svm_train 的 model_path 和 standardization_path 都会被校验。"""
    task = create_task(tmp_path / "workspace", "SVM 训练任务", task_id="guard-svm")
    samples = _write_json(
        task.input_dir / "samples.json",
        {"rows": [[1.0, 1.0], [2.0, 2.0], [1.0, 2.0], [2.0, 1.0]], "labels": [1, 2, 1, 2]},
    )
    samples_hash = _sha256(samples)
    sandboxed = {tool.__name__: tool for tool in sandbox_chat_tools(task)}
    tool = sandboxed["svm_train"]

    outside_model = tmp_path / "outside" / "model.xml"
    with pytest.raises(ToolFailed, match="results"):
        tool(samples_path=str(samples), model_path=str(outside_model), standardize=False)
    assert not outside_model.exists()

    with pytest.raises(ToolFailed, match="禁止覆盖输入"):
        tool(samples_path=str(samples), model_path=str(samples), standardize=False)
    assert _sha256(samples) == samples_hash

    # model_path 合法但 standardization_path 指向任务外时，仍在训练前拒绝。
    model_in_results = task.results_dir / "model.xml"
    outside_std = tmp_path / "outside" / "standardization.json"
    with pytest.raises(ToolFailed, match="results"):
        tool(
            samples_path=str(samples),
            model_path=str(model_in_results),
            standardization_path=str(outside_std),
        )
    assert not model_in_results.exists()
    assert not outside_std.exists()


@pytest.mark.parametrize("blank", ["", "   ", "\t"])
def test_sandbox_band_math_rejects_blank_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, blank: str
) -> None:
    """band_math 的空白 output_path 不能跳过校验，也不得落到进程 cwd。"""
    task = create_task(tmp_path / "workspace", "空白波段任务", task_id="guard-blank-band")
    source = _make_source(task.input_dir / "scene.tif")
    source_hash = _sha256(source)
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    monkeypatch.chdir(cwd)
    sandboxed = {tool.__name__: tool for tool in sandbox_chat_tools(task)}

    with pytest.raises(ToolFailed, match="输出路径不能为空"):
        sandboxed["band_math"](
            image_path=str(source),
            expression="B2-B1",
            output_path=blank,
        )

    assert _sha256(source) == source_hash
    assert not list(task.results_dir.iterdir())
    assert not list(cwd.iterdir())


@pytest.mark.parametrize(
    "pad",
    [
        lambda path: "   " + path,
        lambda path: path + "  ",
        lambda path: " \t" + path + "  ",
    ],
    ids=["leading", "trailing", "both"],
)
def test_sandbox_band_math_writes_normalized_output_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pad
) -> None:
    """输出路径首尾空白会被 strip，校验和写出都落在同一个规范化 results 路径。"""
    task = create_task(tmp_path / "workspace", "空白路径任务", task_id="guard-padded-band")
    source = _make_source(task.input_dir / "scene.tif")
    source_hash = _sha256(source)
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    monkeypatch.chdir(cwd)
    sandboxed = {tool.__name__: tool for tool in sandbox_chat_tools(task)}
    destination = task.results_dir / "padded.tif"

    result = sandboxed["band_math"](
        image_path=str(source),
        expression="B2-B1",
        output_path=pad(str(destination)),
    )

    # 工具收到的必须是写回绑定参数后的规范化绝对路径，文件落在任务 results/。
    assert Path(result) == destination
    assert Path(result).is_absolute()
    assert destination.is_file()
    assert sorted(path.name for path in task.results_dir.iterdir()) == ["padded.tif"]
    # cwd 里不能出现“   /abs/path”这类带前导空白的畸形相对路径。
    assert not list(cwd.iterdir())
    assert _sha256(source) == source_hash


@pytest.mark.parametrize(
    "pad",
    [
        lambda path: "   " + path,
        lambda path: path + "  ",
        lambda path: " \t" + path + "  ",
    ],
    ids=["leading", "trailing", "both"],
)
def test_sandbox_band_math_rejects_padded_outside_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pad
) -> None:
    """带空白的任务外输出在 strip 后仍被拒绝，不写畸形路径也不写任务外文件。"""
    task = create_task(tmp_path / "workspace", "空白任务外任务", task_id="guard-padded-outside")
    source = _make_source(task.input_dir / "scene.tif")
    source_hash = _sha256(source)
    outside = tmp_path / "outside" / "padded.tif"
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    monkeypatch.chdir(cwd)
    sandboxed = {tool.__name__: tool for tool in sandbox_chat_tools(task)}

    with pytest.raises(ToolFailed, match="results"):
        sandboxed["band_math"](
            image_path=str(source),
            expression="B2-B1",
            output_path=pad(str(outside)),
        )

    assert not outside.exists()
    assert not list(cwd.iterdir())
    assert not list(task.results_dir.iterdir())
    assert _sha256(source) == source_hash


@pytest.mark.parametrize("blank", ["", "   ", "\t"])
def test_sandbox_mlc_train_rejects_blank_signatures(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, blank: str
) -> None:
    """mlc_train 的空白 signatures_path 直接拒绝，不写 JSON、不落 cwd。"""
    task = create_task(tmp_path / "workspace", "空白签名任务", task_id="guard-blank-mlc")
    samples = _write_mlc_samples(task.input_dir / "samples.json")
    samples_hash = _sha256(samples)
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    monkeypatch.chdir(cwd)
    sandboxed = {tool.__name__: tool for tool in sandbox_chat_tools(task)}

    with pytest.raises(ToolFailed, match="输出路径不能为空"):
        sandboxed["mlc_train"](samples_path=str(samples), signatures_path=blank)

    assert _sha256(samples) == samples_hash
    assert not list(task.results_dir.iterdir())
    assert not list(cwd.iterdir())


def _write_svm_samples(path: Path) -> Path:
    """两个类别、每类两个样本的轻量 SVM 训练样本。"""
    return _write_json(
        path,
        {"rows": [[1.0, 1.0], [2.0, 2.0], [1.0, 2.0], [2.0, 1.0]], "labels": [1, 2, 1, 2]},
    )


@pytest.mark.parametrize("blank", ["", "   ", "\t"])
def test_sandbox_svm_train_rejects_blank_model_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, blank: str
) -> None:
    """svm_train 的空白 model_path 直接拒绝，不训练、不写模型、不落 cwd。"""
    task = create_task(tmp_path / "workspace", "空白模型任务", task_id="guard-blank-svm")
    samples = _write_svm_samples(task.input_dir / "samples.json")
    samples_hash = _sha256(samples)
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    monkeypatch.chdir(cwd)
    sandboxed = {tool.__name__: tool for tool in sandbox_chat_tools(task)}

    with pytest.raises(ToolFailed, match="输出路径不能为空"):
        sandboxed["svm_train"](
            samples_path=str(samples),
            model_path=blank,
            standardize=False,
        )

    assert _sha256(samples) == samples_hash
    assert not list(task.results_dir.iterdir())
    assert not list(cwd.iterdir())


def test_sandbox_svm_train_rejects_blank_standardization_with_valid_model(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """model_path 合法但 standardization_path 为空白时仍拒绝，且不产生任何文件。"""
    task = create_task(tmp_path / "workspace", "半空白 SVM 任务", task_id="guard-half-svm")
    samples = _write_svm_samples(task.input_dir / "samples.json")
    samples_hash = _sha256(samples)
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    monkeypatch.chdir(cwd)
    sandboxed = {tool.__name__: tool for tool in sandbox_chat_tools(task)}
    model_in_results = task.results_dir / "model.xml"

    with pytest.raises(ToolFailed, match="输出路径不能为空"):
        sandboxed["svm_train"](
            samples_path=str(samples),
            model_path=str(model_in_results),
            standardization_path="   ",
        )

    assert not model_in_results.exists()
    assert not (task.results_dir / "standardization.json").exists()
    assert _sha256(samples) == samples_hash
    assert not list(task.results_dir.iterdir())
    assert not list(cwd.iterdir())


def test_sandbox_svm_train_rejects_blank_model_with_valid_standardization(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """反向半空白：model_path 为空白、standardization_path 合法时同样拒绝。"""
    task = create_task(tmp_path / "workspace", "反向半空白 SVM", task_id="guard-half-svm-rev")
    samples = _write_svm_samples(task.input_dir / "samples.json")
    samples_hash = _sha256(samples)
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    monkeypatch.chdir(cwd)
    sandboxed = {tool.__name__: tool for tool in sandbox_chat_tools(task)}
    std_in_results = task.results_dir / "standardization.json"

    with pytest.raises(ToolFailed, match="输出路径不能为空"):
        sandboxed["svm_train"](
            samples_path=str(samples),
            model_path="\t",
            standardization_path=str(std_in_results),
        )

    assert not std_in_results.exists()
    assert _sha256(samples) == samples_hash
    assert not list(task.results_dir.iterdir())
    assert not list(cwd.iterdir())


def test_chat_svm_standardize_rejects_output_outside_task(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """模型经 run_chat_turn 要求把标准化 JSON 写到任务外时必须被拒绝。"""
    task = create_task(tmp_path / "workspace", "任务外标准化", task_id="guard-chat-std")
    samples = _write_json(task.input_dir / "samples.json", {"rows": [[1.0, 2.0], [3.0, 4.0]]})
    outside = _write_json(tmp_path / "outside" / "scaler.json", {"mean": [0.0], "stdev": [1.0]})
    outside_hash = _sha256(outside)

    seen: list = []
    model = _function_model(
        "svm_standardize",
        {
            "samples_path": str(samples),
            "output_path": str(outside),
        },
        seen,
    )
    result = _run_with_model(monkeypatch, task, "计算样本的标准化参数", model)

    assert result["reply"] == "已处理"
    assert seen and "results" in str(seen[-1])
    assert _sha256(outside) == outside_hash
    assert not list(task.results_dir.iterdir())
