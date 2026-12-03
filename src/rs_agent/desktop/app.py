"""rs-agent 桌面工作站启动入口。

没有 ``MODEL`` 或网络时也能启动，只禁用右侧对话；任务、图层、快视图、导出、
指数、正射、配准、大气校正与任务报告仍可用。``--smoke-test`` 只创建窗口、处理一次事件并返回，适合在
``QT_QPA_PLATFORM=offscreen`` 下做无人值守冒烟。本机 ``.env`` 只在这里加载，
``MainWindow`` 测试不会偷偷读取仓库配置。
"""

from __future__ import annotations

import atexit
import glob
import os
import shutil
import sys
import tempfile
from collections.abc import MutableMapping
from pathlib import Path

from rs_agent.desktop.env import load_local_env

USAGE = """rs-agent 桌面影像工作站（第四阶段）

用法：
  rs-agent-desktop                 启动窗口
  rs-agent-desktop 影像.tif        启动并打开指定 GeoTIFF
  rs-agent-desktop --smoke-test    创建窗口后立即退出，用于无显示器冒烟
  rs-agent-desktop --help          显示本帮助

说明：
  「处理 → 计算指数 / NDVI…」可选 NDVI、NDWI、EVI、SAVI；先指定输入角色，
  系统会预检网格；不一致时询问重采样方向，整数影像先引导辐射定标，
  再写出到任务 results/。没有 MODEL 也能使用。
  「大气校正 / 正射 / 配准」按统一算法登记表启动，并在后台线程调用已有工具。
  「生成报告…」把任务报告写入 reports/，可在内嵌预览或本机默认应用中打开。
  6S 当前平台不可用时会明确提示，不伪造系数。
  配置 MODEL 后可在右侧「对话」中让助手调用已注册工具；回复在后台线程生成。
  本机 .env 只在这里读取，且不会覆盖已有环境变量。

环境变量：
  MODEL                            Pydantic AI 模型标识
  OPENAI_BASE_URL / OPENAI_API_KEY 使用 OpenAI 兼容接口时的地址与密钥
  RSAGENT_USE_SYSTEM_PROXY=0/1     是否让模型请求使用系统代理，默认 0
  QT_IM_MODULE                     中文输入法模块；未设置时自动检测 fcitx5/fcitx/ibus
  QT_QPA_PLATFORM=offscreen        无显示器时使用离屏平台插件
"""

_PLUGIN_SUBDIRECTORY = "platforminputcontexts"
_INPUT_CONTEXT_PLUGINS = {
    "fcitx5": "libfcitx5platforminputcontextplugin.so",
    "fcitx": "libfcitxplatforminputcontextplugin.so",
    "ibus": "libibusplatforminputcontextplugin.so",
    "compose": "libcomposeplatforminputcontextplugin.so",
}
_INPUT_METHOD_COMMANDS = {
    "fcitx5": "fcitx5",
    "fcitx": "fcitx",
    "ibus": "ibus-daemon",
}
_SYSTEM_PLUGIN_PATTERNS = (
    "/usr/lib/*/qt6/plugins/platforminputcontexts",
    "/usr/lib64/qt6/plugins/platforminputcontexts",
    "/usr/lib/qt6/plugins/platforminputcontexts",
    "/usr/local/lib/qt6/plugins/platforminputcontexts",
    "/usr/lib/*/qt5/plugins/platforminputcontexts",
    "/usr/lib64/qt5/plugins/platforminputcontexts",
    "/usr/lib/qt5/plugins/platforminputcontexts",
    "/usr/local/lib/qt5/plugins/platforminputcontexts",
)
_private_plugin_root: Path | None = None


def _pyside_plugin_directory() -> Path | None:
    """返回 PySide6 自带的 Qt 插件目录；未安装 PySide6 时返回 None。"""
    try:
        import PySide6
    except ImportError:
        return None
    location = getattr(PySide6, "__file__", None)
    if not location:
        return None
    return Path(location).resolve().parent / "Qt" / "plugins" / _PLUGIN_SUBDIRECTORY


def _candidate_plugin_directories(
    environment: MutableMapping[str, str],
) -> list[Path]:
    """列出 PySide6、系统 Qt 与已有 QT_PLUGIN_PATH 下的输入法插件目录。"""
    candidates: list[Path] = []
    pyside_directory = _pyside_plugin_directory()
    if pyside_directory is not None:
        candidates.append(pyside_directory)
    for pattern in _SYSTEM_PLUGIN_PATTERNS:
        candidates.extend(Path(match) for match in glob.glob(pattern))
    for entry in environment.get("QT_PLUGIN_PATH", "").split(os.pathsep):
        if not entry:
            continue
        base = Path(entry).expanduser()
        candidates.append(
            base if base.name == _PLUGIN_SUBDIRECTORY else base / _PLUGIN_SUBDIRECTORY
        )

    unique: list[Path] = []
    seen: set[Path] = set()
    for directory in candidates:
        try:
            resolved = directory.resolve()
        except OSError:
            continue
        if resolved in seen or not resolved.is_dir():
            continue
        seen.add(resolved)
        unique.append(resolved)
    return unique


def _find_input_context_plugin(
    module: str, environment: MutableMapping[str, str]
) -> Path | None:
    """查找指定 Qt 平台输入法插件的实际文件。"""
    filename = _INPUT_CONTEXT_PLUGINS.get(module)
    if filename is None:
        return None
    for directory in _candidate_plugin_directories(environment):
        candidate = directory / filename
        if candidate.is_file():
            return candidate.resolve()
    return None


