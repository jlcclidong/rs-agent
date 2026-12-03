"""在后台 QThread 中运行智能体，避免阻塞桌面主线程。

桌面主窗口只负责把用户输入和历史消息交给 :class:`AgentWorker`，并接收
``completed`` / ``failed`` 信号；``run_sync`` 只在 ``run`` 里出现。工具异常仍由
``rs_agent.agent.wrap_tool`` 转成模型可见的 ToolFailed，worker 不修改工具签名。
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable, Iterable, Mapping, MutableMapping, Sequence
from contextlib import contextmanager
from typing import Any

from PySide6.QtCore import QThread, Signal

from rs_agent.agent import create_agent, model_available as is_model_available, resolve_model
from rs_agent.desktop.conversations import ConversationMessage
from rs_agent.desktop.env import (
    PROXY_ENVIRONMENT_NAMES,
    normalize_proxy_url,
    use_system_proxy,
)

AgentFactory = Callable[[str | None], Any]


def conversation_history_to_messages(
    messages: Iterable[ConversationMessage],
) -> list[Any]:
    """把落盘的纯文本历史转换成 Pydantic AI 的消息历史。

    历史文件只保存用户输入和助手回复的可见文本，不保存工具内部对象；
    需要工具细节时，本轮智能体仍会重新调用已注册工具。
    """
    from pydantic_ai.messages import (
        ModelRequest,
        ModelResponse,
        TextPart,
        UserPromptPart,
    )

    history: list[Any] = []
    for message in messages:
        if message.role == "user":
            history.append(ModelRequest(parts=[UserPromptPart(content=message.content)]))
        elif message.role == "assistant":
            history.append(ModelResponse(parts=[TextPart(content=message.content)]))
    return history


@contextmanager
def proxy_environment(
    environ: MutableMapping[str, str] | None = None,
    *,
    enabled: bool | None = None,
):
    """在模型请求期间应用代理策略，结束后恢复原环境变量。

    默认不使用系统代理，从而避免 ``ALL_PROXY=socks://...`` 被 httpx 当成
    不支持的 scheme。用户明确选择使用系统代理时，把 socks 地址改写成同主机
    同端口的 http 地址；整个过程只处理环境变量，不记录或展示密钥。
    """
    environment = os.environ if environ is None else environ
    allow_proxy = use_system_proxy(environment) if enabled is None else bool(enabled)
    saved = {name: environment.get(name) for name in PROXY_ENVIRONMENT_NAMES}
    try:
        if allow_proxy:
            for name in PROXY_ENVIRONMENT_NAMES:
                value = environment.get(name)
                if value:
                    environment[name] = normalize_proxy_url(value)
        else:
            for name in PROXY_ENVIRONMENT_NAMES:
                environment.pop(name, None)
        yield allow_proxy
    finally:
        for name, value in saved.items():
            if value is None:
                environment.pop(name, None)
            else:
                environment[name] = value


def _redact_secrets(message: str, environ: Mapping[str, str] | None = None) -> str:
    """抹掉常见密钥值、Bearer token 与疑似 API key 片段。"""
    environment = os.environ if environ is None else environ
    for name in (
        "OPENAI_API_KEY",
        "ANTHROPIC_API_KEY",
        "GOOGLE_API_KEY",
        "AZURE_OPENAI_API_KEY",
    ):
        value = environment.get(name, "")
        if value:
            message = message.replace(value, "***")
    message = re.sub(r"(?i)bearer\s+\S+", "Bearer ***", message)
    message = re.sub(r"sk-[A-Za-z0-9_\-]{6,}", "***", message)
    message = re.sub(
        r"(?i)(api[_-]?key|authorization|token|key)\s*[:=]\s*\S+",
        r"\1=***",
        message,
    )
    message = re.sub(r"://[^/\s:@]+:[^/\s@]+@", "://***:***@", message)
    return message


def safe_error_message(exc: BaseException) -> str:
    """把常见网络/代理错误转换成不含密钥的简体中文说明。"""
    raw = str(exc).strip() or exc.__class__.__name__
    message = _redact_secrets(raw)
    lowered = message.lower()

    if "未配置 model" in lowered:
        return "未配置 MODEL，无法开始对话。请在「编辑 → 模型配置…」中填写模型标识。"
    if "unknown scheme" in lowered and "proxy" in lowered:
        return (
            "代理地址使用了不支持的协议（例如 socks://）。请在「编辑 → 模型配置…」"
            "中关闭“使用系统代理”，或改用 http:// 代理地址。"
        )
    if "unsupported proxy" in lowered or "proxy scheme" in lowered:
        return (
            "代理地址协议不受支持。请在「编辑 → 模型配置…」中关闭“使用系统代理”，"
            "或改用 http:// 代理地址。"
        )
    if "proxy" in lowered and any(
        token in lowered for token in ("refused", "connect", "unreachable", "failed")
    ):
        return (
            "无法连接代理服务器。请检查代理地址和端口，或在「编辑 → 模型配置…」中"
            "关闭“使用系统代理”后重试。"
        )
    if "timed out" in lowered or "timeout" in lowered:
        return "模型接口请求超时。请检查网络、接口地址和代理设置后重试。"
    if any(
        token in lowered
        for token in ("connection refused", "connect error", "connecterror", "connection error")
    ):
        return "无法连接模型接口。请检查接口地址、网络和代理设置。"
    if any(
        token in lowered
        for token in (
            "401",
            "403",
            "unauthorized",
            "authentication",
            "invalid api key",
            "incorrect api key",
        )
    ):
        return "模型接口认证失败。请检查密钥是否正确、是否已过期，以及接口地址是否匹配。"
    if any(
        token in lowered
        for token in ("name resolution", "getaddrinfo", "network is unreachable")
    ):
        return "无法解析或连接模型接口主机。请检查网络与接口地址。"
    if "ssl" in lowered or "certificate" in lowered:
        return "模型接口的 TLS/证书校验失败。请检查系统时间、证书或接口地址。"
    if any("\u4e00" <= character <= "\u9fff" for character in message):
        return message
    return "模型请求失败。请检查模型标识、接口地址、网络和代理设置后重试。"


class AgentWorker(QThread):
    """在独立线程中执行一次智能体回复。"""

    completed = Signal(str)
    failed = Signal(str)

    def __init__(
        self,
        prompt: str,
        message_history: Sequence[Any] | None = None,
        *,
        model: Any | None = None,
        model_name: str | None = None,
        history: Sequence[Any] | None = None,
        agent_factory: AgentFactory | None = None,
        parent: Any | None = None,
    ) -> None:
        super().__init__(parent)
        self._prompt = prompt
        chosen_history = message_history if message_history is not None else history
        self._message_history = list(chosen_history or [])
        self._model = model
        self._model_name = model_name
        self._agent_factory = agent_factory or create_agent

    @property
    def prompt(self) -> str:
        """本轮发送给智能体的完整提示（含上下文前缀）。"""
        return self._prompt

    def run(self) -> None:  # noqa: D401 - QThread 入口
        """在线程内构造智能体并同步运行一次，结果通过信号返回。"""
        if self.isInterruptionRequested():
            return
        try:
            if (
                self._model is None
                and self._agent_factory is create_agent
                and not is_model_available(self._model_name)
            ):
                raise RuntimeError(
                    "未配置 MODEL，无法开始对话。请先在环境变量或本机 .env 中设置 MODEL。"
                )
            with proxy_environment():
                agent = self._agent_factory(self._model_name)
                result = agent.run_sync(
                    self._prompt,
                    message_history=self._message_history,
                    model=self._model,
                )
            output = result.output
            text = output if isinstance(output, str) else str(output)
            if self.isInterruptionRequested():
                return
            self.completed.emit(text)
        except Exception as exc:  # noqa: BLE001 - 必须把失败稳定地送回界面
            if self.isInterruptionRequested():
                return
            self.failed.emit(safe_error_message(exc))


def current_model_name() -> str | None:
    """返回当前进程环境中的模型标识，不读取或展示密钥。"""
    return resolve_model()
