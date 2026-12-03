"""报告的内嵌预览与本机默认应用打开入口。

窗口只负责传入已经生成好的 Markdown 文本或路径；本模块不生成报告、不读取
影像、不访问模型。测试可在 offscreen 下构造本对话框并检查正文是否载入，
不会真的弹出外部应用。
"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from rs_agent.desktop.theme import Palette, current_palette


class ReportViewerDialog(QDialog):
    """显示任务报告，并提供用本机默认应用打开的按钮。"""

    def __init__(
        self,
        report_path: str | Path,
        text: str | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._path = Path(report_path).expanduser()
        if text is None:
            text = self._path.read_text(encoding="utf-8")
        self._text = text
        self.setWindowTitle(f"任务报告 · {self._path.name}")
        self.resize(760, 640)
        self.setModal(False)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)
        heading = QLabel(self._path.name, self)
        heading.setObjectName("SectionTitle")
        layout.addWidget(heading)
        path_label = QLabel(str(self._path), self)
        path_label.setStyleSheet(
            f"color: {current_palette().text_muted}; font-size: 11px;"
        )
        path_label.setWordWrap(True)
        path_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.path_label = path_label
        layout.addWidget(path_label)

        self.viewer = QTextBrowser(self)
        self.viewer.setObjectName("ReportViewer")
        self.viewer.setOpenExternalLinks(False)
        if hasattr(self.viewer, "setMarkdown"):
            self.viewer.setMarkdown(self._text)
        else:  # pragma: no cover - 兼容旧版 Qt
            self.viewer.setPlainText(self._text)
        layout.addWidget(self.viewer, 1)

        footer = QHBoxLayout()
        footer.addStretch(1)
        self.open_button = QPushButton("用默认应用打开", self)
        self.open_button.setObjectName("OutlineButton")
        self.open_button.clicked.connect(self.open_external)
        footer.addWidget(self.open_button)
        self.close_button = QPushButton("关闭", self)
        self.close_button.setObjectName("PrimaryButton")
        self.close_button.clicked.connect(self.close)
        footer.addWidget(self.close_button)
        layout.addLayout(footer)

    @property
    def text(self) -> str:
        """报告正文。"""
        return self._text

    def apply_palette(self, palette: Palette) -> None:
        """主题切换时更新路径标签的内联颜色。"""
        self.path_label.setStyleSheet(
            f"color: {palette.text_muted}; font-size: 11px;"
        )

    @property
    def report_path(self) -> Path:
        """报告文件路径。"""
        return self._path

    def open_external(self) -> bool:
        """用本机默认应用打开报告；返回是否成功发起打开请求。"""
        return open_report_with_desktop(self._path)


def open_report_with_desktop(path: str | Path) -> bool:
    """用本机默认应用打开报告，不阻塞界面。"""
    return bool(QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(path).expanduser()))))


# 简短别名，便于窗口或测试调用。
open_report = open_report_with_desktop
