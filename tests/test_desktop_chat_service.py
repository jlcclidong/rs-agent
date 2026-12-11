"""对话服务白名单、上下文与 mock OpenAI 兼容接口测试。

所有模型请求都发到本机临时 HTTP 服务；假密钥只存在于进程环境，
断言只检查存在性和历史内容，不打印密钥值。
"""

from __future__ import annotations

import json
import os
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from rs_agent.agent import create_agent, tool_names
from rs_agent.desktop.chat_service import (
    CHAT_CAPABILITY_REPLY,
    CHAT_HRCFR_FORM_REPLY,
    CHAT_TOOL_NAMES,
    ChatNotConfigured,
    create_chat_agent,
    is_capability_question,
    is_hrcfr_request,
    model_identifier_for_request,
    proxy_environment,
    run_chat_turn,
    safe_error_message,
)
from rs_agent.desktop.chat_write_guard import is_index_compute_request
from rs_agent.desktop.conversation_context import build_agent_context
from rs_agent.desktop.conversations import (
    create_conversation,
    load_conversation,
)
from rs_agent.desktop.tasks import create_task, register_layer


class _MockOpenAIHandler(BaseHTTPRequestHandler):
    """最小 OpenAI Chat Completions 兼容响应。"""

    requests: list[dict] = []

    def do_POST(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
        length = int(self.headers.get("Content-Length", "0"))
        payload = json.loads(self.rfile.read(length).decode("utf-8"))
        type(self).requests.append({"path": self.path, "payload": payload})
        model = str(payload.get("model", ""))
        if ":" in model:
            # 模拟真实接口拒绝带提供方前缀的标识，钉住“带前缀失败、去前缀成功”。
            data = json.dumps(
                {
                    "error": {
                        "message": f"The model `{model}` does not exist",
                        "type": "invalid_request_error",
                        "code": "model_not_found",
                    }
                }
            ).encode("utf-8")
            self.send_response(404)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        body = {
            "id": "chatcmpl-mock",
            "object": "chat.completion",
            "created": 1,
            "model": payload.get("model", "mock-model"),
            "choices": [
                {
                    "index": 0,
                    "message": {
                        "role": "assistant",
                        "content": "收到。植被指数会先给方案卡，确认后再本地开算。",
                    },
                    "finish_reason": "stop",
                }
            ],
            "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
        }
        data = json.dumps(body).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, fmt: str, *args: object) -> None:
        # 不把请求内容写进测试日志。
        return


@pytest.fixture
def mock_openai(monkeypatch: pytest.MonkeyPatch):
    _MockOpenAIHandler.requests = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), _MockOpenAIHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]
    monkeypatch.setenv("MODEL", "mock-model")
    monkeypatch.setenv("OPENAI_BASE_URL", f"http://127.0.0.1:{port}/v1")
    monkeypatch.setenv("OPENAI_API_KEY", f"sk-test-{uuid.uuid4().hex}")
    monkeypatch.setenv("RSAGENT_USE_SYSTEM_PROXY", "0")
    monkeypatch.setenv("PYDANTIC_AI_NO_BANNER", "1")
    try:
        yield _MockOpenAIHandler
    finally:
        server.shutdown()
        server.server_close()


def test_chat_whitelist_excludes_index_and_scene_tools() -> None:
    """指数计算工具不得进入对话白名单；旧整景算法已从产品移除。"""
    for name in ("compute_ndvi", "compute_ndwi", "compute_evi", "compute_savi"):
        assert name not in CHAT_TOOL_NAMES
    registered = set(tool_names(create_agent()))
    for name in (
        "orthorectify",
        "match_reference_image",
        "run_sixs",
        "band_math",
        "raster_stats",
    ):
        assert name not in CHAT_TOOL_NAMES
        assert name not in registered
    assert set(CHAT_TOOL_NAMES) <= registered
    assert set(tool_names(create_chat_agent())) == set(CHAT_TOOL_NAMES)


def test_restricted_context_does_not_advertise_excluded_capabilities(tmp_path: Path) -> None:
    """受限 tool_names 会真正收窄上下文，而不是回落到全部注册工具。"""
    task = create_task(tmp_path, "白名单任务", task_id="chat-whitelist")
    context = build_agent_context(task, [], tool_names=CHAT_TOOL_NAMES)
    assert "compute_ndvi" not in context
    assert "orthorectify" not in context
    assert "正射、配准与大气校正" not in context
    assert "radiometric_calibration" in context


