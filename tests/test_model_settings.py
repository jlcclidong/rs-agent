"""无 Qt 模型配置：用户目录落盘、权限、空密钥与清空 MODEL。"""

from __future__ import annotations

import stat
from pathlib import Path

from rs_agent.desktop.model_settings import (
    load_model_config,
    safe_config_error_message,
    save_model_config,
)


def test_save_writes_private_file_and_summary_has_no_key(tmp_path: Path) -> None:
    env_path = tmp_path / "config" / "model.env"
    config = save_model_config(
        model="fake:model",
        base_url="https://example.invalid/v1",
        api_key="sk-test-old",
        use_system_proxy=True,
        env_path=env_path,
        environ={},
    )

    assert env_path.is_file()
    assert stat.S_IMODE(env_path.stat().st_mode) == 0o600
    assert stat.S_IMODE(env_path.parent.stat().st_mode) == 0o700
    assert config.configured is True
    assert config.api_key_configured is True
    assert "sk-test-old" not in str(config.as_summary())
    assert "sk-test-old" not in str(config.as_dialog_payload())


def test_blank_key_keeps_existing_key_but_model_can_be_cleared(tmp_path: Path) -> None:
    env_path = tmp_path / "config" / "model.env"
    save_model_config(
        model="fake:first",
        base_url="https://example.invalid/v1",
        api_key="sk-test-old",
        use_system_proxy=False,
        env_path=env_path,
        environ={},
    )
    original_key_length = len("sk-test-old")

    saved = save_model_config(
        model="",
        base_url="",
        api_key="",
        use_system_proxy=False,
        env_path=env_path,
        environ={},
    )

    text = env_path.read_text(encoding="utf-8")
    assert "OPENAI_API_KEY=sk-test-old" in text
    assert "MODEL=\n" in text
    assert saved.configured is False
    assert saved.api_key_configured is True
    assert saved.api_key_configured is bool(original_key_length)


def test_process_environment_wins_over_file(tmp_path: Path) -> None:
    env_path = tmp_path / "model.env"
    save_model_config(
        model="fake:file",
        base_url="https://file.invalid/v1",
        api_key="sk-test-old",
        use_system_proxy=False,
        env_path=env_path,
        environ={},
    )

    loaded = load_model_config(
        env_path=env_path,
        environ={"MODEL": "fake:env", "OPENAI_BASE_URL": "https://env.invalid/v1"},
    )

    assert loaded.model == "fake:env"
    assert loaded.base_url == "https://env.invalid/v1"
    assert loaded.api_key_configured is True


def test_invalid_proxy_like_base_url_reports_chinese_without_key(tmp_path: Path) -> None:
    try:
        save_model_config(
            model="fake:model",
            base_url="socks://127.0.0.1:7890/",
            api_key="sk-test-old",
            use_system_proxy=True,
            env_path=tmp_path / "model.env",
            environ={"OPENAI_API_KEY": "sk-test-old"},
        )
    except ValueError as exc:
        message = safe_config_error_message(exc, {"OPENAI_API_KEY": "sk-test-old"})
    else:  # pragma: no cover - 防御性分支
        raise AssertionError("socks:// 接口地址应被拒绝")

    assert "sk-test-old" not in message
    assert "http" in message
    assert any("\u4e00" <= character <= "\u9fff" for character in message)
