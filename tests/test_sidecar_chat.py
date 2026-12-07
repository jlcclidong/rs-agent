"""sidecar ``POST /agent/chat`` 的端到端测试。

本机 mock OpenAI 兼容接口只监听 127.0.0.1；sidecar 用临时工作区落盘任务和
对话。假密钥仅存在于子进程环境，不在断言或日志中输出。
"""

from __future__ import annotations

import json
import os
import select
import subprocess
import sys
import threading
import time
import urllib.request
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

SERVER = Path(__file__).resolve().parents[1] / "desktop-shell" / "sidecar" / "server.py"


class _MockHandler(BaseHTTPRequestHandler):
    requests: list[dict[str, Any]] = []

    def do_POST(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler API
        length = int(self.headers.get("Content-Length", "0"))
        payload = json.loads(self.rfile.read(length).decode("utf-8"))
        type(self).requests.append(payload)
        model = str(payload.get("model", ""))
        if ":" in model:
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
            "id": "chatcmpl-sidecar",
            "object": "chat.completion",
            "created": 1,
            "model": payload.get("model", "mock-model"),
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": "sidecar mock 回复"},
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
        return


def _read_listening(proc: subprocess.Popen[bytes], timeout: float = 12.0) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise AssertionError("sidecar 启动超时，未打印 listening 握手")
        ready, _, _ = select.select([proc.stdout], [], [], remaining)
        if not ready:
            if proc.poll() is not None:
                raise AssertionError(f"sidecar 提前退出：{proc.returncode}")
            continue
        line = proc.stdout.readline()
        if not line:
            raise AssertionError(f"sidecar 提前关闭 stdout：{proc.returncode}")
        message = json.loads(line.decode("utf-8"))
        if message.get("event") == "listening":
            return message


def _request(port: int, path: str, payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}",
        data=data,
        method="POST",
        headers={
            "Accept": "application/json",
            "Content-Type": "application/json; charset=utf-8",
        },
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        return response.status, json.loads(response.read().decode("utf-8"))


def test_sidecar_agent_chat_sends_and_writes_history(tmp_path: Path) -> None:
    """sidecar 收到 /agent/chat 后真发 mock 接口并返回可回读的历史。"""
    _MockHandler.requests = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), _MockHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]
    workspace = tmp_path / "workspace"
    env = {
        **os.environ,
        "PYTHONUNBUFFERED": "1",
        "PYDANTIC_AI_NO_BANNER": "1",
        "MODEL": "openai-chat:mock-model",
        "OPENAI_BASE_URL": f"http://127.0.0.1:{port}/v1",
        "OPENAI_API_KEY": f"sk-test-{uuid.uuid4().hex}",
        "RSAGENT_USE_SYSTEM_PROXY": "0",
        "RS_AGENT_WORKSPACE_ROOT": str(workspace),
    }
    proc = subprocess.Popen(
        [sys.executable, str(SERVER), "--host", "127.0.0.1", "--port", "0"],
        cwd=str(tmp_path),
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        env=env,
    )
    try:
        listening = _read_listening(proc)
        _, created = _request(
            listening["port"],
            "/task/create",
            {"workspace_root": str(workspace), "name": "对话任务"},
        )
        task = created["task"]
        _, conversation = _request(
            listening["port"],
            "/conversation/create",
            {"task_root": task["root"], "title": "第一段"},
        )
        conversation_id = conversation["conversation"]["conversation_id"]

        status, chat = _request(
            listening["port"],
            "/agent/chat",
            {
                "task_root": task["root"],
                "conversation_id": conversation_id,
                "message": "看看这里的植被",
                "selected_paths": [],
            },
        )
        assert status == 200
        assert chat["ok"] is True
        assert chat["reply"] == "sidecar mock 回复"
        assert [item["role"] for item in chat["conversation"]["messages"]] == [
            "user",
            "assistant",
        ]
        assert "sk-test-" not in json.dumps(chat, ensure_ascii=False)

        _, reopened = _request(
            listening["port"],
            "/conversation/get",
            {"task_root": task["root"], "conversation_id": conversation_id},
        )
        assert [item["content"] for item in reopened["conversation"]["messages"]] == [
            "看看这里的植被",
            "sidecar mock 回复",
        ]
        assert len(_MockHandler.requests) == 1
        assert _MockHandler.requests[0]["model"] == "mock-model"
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)
        server.shutdown()
        server.server_close()