def test_mock_chat_is_sent_and_history_persisted(
    tmp_path: Path, mock_openai: type[_MockOpenAIHandler]
) -> None:
    """经 mock OpenAI 兼容接口真发，并把用户与助手消息写入磁盘历史。"""
    task = create_task(tmp_path, "对话任务", task_id="chat-task")
    conversation = create_conversation(task, title="第一段")

    result = run_chat_turn(
        task,
        conversation.conversation_id,
        "给我讲讲这里的植被情况",
        selected_paths=[],
    )

    assert result["reply"].startswith("收到。")
    assert len(mock_openai.requests) == 1
    request = mock_openai.requests[0]
    assert request["path"].endswith("/chat/completions")
    tool_names_in_request = {
        tool.get("function", {}).get("name")
        for tool in request["payload"].get("tools", [])
    }
    assert "compute_ndvi" not in tool_names_in_request
    assert "compute_evi" not in tool_names_in_request

    reloaded = load_conversation(task, conversation.conversation_id)
    assert [message.role for message in reloaded.messages] == ["user", "assistant"]
    assert reloaded.messages[0].content == "给我讲讲这里的植被情况"
    assert reloaded.messages[1].content == result["reply"]
    stored = (
        task.conversations_dir / f"{conversation.conversation_id}.json"
    ).read_text(encoding="utf-8")
    assert "sk-test-" not in stored


def test_hrcfr_is_not_treated_as_index_or_sent_to_model(
    tmp_path: Path, mock_openai: type[_MockOpenAIHandler]
) -> None:
    """高分耕地提取走专用说明，不能调用模型或掉进指数计算。"""
    assert is_hrcfr_request("高分耕地提取")
    assert is_hrcfr_request("提取耕地，看看植被情况")
    assert not is_hrcfr_request("看看植被情况")
    assert not is_index_compute_request("算 HRCFR，用 NDVI"), "HRCFR 不能被指数规则拦截"
    assert is_index_compute_request("算 NDVI")

    task = create_task(tmp_path, "高分耕地任务", task_id="chat-hrcfr")
    conversation = create_conversation(task, title="高分耕地对话")

    def fail_agent(_name: object) -> object:
        raise AssertionError("高分耕地提取不应构造或调用模型")

    result = run_chat_turn(
        task,
        conversation.conversation_id,
        "提取耕地，看看植被情况",
        agent_factory=fail_agent,
    )

    assert result["reply"] == CHAT_HRCFR_FORM_REPLY
    assert "高分耕地提取" in result["reply"]
    assert "指数" in result["reply"]
    assert mock_openai.requests == [], "高分耕地提取不能发起模型请求"
    reloaded = load_conversation(task, conversation.conversation_id)
    assert [message.role for message in reloaded.messages] == ["user", "assistant"]
    assert reloaded.messages[1].content == CHAT_HRCFR_FORM_REPLY


def test_capability_question_returns_fixed_reply_without_model(
    tmp_path: Path, mock_openai: type[_MockOpenAIHandler]
) -> None:
    """整句能力/身份问题走固定说明，不构造模型，也不发网络请求。"""
    for text in (
        "你能做什么",
        "你能做什么？",
        "这个工作台主要能做什么",
        "都有哪些功能",
        "你会什么",
        "能帮我做什么",
        "你是谁",
        "你叫什么名字",
        "介绍一下你自己",
        "你能介绍一下你自己吗",
    ):
        assert is_capability_question(text), text
    for text in (
        "你能做什么指数分析",
        "这景影像能做什么处理",
        "NDVI 是什么",
        "算 NDVI",
        "看看植被情况",
        "你好",
    ):
        assert not is_capability_question(text), text

    task = create_task(tmp_path, "能力说明任务", task_id="chat-capability")
    conversation = create_conversation(task, title="能力说明对话")

    def fail_agent(_name: object) -> object:
        raise AssertionError("能力/身份问题不应构造或调用模型")

    result = run_chat_turn(
        task,
        conversation.conversation_id,
        "你能做什么",
        agent_factory=fail_agent,
    )

    assert result["reply"] == CHAT_CAPABILITY_REPLY
    assert "四类事" in result["reply"]
    assert "IndexService" not in result["reply"]
    assert mock_openai.requests == [], "固定能力说明不能发起模型请求"
    reloaded = load_conversation(task, conversation.conversation_id)
    assert [message.role for message in reloaded.messages] == ["user", "assistant"]
    assert reloaded.messages[1].content == CHAT_CAPABILITY_REPLY


def test_model_provider_prefix_is_stripped_before_mock_request(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    mock_openai: type[_MockOpenAIHandler],
) -> None:
    """带 openai-chat: 前缀时请求体只发去掉前缀的标识。"""
    monkeypatch.setenv("MODEL", "openai-chat:mock-model")
    task = create_task(tmp_path, "前缀任务", task_id="chat-prefix")
    conversation = create_conversation(task, title="前缀对话")

    result = run_chat_turn(task, conversation.conversation_id, "请确认前缀已剥离")

    assert result["reply"].startswith("收到。")
    assert len(mock_openai.requests) == 1
    assert mock_openai.requests[0]["payload"]["model"] == "mock-model"


def test_model_identifier_helper_only_strips_leading_scheme() -> None:
    """只去掉开头一段 scheme:，不误伤模型名中间的冒号。"""
    assert model_identifier_for_request("openai-chat:deepseek-chat") == "deepseek-chat"
    assert model_identifier_for_request("openai:gpt-4.1") == "gpt-4.1"
    assert model_identifier_for_request("deepseek-chat") == "deepseek-chat"
    assert model_identifier_for_request("ollama:llama3:8b") == "llama3:8b"


