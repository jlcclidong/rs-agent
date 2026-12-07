"""读取本机已有的 ``.env``，只使用标准库。

桌面启动入口在真正创建窗口前调用本模块；``MainWindow`` 不会自动加载仓库根目录的
``.env``，这样测试可以通过环境变量稳定控制模型可用性。加载时只补充尚未存在的
变量，绝不覆盖调用方或测试已经设置的值，也不会把变量值写入日志或界面。
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterable, Mapping, MutableMapping
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

PROXY_ENVIRONMENT_NAMES = (
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "ALL_PROXY",
    "http_proxy",
    "https_proxy",
    "all_proxy",
)


def parse_env_text(text: str) -> dict[str, str]:
    """解析常见 ``KEY=VALUE`` 行，支持 export、引号和行尾注释。"""
    values: dict[str, str] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].lstrip()
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if not key or not all(character.isalnum() or character == "_" for character in key):
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            quote = value[0]
            value = value[1:-1]
            if quote == '"':
                value = (
                    value.replace("\\n", "\n")
                    .replace("\\t", "\t")
                    .replace('\\"', '"')
                    .replace("\\\\", "\\")
                )
        else:
            # 未加引号时，只把“空白 + #”视为注释，避免截断 URL 中的片段。
            comment = value.find(" #")
            if comment >= 0:
                value = value[:comment].strip()
        values[key] = value
    return values


def load_env_file(
    path: str | Path,
    environ: MutableMapping[str, str] | None = None,
) -> bool:
    """读取一个 ``.env`` 并只补充缺失变量。

    Returns:
        文件存在且成功读取时为 True，否则为 False。
    """
    environment = os.environ if environ is None else environ
    candidate = Path(path).expanduser()
    if not candidate.is_file():
        return False
    try:
        text = candidate.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return False
    for key, value in parse_env_text(text).items():
        if key not in environment:
            environment[key] = value
    return True


def env_candidates() -> list[Path]:
    """按当前工作目录、仓库/项目根目录的顺序列出候选 ``.env``。"""
    candidates = [Path.cwd() / ".env"]
    project_root = Path(__file__).resolve().parents[3]
    candidates.append(project_root / ".env")
    unique: list[Path] = []
    seen: set[Path] = set()
    for candidate in candidates:
        try:
            resolved = candidate.resolve()
        except OSError:
            resolved = candidate
        if resolved in seen:
            continue
        seen.add(resolved)
        unique.append(candidate)
    return unique


def load_local_env(
    paths: Iterable[str | Path] | None = None,
    environ: MutableMapping[str, str] | None = None,
) -> list[Path]:
    """按顺序加载本机 ``.env``，返回实际读取到的文件路径。

    Args:
        paths: 可选候选文件列表；省略时使用 :func:`env_candidates`。
        environ: 可选目标环境映射；省略时写入 ``os.environ``。
    """
    environment = os.environ if environ is None else environ
    selected = list(paths) if paths is not None else env_candidates()
    loaded: list[Path] = []
    for path in selected:
        if load_env_file(path, environment):
            loaded.append(Path(path))
    return loaded


def project_env_path() -> Path:
    """返回项目根目录下的 ``.env`` 路径。

    设置对话框只修改这个项目本地文件；该文件已在 ``.gitignore`` 中忽略。
    """
    return Path(__file__).resolve().parents[3] / ".env"


def _format_env_value(value: str) -> str:
    """把值写成可与 :func:`parse_env_text` 往返的简单形式。"""
    if not value:
        return ""
    if any(character.isspace() for character in value) or "#" in value:
        escaped = value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
        return f'"{escaped}"'
    return value


def update_env_file(
    path: str | Path,
    updates: Mapping[str, str],
    *,
    allow_empty: Iterable[str] = (),
) -> Path:
    """只更新指定键，保留 ``.env`` 中其它行与注释。

    默认跳过空值，方便设置对话框在用户留空密钥时保留原密钥；
    ``allow_empty`` 中的键允许写成空值，用于明确清空模型标识。
    """
    target = Path(path).expanduser()
    mutable_empty = set(allow_empty)
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        original = target.read_text(encoding="utf-8") if target.exists() else ""
    except (OSError, UnicodeError) as exc:
        raise ValueError(f"无法读取现有 .env：{target}（{exc}）") from exc

    lines = original.splitlines()
    for key, value in updates.items():
        if not value and key not in mutable_empty:
            continue
        pattern = re.compile(
            rf"^(?P<indent>\s*)(?P<export>export\s+)?{re.escape(key)}\s*="
        )
        replacement = f"{key}={_format_env_value(value)}"
        replaced = False
        for index, line in enumerate(lines):
            match = pattern.match(line)
            if match is None:
                continue
            if match.group("export"):
                replacement = f"export {replacement}"
            lines[index] = replacement
            replaced = True
            break
        if not replaced:
            lines.append(replacement)

    text = "\n".join(lines)
    if text and not text.endswith("\n"):
        text += "\n"
    temporary = target.with_name(f".{target.name}.tmp")
    try:
        temporary.write_text(text, encoding="utf-8")
        os.replace(temporary, target)
    except OSError as exc:
        raise ValueError(f"无法写入 .env：{target}（{exc}）") from exc
    return target


def use_system_proxy(environ: Mapping[str, str] | None = None) -> bool:
    """是否允许模型请求使用系统代理；默认关闭。"""
    environment = os.environ if environ is None else environ
    value = environment.get("RSAGENT_USE_SYSTEM_PROXY", "").strip().lower()
    return value in {"1", "true", "yes", "on"}


def detect_proxy_environment(
    environ: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """返回当前环境里真实存在、且已规范化的代理变量。

    只读取既有代理变量，不猜测桌面系统设置。返回空字典表示没有可注入的
    代理；调用方应据此诚实提示，而不是把开关显示成已经生效。值里可能含
    账号密码，调用方不得打印或写入日志。
    """
    environment = os.environ if environ is None else environ
    values: dict[str, str] = {}
    for name in PROXY_ENVIRONMENT_NAMES:
        value = str(environment.get(name, "") or "").strip()
        if value:
            values[name] = normalize_proxy_url(value)
    return values


def normalize_proxy_url(url: str) -> str:
    """把 httpx 默认不支持的 socks 代理改成同主机同端口的 http 代理。

    ``socks://127.0.0.1:7890/`` 会变成 ``http://127.0.0.1:7890/``；
    其它 scheme 和无法解析的值原样返回，避免破坏合法配置。
    """
    text = url.strip()
    if not text:
        return text
    try:
        parts = urlsplit(text)
    except ValueError:
        return text
    scheme = parts.scheme.lower()
    if not scheme.startswith("socks"):
        return text
    return urlunsplit(
        (
            "http",
            parts.netloc,
            parts.path,
            parts.query,
            parts.fragment,
        )
    )
