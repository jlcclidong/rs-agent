"""桌面层对 6S 可用性的判断。

捆绑的 6SV 1.1 只保证 Linux x86_64 可执行。这里不运行 6S、不生成任何
系数，只回答当前平台是否可用、用户是否提供了自备程序，并给出可直接显示
在界面和报告里的中文原因。调用方在不可用时必须停止，不能伪造 xa/xb/xc。
"""

from __future__ import annotations

import platform as _platform
import shutil
from dataclasses import dataclass
from pathlib import Path

_SIXS_VENDOR = (
    Path(__file__).resolve().parents[1]
    / "rs_algorithms"
    / "vendor"
    / "sixs"
    / "linux-x86_64"
)

UNAVAILABLE_PHRASE = "当前平台不可用 / 需自备 6S"
UNAVAILABLE_MESSAGE = (
    UNAVAILABLE_PHRASE
    + "：捆绑的 6S 可执行文件仅适用于 Linux x86_64。请自行编译 6SV，"
    "或把 sixsV1.1 放到 PATH，或在桌面流程中指定自备可执行文件。"
)
SUPPORTED_SYSTEM = "Linux"
SUPPORTED_MACHINES = {"x86_64", "AMD64"}


class SixsUnavailableError(RuntimeError):
    """6S 在当前平台不可用，或用户指定的程序不存在。"""


@dataclass(frozen=True)
class SixsAvailability:
    """一次 6S 可用性检查的结果。"""

    available: bool
    message: str
    system: str
    machine: str
    source: str = ""
    executable: str | None = None
    bundled_path: str | None = None

    def __bool__(self) -> bool:
        """便于 ``if check_sixs_availability():`` 的写法。"""
        return self.available

    @property
    def reason(self) -> str:
        """可用或不可用的中文原因。"""
        return self.message

    @property
    def status_text(self) -> str:
        """界面状态行的短文本。"""
        if self.available:
            return f"6S 可用（{self.source or '已找到可执行文件'}）"
        return self.message

    def to_dict(self) -> dict[str, object]:
        """转换成报告或测试可读取的普通字典。"""
        return {
            "available": self.available,
            "message": self.message,
            "system": self.system,
            "machine": self.machine,
            "source": self.source,
            "executable": self.executable,
            "bundled_path": self.bundled_path,
        }


def default_bundled_path() -> Path:
    """返回仓库内捆绑 6S 的默认路径（只做路径定位，不运行 6S）。"""
    return _SIXS_VENDOR / "sixs"


def _default_bundled_path() -> Path:
    """便于测试替换的捆绑路径入口。"""
    return default_bundled_path()


def _default_which(name: str) -> str | None:
    """在 PATH 中查找 6S；测试可以注入自己的实现。"""
    return shutil.which(name)


def check_sixs_availability(
    *,
    executable: str | None = None,
    system: str | None = None,
    machine: str | None = None,
    bundled_path: str | Path | None = None,
    path_lookup: object | None = None,
) -> SixsAvailability:
    """检查 6S 是否可用，不执行 6S，也不返回任何伪造系数。

    Args:
        executable: 用户自备的 6S 程序路径。
        system: 覆盖当前系统名，测试可注入 ``Windows``。
        machine: 覆盖当前机器架构，测试可注入 ``aarch64``。
        bundled_path: 覆盖捆绑程序路径。
        path_lookup: 接收程序名、返回路径或 None 的可调用对象，默认查 PATH。

    Returns:
        可用性结果；不可用时 ``message`` 一定包含「当前平台不可用 / 需自备 6S」。
    """
    chosen_system = str(system if system is not None else _platform.system())
    chosen_machine = str(machine if machine is not None else _platform.machine())
    bundled = Path(bundled_path) if bundled_path is not None else _default_bundled_path()
    lookup = path_lookup if callable(path_lookup) else _default_which

    if executable and str(executable).strip():
        candidate = Path(str(executable)).expanduser()
        if candidate.is_file():
            return SixsAvailability(
                available=True,
                message="6S 可用：使用用户指定的可执行文件。",
                system=chosen_system,
                machine=chosen_machine,
                source="用户自备路径",
                executable=str(candidate),
                bundled_path=str(bundled),
            )
        return SixsAvailability(
            available=False,
            message=(
                UNAVAILABLE_PHRASE
                + f"：指定的 6S 可执行文件不存在（{candidate}）。"
                "请重新指定路径，或自行编译并把 sixsV1.1 放到 PATH。"
            ),
            system=chosen_system,
            machine=chosen_machine,
            source="用户自备路径",
            executable=str(candidate),
            bundled_path=str(bundled),
        )

    if chosen_system == SUPPORTED_SYSTEM and chosen_machine in SUPPORTED_MACHINES:
        if bundled.is_file():
            return SixsAvailability(
                available=True,
                message="6S 可用：使用仓库捆绑的 Linux x86_64 程序。",
                system=chosen_system,
                machine=chosen_machine,
                source="仓库捆绑程序",
                executable=str(bundled),
                bundled_path=str(bundled),
            )

    for name in ("sixsV1.1", "sixsV1.1.exe", "sixs"):
        found = lookup(name)
        if found:
            return SixsAvailability(
                available=True,
                message="6S 可用：在 PATH 中找到用户自备程序。",
                system=chosen_system,
                machine=chosen_machine,
                source=f"PATH · {Path(str(found)).name}",
                executable=str(found),
                bundled_path=str(bundled),
            )

    return SixsAvailability(
        available=False,
        message=UNAVAILABLE_MESSAGE,
        system=chosen_system,
        machine=chosen_machine,
        source="",
        executable=None,
        bundled_path=str(bundled),
    )


def ensure_sixs_available(
    executable: str | None = None,
    *,
    system: str | None = None,
    machine: str | None = None,
    bundled_path: str | Path | None = None,
    path_lookup: object | None = None,
) -> SixsAvailability:
    """确认 6S 可用，否则抛出带明确中文提示的 :class:`SixsUnavailableError`。"""
    availability = check_sixs_availability(
        executable=executable,
        system=system,
        machine=machine,
        bundled_path=bundled_path,
        path_lookup=path_lookup,
    )
    if not availability.available:
        raise SixsUnavailableError(availability.message)
    return availability


def sixs_status_text(**kwargs: object) -> str:
    """只返回适合界面显示的中文状态文本。"""
    return check_sixs_availability(**kwargs).status_text  # type: ignore[arg-type]


def is_sixs_available(**kwargs: object) -> bool:
    """返回一个布尔值，便于快速分支；不可用原因仍由 ``check_sixs_availability`` 提供。"""
    return bool(check_sixs_availability(**kwargs))  # type: ignore[arg-type]
