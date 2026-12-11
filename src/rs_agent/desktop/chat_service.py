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
import threading
from collections.abc import Iterable, Mapping, MutableMapping, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from rs_agent.agent import WRAPPED_TOOLS, model_available, resolve_model
from rs_agent.desktop.chat_write_guard import sandbox_chat_tools
from rs_agent.desktop.conversation_context import build_agent_context
from rs_agent.desktop.conversations import (
    CONVERSATION_TITLE_LIMIT,
    ConversationMessage,
    append_message,
    conversation_title_is_auto,
    fallback_conversation_title,
    load_conversation,
    set_conversation_title,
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
    "landsat_band_role",
    "point_in_polygon",
    "list_algorithms",
)

_CHAT_WRAPPED_TOOLS = tuple(
    tool for tool in WRAPPED_TOOLS if getattr(tool, "__name__", "") in CHAT_TOOL_NAMES
)

CHAT_INSTRUCTIONS = """\
你是 rs-agent 桌面工作站的遥感助手。回答用简体中文，简洁、可执行。

【事实边界】
凡是涉及栅格数值、统计量或输出文件的请求，必须调用本轮实际提供的工具，
不要凭记忆或想象编造数值、文件路径或计算结果。
桌面对话不直接计算 NDVI、NDWI、EVI、SAVI：若用户想看植被或水体，
先说明将给出方案卡，由用户在方案卡上确认后本地开算；
不要尝试用其它工具拼出指数结果。
「高分耕地提取」/ HRCFR 是独立的深度学习分割方案，不是 NDVI、NDWI、
EVI 或 SAVI 一类的指数计算；即使同一句里出现植被等词，也不能按指数回答，
不要调用工具生成分类结果。界面会给出专用方案卡，由用户点按钮后在本地
CPU 上运行高分耕地提取算法，并把分类结果写入当前任务 results/。
不要声称可以做正射、配准、大气校正、波段运算、镶嵌或其它已经移除的功能。
写文件工具只能把输出写成当前任务 results/ 目录下的新文件；绝不能指向输入影像、
源文件位置或任务目录以外，也不能覆盖任何输入文件。
像素始终在本地处理；对话会带上当前任务的文件路径和元数据，但不会上传像素。
缺少文件、波段、输出路径或定标参数时先询问，不要猜测。

【回答风格】
直接进入主题，不要先做「我是一个……」式自我介绍。
用户问「你能做什么」「有哪些功能」时，按用户能完成的任务分组，用 3–5 条短列表回答，
每条写“能做什么 + 怎么开始”，最后只问一个下一步；不要罗列函数名、类名、接口名、
工具名或内部实现，也不要主动复述当前任务的文件名、波段数和数据类型，只有用户
点名某个文件时再引用。
默认回答不超过 4 段或 6 条列表项；一句话能说清就不要展开。
使用简单 Markdown：段落之间空一行，列表项以「- 」或「1. 」开头，强调用 **粗体**，
路径或参数用 `反引号`；不要用 # 标题、表格、代码块或嵌套列表。
"""

TITLE_INSTRUCTIONS = f"""\
你负责给一段遥感软件里的对话起标题。只根据用户的第一句话理解意图，
输出一个简短的中文标题，最多 {CONVERSATION_TITLE_LIMIT} 个字。
只输出标题本身：不要引号、书名号、编号、解释、标点结尾，也不要提到方案卡、
计算过程、工具调用或文件路径。
"""

# 标题优先生成，但最多等这么久；超时只保留首句截短标题，不拖住正常回复。
CONVERSATION_TITLE_WAIT_SECONDS = 3.0

_TITLE_PREFIX = re.compile(
    r"^(?:对话)?(?:标题|题目|主题)\s*[:：]\s*",
    re.IGNORECASE,
)
_TITLE_TRAILING = "。．.!！?？；;：:，,、"
_TITLE_WRAPPER_CHARS = " \t\r\n「」『』“”\"'《》`"

# 高分耕地提取不是指数任务。界面会优先给出专用方案卡；后台若仍收到这条
# 消息，也不能把它当成 NDVI / NDWI 一类指数计算去调用模型或工具。
_HRCFR_PATTERN = re.compile(
    r"(高分耕地提取|提取耕地|耕地提取|(?<![A-Za-z0-9])HRCFR(?![A-Za-z0-9]))",
    re.IGNORECASE,
)
CHAT_HRCFR_FORM_REPLY = (
    "高分耕地提取（HRCFR）是独立的深度学习分割任务，不属于 NDVI、NDWI、EVI "
    "或 SAVI 指数计算。界面会给出专用方案卡；由你在卡上点「按高分耕地提取"
    "开算」后，本地 CPU 会运行仓库里的 HRCFR 算法，并把单波段分类 GeoTIFF "
    "和三色预览图写入当前任务 results/。"
)

