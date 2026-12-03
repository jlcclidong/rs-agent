"""读取本机已有的 ``.env``，只使用标准库。

桌面启动入口在真正创建窗口前调用本模块；``MainWindow`` 不会自动加载仓库根目录的
``.env``，这样测试可以通过环境变量稳定控制模型可用性。加载时只补充尚未存在的
变量，绝不覆盖调用方或测试已经设置的值，也不会把变量值写入日志或界面。
"""

from __future__ import annotations

import os
from collections.abc import Iterable, MutableMapping
from pathlib import Path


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
