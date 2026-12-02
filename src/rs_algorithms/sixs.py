"""Run the 6SV 1.1 program and read the atmospheric coefficients.

The scattering calculation stays inside the 6S executable. This module writes
the text input used by ``AtmosphericCorrection_Landsat8.cpp`` and reads the
``xa xb xc`` line from the program output. A Linux x86_64 build is included
under ``vendor/sixs``. Other platforms can pass ``executable`` or put
``sixsV1.1`` on ``PATH``.
"""

from __future__ import annotations

import math
import os
import platform
import shutil
import subprocess
from pathlib import Path

from .sixs_responses import LANDSAT8_RESPONSES

_VENDOR = Path(__file__).resolve().parent / "vendor" / "sixs" / "linux-x86_64"


def parse_coefficients(output: str) -> dict[str, float]:
    """Read the coefficient line printed by 6SV."""
    for line in output.splitlines():
        if "coefficients xa xb xc" not in line.lower():
            continue
        colon = line.find(":")
        if colon < 0:
            continue
        parts = line[colon + 1:].replace("*", " ").split()
        if len(parts) < 3:
            continue
        xa, xb, xc = (float(parts[0]), float(parts[1]), float(parts[2]))
        if not all(math.isfinite(value) for value in (xa, xb, xc)) or xa == 0.0:
            raise RuntimeError(f"6S 校正系数无效: {line.strip()}")
        return {"xa": xa, "xb": xb, "xc": xc}
    raise RuntimeError("6S 未返回有效的校正系数 (xa, xb, xc)")


def resolve_executable(executable: str | None = None) -> Path:
    """Locate sixsV1.1. An explicit path wins, then the bundled Linux build."""
    if executable:
        path = Path(executable)
        if not path.is_file():
            raise RuntimeError(f"找不到指定的 6S 程序: {executable}")
        return path

    if platform.system() == "Linux" and platform.machine() in {"x86_64", "AMD64"}:
        bundled = _VENDOR / "sixs"
        if bundled.is_file():
            return bundled

    repo_root = Path(__file__).resolve().parents[1]
    for name in ("sixsV1.1", "sixsV1.1.exe", "sixs"):
        candidate = repo_root / "6SV-1.1" / "6SV1.1" / name
        if candidate.is_file():
            return candidate
        found = shutil.which(name)
        if found:
            return Path(found)

    raise RuntimeError(
        "找不到 6S 程序。Linux x86_64 使用 rs_algorithms/vendor/sixs/linux-x86_64/sixs；"
        "其他系统需要编译 https://github.com/robintw/6S ，或把 sixsV1.1 放到 PATH。"
    )


def _environment(executable: Path) -> dict[str, str]:
    env = os.environ.copy()
    library = executable.parent / "lib"
    if library.is_dir():
        previous = env.get("LD_LIBRARY_PATH", "")
        env["LD_LIBRARY_PATH"] = str(library) if not previous else str(library) + os.pathsep + previous
    return env


def run(input_text: str, executable: str | None = None, timeout: float = 120.0) -> dict[str, float]:
    """Run 6SV on one complete input text and return xa, xb, xc."""
    program = resolve_executable(executable)
    completed = subprocess.run(
        [str(program)],
        input=input_text if input_text.endswith("\n") else input_text + "\n",
        text=True,
        capture_output=True,
        env=_environment(program),
        timeout=timeout,
        check=False,
    )
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout or "").strip()
        raise RuntimeError(f"6S 执行失败，退出码 {completed.returncode}。{detail}")
    return parse_coefficients(completed.stdout)


def landsat8_input(band: int, sza: float, saz: float, month: int, day: int, atmos_mode: int,
                   aot: float = 0.14497, mean_dem: float = 0.496) -> str:
    """Text input written by AtmosphericCorrection_Landsat8.cpp CreateInput."""
    response = LANDSAT8_RESPONSES[int(band)]
    altitude = float(mean_dem) if float(mean_dem) <= 0.0 else -float(mean_dem)
    lines = [
        "0",
        f"{float(sza):.6f} {float(saz):.6f} 0.000000 0.000000 {int(month)} {int(day)}",
        str(int(atmos_mode)),
        "1",
        "0",
        f"{float(aot):.6f}",
        f"{altitude:.6f}",
        "-1000.000000",
        "1",
        response["range"],
    ]
    row: list[str] = []
    for index, value in enumerate(response["values"].split(), start=1):
        row.append(value)
        if index % 8 == 0:
            lines.append(" " + " ".join(row))
            row = []
    if row:
        lines.append(" " + " ".join(row))
    lines.extend(["0", "0", "0", "0.360000", "0", "-0.100000", ""])
    return "\n".join(lines)


def landsat8(band: int, sza: float, saz: float, month: int, day: int, atmos_mode: int,
             aot: float = 0.14497, mean_dem: float = 0.496, executable: str | None = None) -> dict[str, float]:
    """Landsat-8 band response, desktop 6S input, then xa, xb, xc."""
    if int(band) not in LANDSAT8_RESPONSES:
        raise KeyError(f"Landsat-8 6S 波段只包含 1 到 7，收到 {band}")
    return run(
        landsat8_input(band, sza, saz, month, day, atmos_mode, aot, mean_dem),
        executable=executable,
    )
