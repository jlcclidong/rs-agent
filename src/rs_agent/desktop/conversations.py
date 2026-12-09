"""任务内的多段对话与本地历史。

对话按任务保存在 ``<任务目录>/conversations/``：``index.json`` 记录会话索引，
每个会话一个 JSON 文件。写入沿用任务元数据的做法，先写临时文件再 ``os.replace``，
避免留下写了一半的历史。消息仍是纯文本；``cards`` 另外保存方案卡 / 结果卡的
可恢复快照（只存预览 PNG、结果 GeoTIFF 等路径，不存 dataURL 或密钥）。
"""

from __future__ import annotations

import json
import os
import re
import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from rs_agent.desktop.tasks import Task

CONVERSATIONS_DIRECTORY = "conversations"
CONVERSATION_INDEX_FILE = "index.json"
CONVERSATION_ROLES = frozenset({"user", "assistant"})
# 首句截短标题与模型生成标题都控制在约 16 个字内。
CONVERSATION_TITLE_LIMIT = 16
# ``create_conversation`` 未指定标题时的占位编号；只替换这种自动标题。
_AUTO_TITLE_PATTERN = re.compile(r"^对话\s*\d+$")
_AUTO_TITLE_NAMES = frozenset({"", "新对话", "未命名对话"})
_TITLE_WRAPPER_CHARS = " \t\r\n「」『』“”\"'《》`"


def conversation_title_is_auto(title: str) -> bool:
    """判断标题是否仍是未按首句生成的占位标题。"""
    text = str(title or "").strip()
    if text in _AUTO_TITLE_NAMES:
        return True
    return bool(_AUTO_TITLE_PATTERN.fullmatch(text))


def fallback_conversation_title(
    text: str,
    *,
    limit: int = CONVERSATION_TITLE_LIMIT,
) -> str:
    """把第一句用户话截成简短标题，模型不可用或失败时使用。"""
    normalized = re.sub(r"\s+", " ", str(text or "")).strip()
    if not normalized:
        return "新对话"
    normalized = normalized.strip(_TITLE_WRAPPER_CHARS)
    # 标题不携带整段换行或标点堆叠，超长时按约 16 字截断。
    normalized = normalized[: max(1, int(limit))].strip(_TITLE_WRAPPER_CHARS)
    return normalized or "新对话"


class StaleCardWriteError(ValueError):
    """卡片写盘代数已过期：调用方应丢弃这次旧写，不改盘。"""


# 同一进程内按会话文件记住已接受的最大写序号。
#
# 渲染进程自己的代数只能挡住 UI 摘要更新；磁盘上的 cards 必须以这里的序号为准。
# 否则旧 IPC（例如不带 sourcePreviewPath 的 cards）晚一点拿到 sidecar 写锁时，
# 仍可能把刚落盘的新结果卡盖掉。整窗重启后 sidecar 进程也重启，序号可以从头再来。
_ACCEPTED_CARD_GENERATIONS: dict[str, int] = {}
_CARD_WRITE_LOCK = threading.Lock()


def _now_iso() -> str:
    """返回带时区的 UTC 时间字符串。"""
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _validate_conversation_id(conversation_id: str) -> str:
    """拒绝会逃出 conversations 目录的会话标识。"""
    chosen = conversation_id.strip()
    if not chosen or chosen in {".", ".."}:
        raise ValueError("会话标识不能为空，也不能是 . 或 ..")
    if "/" in chosen or "\\" in chosen or Path(chosen).is_absolute():
        raise ValueError("会话标识不能包含路径分隔符，也不能是绝对路径")
    if Path(chosen).name != chosen:
        raise ValueError("会话标识必须是单级文件名")
    return chosen


def _conversation_folder(task: Task) -> Path:
    """返回任务的对话目录路径，不创建目录。

    列举历史时必须保持只读；只有真正写会话或索引时才由 ``_write_json``
    创建目录。这样打开工作区外的任务不会顺带补建 ``conversations/``。
    """
    return task.root / CONVERSATIONS_DIRECTORY


def conversations_dir(task: Task) -> Path:
    """返回任务的对话目录，不存在时创建。"""
    folder = _conversation_folder(task)
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def conversation_path(task: Task, conversation_id: str) -> Path:
    """返回单个会话 JSON 的路径，不创建目录。"""
    chosen = _validate_conversation_id(conversation_id)
    return _conversation_folder(task) / f"{chosen}.json"


