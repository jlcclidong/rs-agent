"""读写工具用到的 JSON 文件。"""

from __future__ import annotations

import json
from pathlib import Path


def load_json(path: str):
    """读取 UTF-8 JSON。文件不存在或内容不是 JSON 时抛出 ValueError。"""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError as exc:
        raise ValueError(f"无法读取 JSON：{path}") from exc
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"JSON 格式不正确：{path}") from exc


def dump_json(path: str, payload) -> str:
    """把对象写成 UTF-8 JSON，并返回路径。"""
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return str(destination)
