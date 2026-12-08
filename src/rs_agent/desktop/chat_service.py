"""无 Qt 的对话服务：把一段用户消息经 sidecar 发给 OpenAI 兼容接口。

这个模块取代桌面 Qt 线程里的模型调用逻辑，但刻意不导入 PySide6：
sidecar 只装运行时依赖，也能复用同一套代理规范化、错误脱敏和消息历史转换。
指数计算工具不在这里注册；NDVI / NDWI / EVI / SAVI 仍必须由界面方案卡确认后
经 ``IndexService`` 开算，不能从大模型工具路径绕过。

历史仍由 :mod:`rs_agent.desktop.conversations` 落盘；本模块只负责在调用前后
追加可见文本，不保存工具内部对象、模型请求参数或任何密钥。
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterable, Mapping, MutableMapping, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from rs_agent.agent import WRAPPED_TOOLS, model_available, resolve_model
from rs_agent.desktop.chat_write_guard import (
    CHAT_INDEX_PLAN_CARD_REPLY,
    is_index_compute_request,
    sandbox_chat_tools,
)
from rs_agent.desktop.conversation_context import build_agent_context
from rs_agent.desktop.conversations import (
    ConversationMessage,
    append_message,
    load_conversation,
)
from rs_agent.desktop.env import (
    PROXY_ENVIRONMENT_NAMES,
    detect_proxy_environment,
    use_system_proxy,
)
from rs_agent.desktop.tasks import Task, list_layers

# 对话工具白名单：只允许读元数据、统计、分类、栅格整理等本地能力。
# 指数工具写死 roles_confirmed=True，若暴露给模型就会绕开方案卡确认，必须排除；
# 正射、配准、大气校正等整景能力也不在本轮对话里宣传。
CHAT_TOOL_NAMES: tuple[str, ...] = (
    "radiometric_calibration",
    "band_math",
    "mlc_train",
    "mlc_train_from_labels",
    "mlc_predict",
    "kmeans_classify",
    "isodata_classify",
    "majority_filter",
    "remove_small_patches",
    "evaluate_accuracy_rasters",
    "evaluate_accuracy_pairs",
    "svm_standardize",
    "svm_train",
    "svm_predict_raster",
    "mosaic_rasters",
    "feather_rasters",
    "clip_raster",
    "select_raster_bands",
    "raster_stats",
    "raster_percentile",
    "raster_histogram",
    "color_stretch",
    "landsat_band_role",
    "point_in_polygon",
    "rpc_fit_translation",
    "rpc_apply_bias",
    "list_algorithms",
)

_CHAT_WRAPPED_TOOLS = tuple(
    tool for tool in WRAPPED_TOOLS if getattr(tool, "__name__", "") in CHAT_TOOL_NAMES
)

CHAT_INSTRUCTIONS = """\
你是 rs-agent 桌面工作站的遥感助手。回答用简体中文，简洁、可执行。
凡是涉及栅格数值、统计量或输出文件的请求，必须调用本轮实际提供的工具，
不要凭记忆或想象编造数值、文件路径或计算结果。
桌面对话不直接计算 NDVI、NDWI、EVI、SAVI：若用户想看植被或水体，
先说明将给出方案卡，由用户在方案卡上确认后经本地 IndexService 开算；
不要尝试用其它工具拼出指数结果。
写文件工具只能把输出写成当前任务 results/ 目录下的新文件；绝不能指向输入影像、
源文件位置或任务目录以外，也不能覆盖任何输入文件。
像素始终在本地处理；对话会带上当前任务的文件路径和元数据，但不会上传像素。
缺少文件、波段、输出路径或定标参数时先询问，不要猜测。
"""


def conversation_history_to_messages(
    messages: Iterable[ConversationMessage],
) -> list[Any]:
    """把落盘的纯文本历史转换成 Pydantic AI 的消息历史。

    历史文件只保存用户输入和助手回复的可见文本，不保存工具内部对象；
    需要工具细节时，本轮智能体仍会重新调用白名单内工具。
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
    不支持的 scheme。用户明确选择使用系统代理时，只应用当前环境里真实存在
    的代理变量，并把 socks 地址改写成同主机同端口的 http 地址。若没有任何
    代理变量，上下文产出的 ``active`` 为 False，表示开关并未真正生效。
    整个过程只处理环境变量，不记录或展示密钥。
    """
    environment = os.environ if environ is None else environ
    allow_proxy = use_system_proxy(environment) if enabled is None else bool(enabled)
    saved = {name: environment.get(name) for name in PROXY_ENVIRONMENT_NAMES}
    active = False
    try:
        if allow_proxy:
            proxy_values = detect_proxy_environment(environment)
            for name, value in proxy_values.items():
                environment[name] = value
            active = bool(proxy_values)
        else:
            for name in PROXY_ENVIRONMENT_NAMES:
                environment.pop(name, None)
        yield active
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
        return "未配置 MODEL，无法开始对话。请在「设置 → 模型配置…」中填写模型标识。"
    if "unknown scheme" in lowered and "proxy" in lowered:
        return (
            "代理地址使用了不支持的协议（例如 socks://）。请在「设置 → 模型配置…」"
            "中关闭“使用系统代理”，或改用 http:// 代理地址。"
        )
    if "unsupported proxy" in lowered or "proxy scheme" in lowered:
        return (
            "代理地址协议不受支持。请在「设置 → 模型配置…」中关闭“使用系统代理”，"
            "或改用 http:// 代理地址。"
        )
    if "proxy" in lowered and any(
        token in lowered for token in ("refused", "connect", "unreachable", "failed")
    ):
        return (
            "无法连接代理服务器。请检查代理地址和端口，或在「设置 → 模型配置…」中"
            "关闭“使用系统代理”后重试。"
        )
    if (
        "unsupportedmodel" in lowered
        or "unsupported model" in lowered
        or "model_not_found" in lowered
        or "model not found" in lowered
        or "invalid model" in lowered
        or "no such model" in lowered
        or ("404" in lowered and "model" in lowered)
        or ("does not exist" in lowered and "model" in lowered)
    ):
        return (
            "模型接口不接受当前模型标识。请去掉 openai-chat: 一类提供方前缀，"
            "并确认模型标识与当前接口支持的模型一致；然后在「设置 → 模型配置…」"
            "中保存配置后重试。"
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


class ChatNotConfigured(RuntimeError):
    """没有可用于发送的模型标识。"""


# 只剥离开头的 ``scheme:`` 一次，保留 ``llama3:8b`` 这类中间冒号。
_MODEL_SCHEME_PREFIX = re.compile(r"^[A-Za-z][A-Za-z0-9+._-]*:")


def model_identifier_for_request(model_name: str | None = None) -> str:
    """返回真正发给 OpenAI 兼容接口的模型标识。

    用户配置里的 ``MODEL`` 可能带 ``openai-chat:`` 一类提供方前缀；落盘和
    界面仍保留原值，只在构造请求模型时去掉开头的一段 ``scheme:``。
    """
    chosen = resolve_model(model_name)
    if not chosen:
        raise ChatNotConfigured(
            "未配置 MODEL，无法开始对话。请在「设置 → 模型配置…」中填写模型标识。"
        )
    return _MODEL_SCHEME_PREFIX.sub("", chosen, count=1).strip() or chosen


def _build_model(model_name: str | None = None) -> Any:
    """按当前进程环境构造 OpenAI 兼容模型，不在 import 时联网。"""
    chosen = model_identifier_for_request(model_name)

    from pydantic_ai.models.openai import OpenAIChatModel  # noqa: PLC0415
    from pydantic_ai.providers.openai import OpenAIProvider  # noqa: PLC0415

    base_url = str(os.environ.get("OPENAI_BASE_URL", "")).strip() or None
    api_key = str(os.environ.get("OPENAI_API_KEY", "")).strip() or None
    provider = OpenAIProvider(base_url=base_url, api_key=api_key)
    return OpenAIChatModel(chosen, provider=provider)


def create_chat_agent(model: Any | None = None, *, task: Task | None = None) -> Any:
    """构造只注册对话白名单工具的智能体。

    传入 ``task`` 时，写文件工具会被包进当前任务的沙箱：输出只能落到该任务的
    ``results/``，且不能覆盖输入。模型检查推迟到运行时；没有凭据时仍可构造并
    检查工具目录。
    """
    from pydantic_ai import Agent  # noqa: PLC0415

    tools = (
        _CHAT_WRAPPED_TOOLS
        if task is None
        else sandbox_chat_tools(task, _CHAT_WRAPPED_TOOLS)
    )
    return Agent(
        model,
        name="rs-agent-chat",
        instructions=CHAT_INSTRUCTIONS,
        tools=tools,
        defer_model_check=True,
    )


def _normalize_selected_paths(task: Task, selected_paths: Sequence[str] | None) -> list[str]:
    """把 ``@`` 选入路径规范到当前任务或已登记图层。

    任务目录内的物理文件沿用原有归属判断；任务目录外只有在当前任务
    ``layers.json`` 里精确登记过的路径才放行，未登记的外部路径仍直接拒绝。
    """
    if not selected_paths:
        return []
    task_root = task.root.resolve()
    # 登记表缺失或损坏时视为没有已登记图层，外部路径继续按未登记拒绝。
    try:
        registered = {
            Path(layer.path).expanduser().resolve() for layer in list_layers(task)
        }
    except (OSError, ValueError):
        registered = set()
    normalized: list[str] = []
    for raw in selected_paths:
        text = str(raw or "").strip()
        if not text:
            continue
        path = Path(text).expanduser().resolve()
        if path not in registered:
            try:
                path.relative_to(task_root)
            except ValueError as exc:
                raise ValueError(f"@ 引用的文件不属于当前任务：{path}") from exc
        if not path.is_file():
            raise ValueError(f"@ 引用的文件不存在或不可读：{path}")
        if str(path) not in normalized:
            normalized.append(str(path))
    return normalized


def run_chat_turn(
    task: Task,
    conversation_id: str,
    message: str,
    *,
    selected_paths: Sequence[str] | None = None,
    model_name: str | None = None,
    agent_factory: Any | None = None,
    write_lock: Any | None = None,
) -> dict[str, Any]:
    """把一条用户消息发给模型，成功回复后写入同一段对话历史。

    ``agent_factory`` 只供测试注入假智能体；正常路径按用户模型配置构造
    OpenAI 兼容模型。``write_lock`` 由 sidecar 传入，用来串行化同一进程内
    对任务 JSON 的读改写。
    """
    if agent_factory is None and not model_available(model_name):
        raise ChatNotConfigured(
            "未配置 MODEL，无法开始对话。请在「设置 → 模型配置…」中填写模型标识。"
        )
    text = str(message or "").strip()
    if not text:
        raise ValueError("消息内容不能为空")

    conversation = load_conversation(task, conversation_id)
    history = conversation_history_to_messages(conversation.messages)
    chosen_paths = _normalize_selected_paths(task, selected_paths)

    def append(role: str, content: str) -> Any:
        if write_lock is None:
            return append_message(task, conversation_id, role, content)
        with write_lock:
            return append_message(task, conversation_id, role, content)

    # 用户消息先落盘；即使模型请求失败，历史里也有这条可见输入。
    append("user", text)

    # 明确要求计算指数时不进入写文件工具路径，也不发起模型请求；指数仍由
    # 方案卡确认后经本地 IndexService 执行。只提到指数名词的句子不会命中。
    if is_index_compute_request(text):
        updated = append("assistant", CHAT_INDEX_PLAN_CARD_REPLY)
        return {
            "reply": CHAT_INDEX_PLAN_CARD_REPLY,
            "conversation": updated.to_dict(),
            "tool_names": list(CHAT_TOOL_NAMES),
        }

    try:
        layers = list_layers(task)
    except (OSError, ValueError):
        layers = []
    context = build_agent_context(
        task,
        layers,
        tool_names=CHAT_TOOL_NAMES,
        selected_paths=chosen_paths,
    )
    prompt = f"{context}\n\n用户请求：\n{text}" if context else text

    with proxy_environment():
        agent = (
            agent_factory(model_name)
            if agent_factory is not None
            else create_chat_agent(_build_model(model_name), task=task)
        )
        result = agent.run_sync(prompt, message_history=history)
    output = result.output
    reply = output if isinstance(output, str) else str(output)
    reply = reply.strip()
    if not reply:
        raise ValueError("模型返回了空回复")

    updated = append("assistant", reply)
    return {
        "reply": reply,
        "conversation": updated.to_dict(),
        "tool_names": list(CHAT_TOOL_NAMES),
    }


__all__ = [
    "CHAT_INSTRUCTIONS",
    "CHAT_TOOL_NAMES",
    "ChatNotConfigured",
    "conversation_history_to_messages",
    "create_chat_agent",
    "model_identifier_for_request",
    "proxy_environment",
    "run_chat_turn",
    "safe_error_message",
]
