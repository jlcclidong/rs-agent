"""对话服务白名单、上下文与 mock OpenAI 兼容接口测试。

所有模型请求都发到本机临时 HTTP 服务；假密钥只存在于进程环境，
断言只检查存在性和历史内容，不打印密钥值。
"""

from __future__ import annotations

import json
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from rs_agent.agent import create_agent, tool_names
from rs_agent.desktop.chat_service import (
    CHAT_TOOL_NAMES,
    ChatNotConfigured,
    create_chat_agent,
    run_chat_turn,
)
from rs_agent.desktop.conversation_context import build_agent_context
from rs_agent.desktop.conversations import (
    create_conversation,
    load_conversation,
)
from rs_agent.desktop.tasks import create_task


class _MockOpenAIHandler(BaseHTTPRequestHandler):
    """最小 OpenAI Chat Completions 兼容响应。"""

    requests: list[dict] = []

    def do_POST(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
        length = int(self.headers.get("Content-Length", "0"))
        payload = json.loads(self.rfile.read(length).decode("utf-8"))
        type(self).requests.append({"path": self.path, "payload": payload})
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
    """指数计算工具不得进入对话白名单；正射等整景能力也不宣传。"""
    for name in ("compute_ndvi", "compute_ndwi", "compute_evi", "compute_savi"):
        assert name not in CHAT_TOOL_NAMES
    for name in (
        "orthorectify",
        "orthorectify_and_register",
        "match_reference_image",
        "refine_with_gcps",
    ):
        assert name not in CHAT_TOOL_NAMES
    registered = set(tool_names(create_agent()))
    assert set(CHAT_TOOL_NAMES) <= registered
    assert set(tool_names(create_chat_agent())) == set(CHAT_TOOL_NAMES)


def test_restricted_context_does_not_advertise_excluded_capabilities(tmp_path: Path) -> None:
    """受限 tool_names 会真正收窄上下文，而不是回落到全部注册工具。"""
    task = create_task(tmp_path, "白名单任务", task_id="chat-whitelist")
    context = build_agent_context(task, [], tool_names=CHAT_TOOL_NAMES)
    assert "compute_ndvi" not in context
    assert "orthorectify" not in context
    assert "正射、配准与大气校正" not in context
    assert "raster_stats" in context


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
    """@ 引用不属于当前任务的文件时直接拒绝。"""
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
