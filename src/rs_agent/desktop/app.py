"""rs-agent 桌面工作站启动入口。

没有 ``MODEL`` 或网络时也能启动。``--smoke-test`` 只创建窗口、处理一次事件
并返回，适合在 ``QT_QPA_PLATFORM=offscreen`` 下做无人值守冒烟。
"""

from __future__ import annotations

import sys
from pathlib import Path

USAGE = """rs-agent 桌面影像工作站（第一阶段）

用法：
  rs-agent-desktop                 启动窗口
  rs-agent-desktop 影像.tif        启动并打开指定 GeoTIFF
  rs-agent-desktop --smoke-test    创建窗口后立即退出，用于无显示器冒烟
  rs-agent-desktop --help          显示本帮助

环境变量：
  QT_QPA_PLATFORM=offscreen        无显示器时使用离屏平台插件

本阶段只提供任务、图层、元数据与快视图，不调用模型。
"""


def main(argv: list[str] | None = None) -> int:
    """启动桌面窗口，返回进程退出码。"""
    arguments = list(sys.argv[1:] if argv is None else argv)
    if "--help" in arguments or "-h" in arguments:
        print(USAGE)
        return 0
    if "--version" in arguments:
        from rs_agent import __version__

        print(__version__)
        return 0

    smoke_test = "--smoke-test" in arguments
    image_path: Path | None = None
    for argument in arguments:
        if argument.startswith("-"):
            continue
        image_path = Path(argument).expanduser()
        break

    try:
        from PySide6.QtWidgets import QApplication
    except ImportError:
        print(
            "未安装 PySide6。请执行：pip install -e '.[desktop]'",
            file=sys.stderr,
        )
        return 1

    from rs_agent.desktop.main_window import MainWindow
    from rs_agent.desktop.theme import apply_application_style

    app = QApplication.instance() or QApplication([sys.argv[0]])
    app.setApplicationName("rs-agent")
    app.setApplicationDisplayName("rs-agent 影像工作站")
    app.setOrganizationName("rs-agent")
    apply_application_style(app)

    window = MainWindow()
    window.show()
    if image_path is not None:
        try:
            window.open_raster(image_path)
        except (OSError, ValueError) as exc:
            print(f"无法打开影像：{exc}", file=sys.stderr)

    if smoke_test:
        app.processEvents()
        window.close()
        return 0
    return app.exec()


if __name__ == "__main__":  # pragma: no cover - 入口脚本
    raise SystemExit(main())