def _command_available(name: str, environment: MutableMapping[str, str]) -> bool:
    """不依赖 PATH 是否完整，检查命令是否存在于常见系统目录。"""
    path = environment.get("PATH")
    try:
        found = shutil.which(name, path=path) if path is not None else shutil.which(name)
    except TypeError:  # 兼容测试里只接受一个参数的 which 替身
        found = shutil.which(name)
    if found:
        return True
    for directory in ("/usr/bin", "/usr/local/bin", "/bin", "/snap/bin"):
        candidate = Path(directory) / name
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return True
    return False


def _module_available(module: str, environment: MutableMapping[str, str]) -> bool:
    """模块名有对应插件，或至少存在对应输入法守护进程。"""
    if _find_input_context_plugin(module, environment) is not None:
        return True
    command = _INPUT_METHOD_COMMANDS.get(module)
    return bool(command and _command_available(command, environment))


def _ensure_plugin_search_path(
    environment: MutableMapping[str, str], module: str
) -> None:
    """让 Qt 在只增加 ``platforminputcontexts`` 的前提下找到系统输入法插件。

    PySide6 自带插件目录没有 fcitx5，而系统 Qt6 目录里可能有。这里不覆盖
    PySide6 的平台插件，只把目标插件软链到一个私有根目录的
    ``platforminputcontexts/`` 下，再把该私有根追加到 ``QT_PLUGIN_PATH``。
    """
    plugin = _find_input_context_plugin(module, environment)
    if plugin is None:
        return
    pyside_directory = _pyside_plugin_directory()
    if pyside_directory is not None and plugin.parent == pyside_directory.resolve():
        return
    for entry in environment.get("QT_PLUGIN_PATH", "").split(os.pathsep):
        if not entry:
            continue
        base = Path(entry).expanduser().resolve()
        directory = base if base.name == _PLUGIN_SUBDIRECTORY else base / _PLUGIN_SUBDIRECTORY
        if directory == plugin.parent:
            return

    global _private_plugin_root
    if _private_plugin_root is None or not _private_plugin_root.is_dir():
        _private_plugin_root = Path(tempfile.mkdtemp(prefix="rs-agent-qtplugins-"))
        atexit.register(shutil.rmtree, _private_plugin_root, ignore_errors=True)
    target_directory = _private_plugin_root / _PLUGIN_SUBDIRECTORY
    target_directory.mkdir(parents=True, exist_ok=True)
    link = target_directory / plugin.name
    try:
        if link.is_symlink() or link.exists():
            if link.resolve() != plugin:
                link.unlink()
                link.symlink_to(plugin)
        else:
            link.symlink_to(plugin)
    except OSError:
        # 某些文件系统不允许软链，运行时复制一份插件即可；不会进入仓库。
        shutil.copy2(plugin, link)

    entries = [
        entry
        for entry in environment.get("QT_PLUGIN_PATH", "").split(os.pathsep)
        if entry
    ]
    root_text = str(_private_plugin_root)
    if root_text not in entries:
        environment["QT_PLUGIN_PATH"] = os.pathsep.join([root_text, *entries])


def ensure_input_method_module(
    environ: MutableMapping[str, str] | None = None,
) -> str | None:
    """在创建 ``QApplication`` 前为 Linux 桌面选择并写入可用的 Qt 输入法模块。

    优先使用用户已明确设置的 ``QT_IM_MODULE``，但若写成无效的旧名 ``fcitx``
    而本机只有 fcitx5 插件，则改为 ``fcitx5``。未设置时同时参考
    ``XMODIFIERS``、命令绝对路径以及已安装的 Qt 插件文件，避免 PATH 或
    ``XMODIFIERS`` 缺失时什么都不写。选定后还会让 Qt 找到系统的 fcitx5 插件。
    """
    environment = os.environ if environ is None else environ
    configured = environment.get("QT_IM_MODULE", "").strip()
    if configured:
        chosen = configured
        if (
            configured == "fcitx"
            and not _module_available("fcitx", environment)
            and _module_available("fcitx5", environment)
        ):
            chosen = "fcitx5"
        environment["QT_IM_MODULE"] = chosen
        _ensure_plugin_search_path(environment, chosen)
        return chosen

    xmodifiers = environment.get("XMODIFIERS", "").lower()
    if "fcitx" in xmodifiers:
        candidates = ["fcitx5", "fcitx"]
    elif "ibus" in xmodifiers:
        candidates = ["ibus"]
    else:
        candidates = ["fcitx5", "fcitx", "ibus"]

    chosen: str | None = None
    for module in candidates:
        if _module_available(module, environment):
            chosen = module
            break
    if chosen is None and sys.platform.startswith("linux"):
        # 保证正常启动时进程环境里一定有可用模块；compose 由 PySide6 自带。
        chosen = "compose" if _module_available("compose", environment) else "fcitx5"
    if chosen is None:
        return None

    environment["QT_IM_MODULE"] = chosen
    _ensure_plugin_search_path(environment, chosen)
    return chosen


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

    # 只在真正启动窗口前加载本机 .env；help/version 和窗口构造不读取仓库文件。
    load_local_env()

    smoke_test = "--smoke-test" in arguments
    image_path: Path | None = None
    for argument in arguments:
        if argument.startswith("-"):
            continue
        image_path = Path(argument).expanduser()
        break

    # 必须在 QApplication 创建前决定输入法模块，否则 Qt 会错过平台输入法插件。
    ensure_input_method_module()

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
