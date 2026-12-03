"""模型配置对话框：把模型、接口地址、密钥与代理开关写入项目本地 ``.env``。

对话框只显示「已配置/未配置」，不会把已保存的完整密钥回填到密码框。
真正加载 ``.env`` 仍由 ``app.main`` 完成；保存成功后只更新当前进程环境，
因此 ``MainWindow`` 的默认构造函数依旧不会偷偷读取仓库文件。
"""

from __future__ import annotations

import os
from collections.abc import Mapping, MutableMapping
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QVBoxLayout,
    QWidget,
)

from rs_agent.desktop.env import (
    parse_env_text,
    project_env_path,
    update_env_file,
    use_system_proxy,
)

@dataclass(frozen=True)
class ModelSettings:
    """对话框中可安全展示的模型配置摘要（不含密钥明文）。"""

    model: str
    base_url: str
    use_system_proxy: bool
    api_key_configured: bool


def _read_env_values(path: Path) -> dict[str, str]:
    """读取设置文件；不存在或不可读时视为空。"""
    try:
        if not path.is_file():
            return {}
        return parse_env_text(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError):
        return {}


def load_model_settings(
    *,
    env_path: str | Path | None = None,
    environ: Mapping[str, str] | None = None,
) -> ModelSettings:
    """读取当前进程环境与项目 ``.env`` 中的非敏感配置摘要。"""
    environment = os.environ if environ is None else environ
    file_values = _read_env_values(
        Path(env_path).expanduser() if env_path is not None else project_env_path()
    )

    def value(key: str) -> str:
        if key in environment:
            return str(environment.get(key, ""))
        return str(file_values.get(key, ""))

    proxy_value = value("RSAGENT_USE_SYSTEM_PROXY")
    proxy_enabled = (
        use_system_proxy(environment)
        if "RSAGENT_USE_SYSTEM_PROXY" in environment
        else proxy_value.strip().lower() in {"1", "true", "yes", "on"}
    )
    return ModelSettings(
        model=value("MODEL").strip(),
        base_url=value("OPENAI_BASE_URL").strip(),
        use_system_proxy=proxy_enabled,
        api_key_configured=bool(value("OPENAI_API_KEY").strip()),
    )


def save_model_settings(
    *,
    model: str,
    base_url: str,
    api_key: str,
    use_proxy: bool,
    env_path: str | Path | None = None,
    environ: MutableMapping[str, str] | None = None,
) -> Path:
    """保存到项目本地 ``.env``，并同步当前进程环境。

    空密钥不会覆盖已有密钥；模型标识允许被清空，以便立即禁用对话发送。
    """
    target = Path(env_path).expanduser() if env_path is not None else project_env_path()
    updates = {
        "MODEL": model.strip(),
        "OPENAI_BASE_URL": base_url.strip(),
        "RSAGENT_USE_SYSTEM_PROXY": "1" if use_proxy else "0",
    }
    entered_key = api_key.strip()
    if entered_key:
        updates["OPENAI_API_KEY"] = entered_key

    update_env_file(
        target,
        updates,
        allow_empty={"MODEL", "OPENAI_BASE_URL", "RSAGENT_USE_SYSTEM_PROXY"},
    )

    environment = os.environ if environ is None else environ
    environment["MODEL"] = model.strip()
    environment["OPENAI_BASE_URL"] = base_url.strip()
    environment["RSAGENT_USE_SYSTEM_PROXY"] = "1" if use_proxy else "0"
    if entered_key:
        environment["OPENAI_API_KEY"] = entered_key
    return target


class ModelSettingsDialog(QDialog):
    """一次性编辑模型标识、接口地址、密钥与系统代理开关。"""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        env_path: str | Path | None = None,
        environ: MutableMapping[str, str] | None = None,
    ) -> None:
        super().__init__(parent)
        self._env_path = (
            Path(env_path).expanduser() if env_path is not None else project_env_path()
        )
        self._environ = os.environ if environ is None else environ
        self._settings = load_model_settings(
            env_path=self._env_path, environ=self._environ
        )

        self.setObjectName("SettingsDialog")
        self.setWindowTitle("模型配置")
        self.setModal(True)
        self.resize(520, 260)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 14)
        layout.setSpacing(10)

        title = QLabel("模型与接口", self)
        title.setObjectName("SectionTitle")
        layout.addWidget(title)

        hint = QLabel(
            "保存到项目本地 .env（不会入库）。密钥只显示“已配置/未配置”，"
            "留空则保持原密钥。",
            self,
        )
        hint.setObjectName("SettingsHint")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        form = QFormLayout()
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(9)
        self.model_edit = QLineEdit(self._settings.model, self)
        self.model_edit.setPlaceholderText("例如 openai:gpt-4.1")
        self.model_edit.setToolTip("写入 MODEL；留空会禁用对话发送，但其它功能仍可用。")
        form.addRow("模型标识", self.model_edit)

        self.base_url_edit = QLineEdit(self._settings.base_url, self)
        self.base_url_edit.setPlaceholderText("例如 https://example.invalid/v1")
        self.base_url_edit.setToolTip("写入 OPENAI_BASE_URL；使用 OpenAI 兼容接口时填写。")
        form.addRow("接口地址", self.base_url_edit)

        self.api_key_edit = QLineEdit(self)
        self.api_key_edit.setEchoMode(QLineEdit.Password)
        self.api_key_edit.setPlaceholderText(
            "已保存，留空则保持不变"
            if self._settings.api_key_configured
            else "未配置，请输入接口密钥"
        )
        self.api_key_edit.setToolTip("密钥写入 OPENAI_API_KEY，不会明文回显或显示在日志中。")
        form.addRow("密钥", self.api_key_edit)

        self.proxy_check = QCheckBox("使用系统代理", self)
        self.proxy_check.setChecked(self._settings.use_system_proxy)
        self.proxy_check.setToolTip(
            "默认关闭。火山等国内接口通常不需要代理；启用时 socks:// 会自动改写为 http://。"
        )
        form.addRow("代理", self.proxy_check)
        layout.addLayout(form)

        self.path_label = QLabel(f"配置文件：{self._env_path}", self)
        self.path_label.setObjectName("SettingsHint")
        self.path_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(self.path_label)
        layout.addStretch(1)

        self.buttons = QDialogButtonBox(
            QDialogButtonBox.Ok | QDialogButtonBox.Cancel, parent=self
        )
        self.buttons.button(QDialogButtonBox.Ok).setText("保存")
        self.buttons.button(QDialogButtonBox.Cancel).setText("取消")
        self.buttons.accepted.connect(self._save)
        self.buttons.rejected.connect(self.reject)
        layout.addWidget(self.buttons)

    def _save(self) -> None:
        """保存设置；失败时用中文对话框说明并保持窗口打开。"""
        try:
            save_model_settings(
                model=self.model_edit.text(),
                base_url=self.base_url_edit.text(),
                api_key=self.api_key_edit.text(),
                use_proxy=self.proxy_check.isChecked(),
                env_path=self._env_path,
                environ=self._environ,
            )
        except (OSError, ValueError) as exc:
            QMessageBox.warning(self, "无法保存模型配置", str(exc))
            return
        self.api_key_edit.clear()
        self.accept()


# 兼容更短的导入名，便于外部脚本或测试直接引用。
SettingsDialog = ModelSettingsDialog
