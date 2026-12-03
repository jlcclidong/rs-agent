"""用户外观偏好的本地持久化。

偏好只写入用户配置目录，与任务工作区、项目 ``.env`` 完全分开；真正的默认
路径在仓库之外。测试或便携运行时可用 ``RSAGENT_CONFIG_DIR`` 或显式参数覆盖
配置目录，避免触碰真实用户目录。
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from PySide6.QtCore import QStandardPaths

APPEARANCE_FILENAME = "appearance.json"


def config_directory(config_dir: str | Path | None = None) -> Path:
    """返回外观偏好目录：显式参数优先，其次环境变量，最后用户配置目录。"""
    if config_dir is not None:
        return Path(config_dir).expanduser()
    environment = os.environ.get("RSAGENT_CONFIG_DIR", "").strip()
    if environment:
        return Path(environment).expanduser()
    location = QStandardPaths.writableLocation(QStandardPaths.AppConfigLocation)
    base = Path(location).expanduser() if location else Path.home() / ".config"
    # 某些平台只给通用配置根；统一落到 rs-agent 自己的子目录。
    if base.name not in {"rs-agent", "rsagent"}:
        base = base / "rs-agent"
    return base


def appearance_path(config_dir: str | Path | None = None) -> Path:
    """返回外观偏好文件路径。"""
    return config_directory(config_dir) / APPEARANCE_FILENAME


def load_theme_preference(config_dir: str | Path | None = None) -> str | None:
    """读取上次选择的主题 id；文件缺失、损坏或值非法时返回 ``None``。"""
    path = appearance_path(config_dir)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    value = data.get("theme")
    if not isinstance(value, str):
        return None
    value = value.strip()
    return value or None


def save_theme_preference(
    theme_id: str, config_dir: str | Path | None = None
) -> Path:
    """把主题 id 写入用户配置目录，并返回偏好文件路径。"""
    path = appearance_path(config_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps({"theme": str(theme_id)}, ensure_ascii=False, indent=2) + "\n"
    # 先写临时文件再替换，避免进程中断留下半个 JSON。
    temporary = path.with_name(f"{path.name}.tmp")
    temporary.write_text(payload, encoding="utf-8")
    temporary.replace(path)
    return path
