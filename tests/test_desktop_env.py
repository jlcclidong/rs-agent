"""标准库 .env 解析与加载隔离测试。"""

from __future__ import annotations

from pathlib import Path

from rs_agent.desktop.env import load_env_file, load_local_env, parse_env_text


def test_parse_env_text_supports_export_quotes_and_comments() -> None:
    """标准库解析器支持常见写法，且不把注释带进值。"""
    values = parse_env_text(
        """
        # 注释行
        export MODEL=openai:test-model
        OPENAI_BASE_URL="https://example.invalid/v1"
        OPENAI_API_KEY='placeholder-token'
        PLAIN=value # 行尾注释
        """
    )

    assert values["MODEL"] == "openai:test-model"
    assert values["OPENAI_BASE_URL"] == "https://example.invalid/v1"
    assert values["OPENAI_API_KEY"] == "placeholder-token"
    assert values["PLAIN"] == "value"


def test_load_env_file_only_fills_missing_values(tmp_path: Path) -> None:
    """已存在的环境变量优先，加载 .env 不会覆盖调用方设置。"""
    path = tmp_path / ".env"
    path.write_text(
        "MODEL=from-file\nOPENAI_API_KEY=placeholder-token\n", encoding="utf-8"
    )
    environment = {"MODEL": "already-set"}

    assert load_env_file(path, environment) is True
    assert environment["MODEL"] == "already-set"
    assert environment["OPENAI_API_KEY"] == "placeholder-token"


def test_load_local_env_returns_loaded_paths(tmp_path: Path) -> None:
    """显式传入候选路径时只读取存在的文件。"""
    first = tmp_path / "first.env"
    second = tmp_path / "missing.env"
    first.write_text("MODEL=fake:test\n", encoding="utf-8")
    environment: dict[str, str] = {}

    loaded = load_local_env([first, second], environment)

    assert loaded == [first]
    assert environment == {"MODEL": "fake:test"}