# 固定能力说明：只用于整句就是能力/身份问题的短问句，避免模型每次自由发挥。
# 具体任务、遥感知识和结果追问仍交给模型。
CHAT_CAPABILITY_REPLY = (
    "我是 rs-agent 桌面工作站里的遥感助手。这个工作台目前能做四类事：\n\n"
    "- **算指数**：NDVI、NDWI、EVI、SAVI。在方案卡上确认红光、绿光、蓝光、"
    "近红外对应的波段后，本地计算，结果写到当前任务的 `results/`。\n"
    "- **整数影像先定标**：先把 DN 值转成反射率，再算指数，避免数值失真。\n"
    "- **看影像、认波段**：读波段数、数据类型、坐标系和 NoData，并核对 "
    "Landsat 波段号对应的光谱角色。\n"
    "- **提取耕地**：用高分耕地提取（HRCFR）做深度学习分割，输出分类图。\n\n"
    "像素都在本机处理，对话里只带文件路径和元数据。打开一景影像后，直接说"
    "「看看这景的植被」或「算 NDWI 看水体」就能开始。"
)

# 只匹配整句短问句；带具体任务、指数名词或文件名的句子继续交给模型。
_CAPABILITY_QUESTION = re.compile(
    r"^(?:请问|请)?\s*"
    r"(?:你|您|你们|这个(?:工作台|助手|软件|工具)|这里)?\s*"
    r"(?:都|还|主要|具体|到底)?\s*"
    r"(?:能|会|可以|支持|有)\s*"
    r"(?:帮(?:我|我们)?\s*)?"
    r"(?:做|干|完成|提供)?\s*"
    r"(?:些|哪些|什么|啥|嘛)\s*"
    r"(?:事情|事|工作|功能|能力|操作)?\s*"
    r"(?:呢|吗|啊)?\s*[。.!！?？~～]*$",
    re.IGNORECASE,
)
_IDENTITY_QUESTION = re.compile(
    r"^(?:请问|请)?\s*"
    r"(?:你|您|你们)?\s*"
    r"(?:能|可以)?\s*"
    r"(?:"
    r"是谁|叫什么(?:名字)?|是什么|"
    r"介绍(?:一下)?(?:你)?自己|做(?:个|一下)?自我介绍|自我介绍"
    r")"
    r"\s*(?:呢|吗|啊)?\s*[。.!！?？~～]*$",
    re.IGNORECASE,
)


def is_hrcfr_request(text: str) -> bool:
    """判断消息是否在说高分耕地提取，避免它被指数规则或模型误答。"""
    return bool(_HRCFR_PATTERN.search(str(text or "")))


def is_capability_question(text: str) -> bool:
    """判断是否是整句的能力/身份问题，而不是带具体任务的问题。"""
    value = str(text or "").strip()
    if not value:
        return False
    return bool(
        _CAPABILITY_QUESTION.match(value) or _IDENTITY_QUESTION.match(value)
    )


def _clean_generated_title(raw: object) -> str:
    """把模型输出收敛成一行短标题；不适合当标题时返回空串。"""
    text = str(raw or "").strip()
    if not text:
        return ""
    # 模型偶尔会输出多行；标题只取第一行有效内容。
    for line in text.splitlines():
        candidate = line.strip()
        if candidate:
            text = candidate
            break
    text = _TITLE_PREFIX.sub("", text).strip(_TITLE_WRAPPER_CHARS)
    text = re.sub(r"\s+", " ", text)
    text = text.strip(_TITLE_WRAPPER_CHARS).rstrip(_TITLE_TRAILING).strip()
    if not text:
        return ""
    return text[:CONVERSATION_TITLE_LIMIT].strip()


def create_title_agent(model: Any | None = None) -> Any:
    """构造只负责生成对话标题的轻量智能体，不注册任何工具。"""
    from pydantic_ai import Agent  # noqa: PLC0415

    return Agent(
        model,
        name="rs-agent-title",
        instructions=TITLE_INSTRUCTIONS,
        defer_model_check=True,
    )


