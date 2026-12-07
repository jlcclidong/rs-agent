"""无 Qt 的模型配置读写，供 sidecar 与测试复用。

这里只处理 ``MODEL`` / ``OPENAI_BASE_URL`` / ``OPENAI_API_KEY`` /
``RSAGENT_USE_SYSTEM_PROXY`` 四个键，沿用 :mod:`rs_agent.desktop.env` 的解析与
写入规则：读取时进程环境优先，写入时保留文件其它行，空密钥不覆盖旧密钥，允许
明确清空模型标识。模块不导入 PySide6，也不会把密钥放进任何返回值。

配置文件由调用方显式传入（Electron 主进程使用用户配置目录），本模块不会默认
写仓库根 ``.env``；保存成功后会尽力把目录设为 0700、文件设为 0600。
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping, MutableMapping
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from rs_agent.desktop.env import (
    parse_env_text,
    project_env_path,
    update_env_file,
    use_system_proxy,
)

_SECRET_ENVIRONMENT_NAMES = (
    "OPENAI_API_KEY",
    "ANTHROPIC_API_KEY",
    "GOOGLE_API_KEY",
    "AZURE_OPENAI_API_KEY",
)


@dataclass(frozen=True)
class ModelConfig:
    """可安全展示的模型配置摘要（不含密钥明文）。"""

    model: str
    base_url: str
    use_system_proxy: bool
    api_key_configured: bool

    @property
    def configured(self) -> bool:
        """只有模型标识非空才视为已配置，和发送按钮的可用性一致。"""
        return bool(self.model)

    def as_summary(self) -> dict[str, object]:
        """给 ``app:info`` / 状态栏 / IPC 摘要用的非敏感字段。"""
        return {
            "configured": self.configured,
            "modelIdentifierConfigured": self.configured,
            "apiKeyConfigured": self.api_key_configured,
            "useSystemProxy": self.use_system_proxy,
        }

    def as_dialog_payload(self) -> dict[str, object]:
        """给配置对话框回填的非敏感字段；密钥只返回是否已配置。"""
        return {
            "model": self.model,
            "baseUrl": self.base_url,
            **self.as_summary(),
        }


def _read_env_values(path: Path) -> dict[str, str]:
    """读取配置文件；不存在或不可读时视为空。"""
    try:
        if not path.is_file():
            return {}
        return parse_env_text(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError):
        return {}


def load_model_config(
    *,
    env_path: str | Path | None = None,
    environ: Mapping[str, str] | None = None,
) -> ModelConfig:
    """读取进程环境与配置文件中的模型配置，进程环境优先。"""
    environment = os.environ if environ is None else environ
    target = (
        Path(env_path).expanduser() if env_path is not None else project_env_path()
    )
    file_values = _read_env_values(target)

    def value(key: str) -> str:
        if key in environment:
            return str(environment.get(key, ""))
        return str(file_values.get(key, ""))

    proxy_value = value("RSAGENT_USE_SYSTEM_PROXY")
    if "RSAGENT_USE_SYSTEM_PROXY" in environment:
        proxy_enabled = use_system_proxy(environment)
    else:
        proxy_enabled = proxy_value.strip().lower() in {"1", "true", "yes", "on"}

    return ModelConfig(
        model=value("MODEL").strip(),
        base_url=value("OPENAI_BASE_URL").strip(),
        use_system_proxy=proxy_enabled,
        api_key_configured=bool(value("OPENAI_API_KEY").strip()),
    )


def _validated_base_url(value: str) -> str:
    """接口地址为空时允许保存；非空时只接受 http(s)，不让 socks 值卡住保存。"""
    text = value.strip()
    if not text:
        return text
    try:
        parts = urlsplit(text)
    except ValueError as exc:
        raise ValueError("接口地址格式无法解析，请检查后再保存。") from exc
    scheme = parts.scheme.lower()
    if scheme not in {"http", "https"}:
        raise ValueError(
            "接口地址需以 http:// 或 https:// 开头；"
            "socks:// 代理请改用 http://，或关闭“使用系统代理”。"
        )
    if not parts.netloc:
        raise ValueError("接口地址缺少主机名，请检查后再保存。")
    return text


def _secure_permissions(target: Path) -> None:
    """用户配置文件只给当前用户读写；目录尽力收紧到 0700。"""
    try:
        os.chmod(target.parent, 0o700)
    except OSError:
        # 目录权限收紧失败不阻止保存，文件本身的 0600 才是硬要求。
        pass
    try:
        os.chmod(target, 0o600)
    except OSError as exc:
        raise ValueError(f"无法设置配置文件权限：{target}") from exc


def save_model_config(
    *,
    model: str,
    base_url: str,
    api_key: str,
    use_system_proxy: bool,
    env_path: str | Path,
    environ: MutableMapping[str, str] | None = None,
) -> ModelConfig:
    """写入用户配置文件并同步当前进程环境。

    - 空密钥不会覆盖文件中已有的密钥；
    - ``MODEL`` 允许被清空，以便立即禁用对话发送；
    - 新输入的密钥只写入文件和当前进程环境，不出现在任何返回值里。
    """
    target = Path(env_path).expanduser()
    entered_key = api_key.strip()
    updates = {
        "MODEL": model.strip(),
        "OPENAI_BASE_URL": _validated_base_url(base_url),
        "RSAGENT_USE_SYSTEM_PROXY": "1" if use_system_proxy else "0",
    }
    if entered_key:
        updates["OPENAI_API_KEY"] = entered_key

    update_env_file(
        target,
        updates,
        allow_empty={"MODEL", "OPENAI_BASE_URL", "RSAGENT_USE_SYSTEM_PROXY"},
    )
    _secure_permissions(target)

    environment = os.environ if environ is None else environ
    environment["MODEL"] = updates["MODEL"]
    environment["OPENAI_BASE_URL"] = updates["OPENAI_BASE_URL"]
    environment["RSAGENT_USE_SYSTEM_PROXY"] = updates["RSAGENT_USE_SYSTEM_PROXY"]
    if entered_key:
        environment["OPENAI_API_KEY"] = entered_key

    return load_model_config(env_path=target, environ=environment)


def safe_config_error_message(
    exc: BaseException,
    environ: Mapping[str, str] | None = None,
) -> str:
    """把保存错误转成不含密钥的中文说明。"""
    environment = os.environ if environ is None else environ
    message = str(exc).strip() or exc.__class__.__name__
    for name in _SECRET_ENVIRONMENT_NAMES:
        value = environment.get(name, "")
        if value:
            message = message.replace(value, "***")
    message = re.sub(r"sk-[A-Za-z0-9_\-]{6,}", "***", message)
    message = re.sub(
        r"(?i)(api[_-]?key|authorization|token)\s*[:=]\s*\S+",
        r"\1=***",
        message,
    )
    message = re.sub(r"://[^/\s:@]+:[^/\s@]+@", "://***:***@", message)

    lowered = message.lower()
    if "socks" in lowered or ("proxy" in lowered and "scheme" in lowered):
        return (
            "代理地址协议不受支持。请关闭“使用系统代理”，"
            "或把代理地址改为 http:// 后重试。"
        )
    if any("\u4e00" <= character <= "\u9fff" for character in message):
        return message
    return (
        "无法保存模型配置。请检查用户配置目录是否可写、"
        "接口地址与代理设置是否正确。"
    )


__all__ = [
    "ModelConfig",
    "load_model_config",
    "save_model_config",
    "safe_config_error_message",
]