def _index_path(task: Task) -> Path:
    return _conversation_folder(task) / CONVERSATION_INDEX_FILE


def _write_json(path: Path, payload: Any) -> None:
    """先写临时文件再替换，避免留下写了一半的 JSON。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.tmp")
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    temporary.write_text(text, encoding="utf-8")
    os.replace(temporary, path)


def _read_json(path: Path, description: str) -> Any:
    """读取 JSON，并把格式或权限问题转成明确的 ValueError。"""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ValueError(f"找不到{description}：{path}") from exc
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"无法读取{description}：{path}（{exc}）") from exc


def _normalize_cards(raw_cards: Any) -> list[dict[str, Any]]:
    """把 cards 规整成普通字典列表。

    旧会话没有 ``cards`` 字段时必须按空列表处理，不能因此打不开历史；
    单个损坏的卡片只跳过，不让整段对话失效。写入前做一次 JSON 往返，
    确保 Path / numpy 标量等值不会在落盘时炸掉。
    """
    if raw_cards is None:
        return []
    if not isinstance(raw_cards, list):
        return []
    cleaned: list[dict[str, Any]] = []
    for entry in raw_cards:
        if not isinstance(entry, dict):
            continue
        try:
            # 只保留能 JSON 序列化的普通值；卡片本身不承载二进制。
            cleaned.append(json.loads(json.dumps(entry, ensure_ascii=False)))
        except (TypeError, ValueError):
            continue
    return cleaned


@dataclass(frozen=True)
class ConversationMessage:
    """会话中的一条纯文本消息。"""

    role: str
    content: str
    created_at: str

    def to_dict(self) -> dict[str, str]:
        """转换成可写入会话 JSON 的普通字典。"""
        return {
            "role": self.role,
            "content": self.content,
            "created_at": self.created_at,
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "ConversationMessage":
        """从会话 JSON 恢复一条消息。"""
        role = str(payload.get("role", ""))
        if role not in CONVERSATION_ROLES:
            raise ValueError(f"会话消息角色不正确：{role!r}")
        content = payload.get("content")
        if not isinstance(content, str):
            raise ValueError("会话消息内容必须是文本")
        return cls(
            role=role,
            content=content,
            created_at=str(payload.get("created_at") or ""),
        )


@dataclass(frozen=True)
class ConversationSummary:
    """会话索引中的一项，供右侧短标签和历史列表使用。"""

    conversation_id: str
    title: str
    created_at: str
    updated_at: str
    message_count: int

    def to_dict(self) -> dict[str, Any]:
        """转换成可写入 index.json 的普通字典。"""
        return {
            "conversation_id": self.conversation_id,
            "title": self.title,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "message_count": self.message_count,
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "ConversationSummary":
        """从 index.json 恢复会话摘要。"""
        try:
            return cls(
                conversation_id=_validate_conversation_id(
                    str(payload["conversation_id"])
                ),
                title=str(payload.get("title") or "未命名对话"),
                created_at=str(payload.get("created_at") or ""),
                updated_at=str(payload.get("updated_at") or ""),
                message_count=int(payload.get("message_count") or 0),
            )
        except KeyError as exc:
            raise ValueError(f"会话索引缺少字段：{exc}") from exc


@dataclass
class Conversation:
    """一段完整对话及其消息。"""

    conversation_id: str
    title: str
    created_at: str
    updated_at: str
    messages: list[ConversationMessage] = field(default_factory=list)
    # 方案卡 / 结果卡的恢复快照；旧会话缺失时默认为空列表。
    cards: list[dict[str, Any]] = field(default_factory=list)

    @property
    def summary(self) -> ConversationSummary:
        """生成索引所需的摘要。"""
        return ConversationSummary(
            conversation_id=self.conversation_id,
            title=self.title,
            created_at=self.created_at,
            updated_at=self.updated_at,
            message_count=len(self.messages),
        )

    def to_dict(self) -> dict[str, Any]:
        """转换成可写入会话 JSON 的普通字典。"""
        return {
            "conversation_id": self.conversation_id,
            "title": self.title,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "messages": [message.to_dict() for message in self.messages],
            "cards": _normalize_cards(self.cards),
        }

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "Conversation":
        """从会话 JSON 恢复完整对话。"""
        raw_messages = payload.get("messages", [])
        if not isinstance(raw_messages, list):
            raise ValueError("会话消息列表格式不正确")
        messages: list[ConversationMessage] = []
        for entry in raw_messages:
            if not isinstance(entry, dict):
                raise ValueError("会话消息格式不正确")
            messages.append(ConversationMessage.from_dict(entry))
        return cls(
            conversation_id=_validate_conversation_id(
                str(payload["conversation_id"])
            ),
            title=str(payload.get("title") or "未命名对话"),
            created_at=str(payload.get("created_at") or ""),
            updated_at=str(payload.get("updated_at") or ""),
            messages=messages,
            # 缺 cards 的旧会话必须仍能打开；损坏的条目由 _normalize_cards 跳过。
            cards=_normalize_cards(payload.get("cards")),
        )


def list_conversations(task: Task) -> list[ConversationSummary]:
    """按索引顺序列出任务中的会话。"""
    path = _index_path(task)
    if not path.exists():
        return []
    payload = _read_json(path, "会话索引")
    if isinstance(payload, dict):
        entries = payload.get("conversations", [])
    elif isinstance(payload, list):
        entries = payload
    else:
        raise ValueError(f"会话索引格式不正确：{path}")
    if not isinstance(entries, list):
        raise ValueError(f"会话索引格式不正确：{path}")
    summaries: list[ConversationSummary] = []
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError(f"会话索引记录格式不正确：{path}")
        summaries.append(ConversationSummary.from_dict(entry))
    return summaries


def _write_index(task: Task, summaries: list[ConversationSummary]) -> None:
    _write_json(
        _index_path(task),
        {"conversations": [summary.to_dict() for summary in summaries]},
    )


def create_conversation(
    task: Task,
    *,
    title: str | None = None,
    conversation_id: str | None = None,
) -> Conversation:
    """在任务中新建一段对话，并把摘要写入索引。"""
    summaries = list_conversations(task)
    chosen_id = _validate_conversation_id(conversation_id or uuid.uuid4().hex)
    path = conversation_path(task, chosen_id)
    if path.exists():
        raise FileExistsError(f"会话文件已存在：{path}")
    chosen_title = (title or "").strip() or f"对话 {len(summaries) + 1}"
    timestamp = _now_iso()
    conversation = Conversation(
        conversation_id=chosen_id,
        title=chosen_title,
        created_at=timestamp,
        updated_at=timestamp,
    )
    _write_json(path, conversation.to_dict())
    summaries.append(conversation.summary)
    _write_index(task, summaries)
    return conversation


def load_conversation(task: Task, conversation_id: str) -> Conversation:
    """从任务文件夹重新读取一段对话。"""
    path = conversation_path(task, conversation_id)
    payload = _read_json(path, "会话历史")
    if not isinstance(payload, dict):
        raise ValueError(f"会话历史格式不正确：{path}")
    try:
        conversation = Conversation.from_dict(payload)
    except KeyError as exc:
        raise ValueError(f"会话历史缺少字段：{exc}") from exc
    if conversation.conversation_id != _validate_conversation_id(conversation_id):
        raise ValueError(f"会话标识与文件名不一致：{path}")
    return conversation


def set_conversation_title(
    task: Task,
    conversation_id: str,
    title: str,
) -> Conversation:
    """改写会话标题，并同步会话 JSON 与索引。"""
    chosen = str(title or "").strip()
    if not chosen:
        raise ValueError("会话标题不能为空")
    conversation = load_conversation(task, conversation_id)
    if conversation.title == chosen:
        return conversation
    conversation.title = chosen
    conversation.updated_at = _now_iso()
    _write_json(conversation_path(task, conversation_id), conversation.to_dict())
    _update_conversation_summary(task, conversation)
    return conversation


def _update_conversation_summary(task: Task, conversation: Conversation) -> None:
    """把指定会话的摘要写回索引，保留其它会话顺序。"""
    summaries = list_conversations(task)
    updated: list[ConversationSummary] = []
    found = False
    for summary in summaries:
        if summary.conversation_id == conversation.conversation_id:
            updated.append(conversation.summary)
            found = True
        else:
            updated.append(summary)
    if not found:
        updated.append(conversation.summary)
    _write_index(task, updated)


def set_conversation_cards(
    task: Task,
    conversation_id: str,
    cards: list[dict[str, Any]],
    write_generation: int | None = None,
) -> Conversation:
    """整体替换会话里的卡片快照，不改写纯文本消息。

    渲染进程在出方案卡 / 开算出结果卡后调用；只保存预览 PNG、结果 GeoTIFF
    等路径，巨大 dataURL 不应进入会话 JSON。

    ``write_generation`` 是并发写的硬门禁：传入整数时，小于或等于本进程已接受的
    最大序号会被拒绝（``StaleCardWriteError``），且不写盘；更大的序号（或首次）
    才接受并登记。``None`` 保持旧行为——总是写入且不更新序号，兼容尚未升级的
    调用方。序号只在进程内按会话文件记住，整窗重启后可以重新从 0 起。
    """
    if not isinstance(cards, list):
        raise ValueError("cards 必须是列表")
    if write_generation is not None and (
        not isinstance(write_generation, int) or isinstance(write_generation, bool)
    ):
        raise ValueError("write_generation 必须是整数")

    path = conversation_path(task, conversation_id)
    generation = write_generation
    with _CARD_WRITE_LOCK:
        conversation = load_conversation(task, conversation_id)
        if generation is not None:
            key = str(path)
            accepted = _ACCEPTED_CARD_GENERATIONS.get(key)
            if accepted is not None and generation <= accepted:
                # 旧 IPC 晚到：直接拒绝，绝不回读/改写磁盘上的新卡。
                raise StaleCardWriteError("卡片写盘代数过期")
            # 先登记再写盘；同进程两路在途时，较大序号后到也不会被较小旧写覆盖。
            _ACCEPTED_CARD_GENERATIONS[key] = generation
        conversation.cards = _normalize_cards(cards)
        conversation.updated_at = _now_iso()
        _write_json(conversation_path(task, conversation_id), conversation.to_dict())
        _update_conversation_summary(task, conversation)
    return conversation


def delete_conversation(task: Task, conversation_id: str) -> list[ConversationSummary]:
    """删除一段对话及其索引项，返回删除后的剩余会话摘要。

    先删会话 JSON 再写索引：即使索引写入失败，磁盘上也不会留下一个指向
    已删文件的索引项。空对话与有内容的对话都按同一方式删除，是否确认由
    界面负责。
    """
    path = conversation_path(task, conversation_id)
    if path.exists():
        try:
            path.unlink()
        except OSError as exc:
            raise ValueError(f"无法删除会话历史：{path}（{exc}）") from exc
    remaining = [
        summary
        for summary in list_conversations(task)
        if summary.conversation_id != conversation_id
    ]
    _write_index(task, remaining)
    # 同一进程内如果还记着这段对话的卡片写序号，随手忘掉，避免 id 复用后误判。
    with _CARD_WRITE_LOCK:
        _ACCEPTED_CARD_GENERATIONS.pop(str(path), None)
    return remaining


def append_message(
    task: Task,
    conversation_id: str,
    role: str,
    content: str,
    *,
    created_at: str | None = None,
) -> Conversation:
    """向会话追加一条消息，并同步更新会话文件与索引。"""
    if role not in CONVERSATION_ROLES:
        raise ValueError(f"不支持的消息角色：{role!r}")
    if not isinstance(content, str) or not content.strip():
        raise ValueError("消息内容不能为空")
    conversation = load_conversation(task, conversation_id)
    # 第一句用户话落盘时先把编号占位替换成首句截短标题；模型生成成功后
    # 由对话服务在回复结束时再替换，失败则保留这里的截短标题。
    first_user_message = role == "user" and not any(
        message.role == "user" for message in conversation.messages
    )
    conversation.messages.append(
        ConversationMessage(
            role=role,
            content=content,
            created_at=created_at or _now_iso(),
        )
    )
    if first_user_message and conversation_title_is_auto(conversation.title):
        conversation.title = fallback_conversation_title(content)
    conversation.updated_at = _now_iso()
    _write_json(conversation_path(task, conversation_id), conversation.to_dict())
    _update_conversation_summary(task, conversation)
    return conversation