def test_system_proxy_is_normalized_only_when_environment_has_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """开关打开时，请求期间能看到规范化代理；没有变量时上下文不假启用。"""
    seen: list[dict[str, str]] = []

    class FakeResult:
        output = "完成"

    class FakeAgent:
        def run_sync(self, prompt: str, **kwargs: object) -> FakeResult:
            seen.append(dict(os.environ))
            return FakeResult()

    monkeypatch.setenv("RSAGENT_USE_SYSTEM_PROXY", "1")
    monkeypatch.setenv("ALL_PROXY", "socks://127.0.0.1:7890/")
    task = create_task(tmp_path, "代理任务", task_id="chat-proxy")
    conversation = create_conversation(task)

    run_chat_turn(
        task,
        conversation.conversation_id,
        "代理测试",
        agent_factory=lambda _name: FakeAgent(),
    )

    assert seen
    assert seen[0]["ALL_PROXY"] == "http://127.0.0.1:7890/"

    empty_env: dict[str, str] = {}
    with proxy_environment(empty_env, enabled=True) as active:
        assert active is False
        assert not any(name in empty_env for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"))


def test_unsupported_model_error_is_actionable_and_redacted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """404/UnsupportedModel 给出可行动中文，且不回显假密钥。"""
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-secret-value")
    message = safe_error_message(
        RuntimeError(
            "UnsupportedModel: status_code: 404, model_name: openai-chat:missing, "
            "body: {'error': {'message': 'The model does not exist'}} "
            "api_key=sk-test-secret-value"
        )
    )
    assert "前缀" in message
    assert "openai-chat" in message
    assert "sk-test-secret-value" not in message
    assert "UnsupportedModel" not in message


def test_chat_without_model_never_calls_network(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """没有 MODEL 时在发起请求前明确停问。"""
    monkeypatch.delenv("MODEL", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    task = create_task(tmp_path, "无模型任务", task_id="chat-no-model")
    conversation = create_conversation(task)

    with pytest.raises(ChatNotConfigured):
        run_chat_turn(task, conversation.conversation_id, "你好")


def test_selected_paths_must_belong_to_current_task(tmp_path: Path) -> None:
    """未登记到当前任务的外部文件仍直接拒绝。"""
    task = create_task(tmp_path / "workspace", "任务", task_id="chat-path")
    conversation = create_conversation(task)
    outside = tmp_path / "outside.tif"
    outside.write_bytes(b"not a raster")

    with pytest.raises(ValueError):
        run_chat_turn(
            task,
            conversation.conversation_id,
            "看看这个",
            selected_paths=[str(outside)],
            agent_factory=lambda _name: object(),
        )


def test_registered_external_selected_paths_are_allowed(
    tmp_path: Path, mock_openai: type[_MockOpenAIHandler]
) -> None:
    """已登记进 layers.json 的外部路径可被 @ 选中并经 run_chat_turn 发给模型。"""
    task = create_task(tmp_path / "workspace", "外部登记任务", task_id="chat-external")
    conversation = create_conversation(task)
    outside = tmp_path / "outside.tif"
    outside.write_bytes(b"not a raster but a real file")
    register_layer(task, outside)

    result = run_chat_turn(
        task,
        conversation.conversation_id,
        "请说明这个 @ 文件",
        selected_paths=[str(outside)],
    )

    assert result["reply"].startswith("收到。")
    # 第一轮回复一次，另外用第一句用户话生成一次标题。
    assert len(mock_openai.requests) == 2
    main_requests = [
        request for request in mock_openai.requests
        if request["payload"].get("tools")
    ]
    title_requests = [
        request for request in mock_openai.requests
        if not request["payload"].get("tools")
    ]
    assert len(main_requests) == 1
    assert len(title_requests) == 1
    assert "生成对话标题" in title_requests[0]["payload"]["messages"][-1]["content"]
    # 外部路径应进入上下文，而不是在归属校验处被拒绝。
    prompt_text = json.dumps(main_requests[0]["payload"], ensure_ascii=False)
    assert str(outside.resolve()) in prompt_text

    reloaded = load_conversation(task, conversation.conversation_id)
    assert [message.role for message in reloaded.messages] == ["user", "assistant"]
    assert reloaded.title != "对话 1"


def test_unregistered_external_selected_path_is_rejected_even_if_file_exists(
    tmp_path: Path,
) -> None:
    """文件真实存在但未登记时，外部路径仍然拒绝，不因存在性放宽归属。"""
    task = create_task(tmp_path / "workspace", "未登记任务", task_id="chat-unregistered")
    conversation = create_conversation(task)
    outside = tmp_path / "exists-but-unregistered.tif"
    outside.write_bytes(b"real file")

    with pytest.raises(ValueError, match="不属于当前任务"):
        run_chat_turn(
            task,
            conversation.conversation_id,
            "看看这个",
            selected_paths=[str(outside)],
            agent_factory=lambda _name: object(),
        )