def generate_conversation_title(
    first_message: str,
    *,
    model_name: str | None = None,
    agent_factory: Any | None = None,
    use_proxy: bool = True,
) -> str | None:
    """按第一句用户话生成短标题；不可用或任何失败都静默返回 ``None``。

    这个函数只接收第一句用户话，不读取卡片、工具调用或计算过程，避免把
    方案卡等额外信息当成标题来源。调用方在拿到 ``None`` 时应退回
    ``fallback_conversation_title``，不要让标题生成本身影响正常回复。
    在已进入代理上下文的调用方（例如与主回复并发）可传 ``use_proxy=False``，
    避免嵌套改写全局代理变量。
    """
    text = re.sub(r"\s+", " ", str(first_message or "")).strip()
    if not text:
        return None
    try:
        if agent_factory is not None:
            agent = agent_factory(model_name)
        else:
            if not model_available(model_name):
                return None
            agent = create_title_agent(_build_model(model_name))
        prompt = f"请为下面这句用户话生成对话标题：\n{text}"
        if use_proxy:
            with proxy_environment():
                result = agent.run_sync(prompt)
        else:
            result = agent.run_sync(prompt)
        return _clean_generated_title(getattr(result, "output", result)) or None
    except Exception:  # noqa: BLE001 - 标题失败必须静默，不影响回复
        return None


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
    # 标题只根据第一句用户话生成一次：本轮之前没有用户消息，且标题仍是
    # 「对话 N」一类占位。后续轮次即使再改标题也不重起、不覆盖。
    should_generate_title = (
        conversation_title_is_auto(conversation.title)
        and not any(message.role == "user" for message in conversation.messages)
    )
    history = conversation_history_to_messages(conversation.messages)
    chosen_paths = _normalize_selected_paths(task, selected_paths)

    def append(role: str, content: str) -> Any:
        if write_lock is None:
            return append_message(task, conversation_id, role, content)
        with write_lock:
            return append_message(task, conversation_id, role, content)

    # 用户消息先落盘；即使模型请求失败，历史里也有这条可见输入。
    append("user", text)

    # 整句能力/身份问题用固定说明，避免模型罗列内部工具名，也避免每次措辞漂移。
    # 带具体任务、指数名词或文件名的句子不会命中，继续走模型。
    if is_capability_question(text):
        updated = append("assistant", CHAT_CAPABILITY_REPLY)
        return {
            "reply": CHAT_CAPABILITY_REPLY,
            "conversation": updated.to_dict(),
            "tool_names": list(CHAT_TOOL_NAMES),
        }

    # 高分耕地提取由界面专用方案卡承接；这里直接返回说明，不调用模型，
    # 也不让请求掉进指数计算或写文件工具路径。真正的推理只在用户点按钮后
    # 经 sidecar /hrcfr/compute 执行。
    if is_hrcfr_request(text):
        updated = append("assistant", CHAT_HRCFR_FORM_REPLY)
        return {
            "reply": CHAT_HRCFR_FORM_REPLY,
            "conversation": updated.to_dict(),
            "tool_names": list(CHAT_TOOL_NAMES),
        }

    # 指数意图由界面直接弹出方案卡；后台不再用固定文字代替回答，也不把
    # 这段文字写进对话历史冒充助手回复。即使请求走到这里，也没有指数计算
    # 工具可绕过方案卡。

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
        title_holder: dict[str, str | None] = {}
        title_thread: threading.Thread | None = None
        if should_generate_title:
            # 标题和主回复并发生成，最多等 CONVERSATION_TITLE_WAIT_SECONDS；
            # 不让生成标题的请求排在回复前面，也不让它拖住回复。
            def _generate_title() -> None:
                title_holder["title"] = generate_conversation_title(
                    text,
                    model_name=model_name,
                    agent_factory=agent_factory,
                    use_proxy=False,
                )

            title_thread = threading.Thread(
                target=_generate_title,
                name="rs-agent-title",
                daemon=True,
            )
            title_thread.start()
        result = agent.run_sync(prompt, message_history=history)
        if title_thread is not None:
            title_thread.join(timeout=CONVERSATION_TITLE_WAIT_SECONDS)
    output = result.output
    reply = output if isinstance(output, str) else str(output)
    reply = reply.strip()
    if not reply:
        raise ValueError("模型返回了空回复")

    updated = append("assistant", reply)
    if should_generate_title:
        # 回复已经落盘；标题失败或超时都只保留 append_message 写入的首句截短标题。
        try:
            desired = title_holder.get("title") or fallback_conversation_title(text)
            updated = set_conversation_title(
                task, conversation_id, desired
            )
        except Exception:  # noqa: BLE001 - 标题不能打断已经完成的回复
            pass
    return {
        "reply": reply,
        "conversation": updated.to_dict(),
        "tool_names": list(CHAT_TOOL_NAMES),
    }


__all__ = [
    "CHAT_CAPABILITY_REPLY",
    "CHAT_HRCFR_FORM_REPLY",
    "CHAT_INSTRUCTIONS",
    "CHAT_TOOL_NAMES",
    "ChatNotConfigured",
    "TITLE_INSTRUCTIONS",
    "conversation_history_to_messages",
    "create_chat_agent",
    "create_title_agent",
    "generate_conversation_title",
    "is_capability_question",
    "is_hrcfr_request",
    "model_identifier_for_request",
    "proxy_environment",
    "run_chat_turn",
    "safe_error_message",
]
