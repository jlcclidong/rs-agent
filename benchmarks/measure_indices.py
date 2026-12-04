"""测量四个指数的内核耗时与端到端耗时，并写出可复现的基线文件。

用法（仓库根目录）::

    /home/li/rsagent/.venv/bin/python benchmarks/measure_indices.py --phase before
    /home/li/rsagent/.venv/bin/python benchmarks/measure_indices.py --phase after
    /home/li/rsagent/.venv/bin/python benchmarks/measure_indices.py --phase vectorized

脚本只在临时目录生成小栅格，不会把样例数据写进仓库。``--phase before``
记录改造前的 ``calc_*`` 与 ``compute_*`` 数字；``--phase after`` 追加
IndexService 端到端数字，并保留已有的 ``before`` 记录。``--phase vectorized``
追加向量化后的内核（list 对照与 numpy 数组）和端到端数字，旧键保持不变。

同一份输入先通过 ``posix_fadvise(POSIX_FADV_DONTNEED)`` 丢弃本文件的页缓存，
再测一次冷读；紧接着再测一次热读。内核耗时只计算 ``calc_*``，不包含文件 I/O。
"""

from __future__ import annotations

import argparse
import json
import math
import os
import platform
import statistics
import sys
import tempfile
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from rs_algorithms.indices import (  # noqa: E402
    calc_evi,
    calc_evi_list,
    calc_ndvi,
    calc_ndvi_list,
    calc_ndwi,
    calc_ndwi_list,
    calc_savi,
    calc_savi_list,
)
from rs_agent.io.raster import read_band  # noqa: E402
from rs_agent.tools.indices import (  # noqa: E402
    compute_evi,
    compute_ndvi,
    compute_ndwi,
    compute_savi,
)
from tests.raster_factory import write_tif  # noqa: E402

DEFAULT_JSON = ROOT / "docs" / "benchmarks" / "indices_baseline.json"
DEFAULT_MARKDOWN = ROOT / "docs" / "benchmarks" / "indices_baseline.md"


def machine_info() -> dict:
    cpu_model = ""
    try:
        for line in Path("/proc/cpuinfo").read_text(encoding="utf-8").splitlines():
            if line.lower().startswith("model name"):
                cpu_model = line.split(":", 1)[1].strip()
                break
    except OSError:
        cpu_model = platform.processor()
    memory = None
    try:
        for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
            if line.startswith("MemTotal:"):
                memory = int(line.split()[1]) // 1024
                break
    except OSError:
        pass
    return {
        "hostname": platform.node(),
        "platform": platform.platform(),
        "cpu_model": cpu_model,
        "nproc": os.cpu_count(),
        "memory_mib": memory,
        "python": sys.version.split()[0],
        "executable": sys.executable,
    }


def _drop_file_cache(paths: list[str]) -> None:
    """尽量丢弃这些文件的页缓存；不支持时静默跳过。"""
    for path in paths:
        try:
            fd = os.open(path, os.O_RDONLY)
        except OSError:
            continue
        try:
            os.posix_fadvise(fd, 0, 0, os.POSIX_FADV_DONTNEED)
        except (AttributeError, OSError):
            pass
        finally:
            os.close(fd)


def _median_seconds(function, repeats: int) -> float:
    samples = []
    for _ in range(repeats):
        start = time.perf_counter()
        function()
        samples.append(time.perf_counter() - start)
    return statistics.median(samples)


def _make_bands(directory: Path, width: int, height: int) -> dict[str, str]:
    """生成四个反射率波段；数值落在 [0,1]，NoData 为 -9999。"""
    rng = np.random.default_rng(20261204)
    values = {
        "blue": rng.uniform(0.02, 0.18, size=(height, width)),
        "green": rng.uniform(0.04, 0.25, size=(height, width)),
        "red": rng.uniform(0.03, 0.30, size=(height, width)),
        "nir": rng.uniform(0.15, 0.75, size=(height, width)),
    }
    paths = {}
    for role, array in values.items():
        array = array.astype(np.float32)
        # 每 1000 个像元留一个 NoData，确认掩膜路径也被测到。
        array.reshape(-1)[::1000] = -9999.0
        paths[role] = write_tif(directory / f"{role}.tif", array, nodata=-9999.0)
    return paths


def _samples(paths: dict[str, str]) -> dict[str, list[float]]:
    return {
        role: read_band(path).flat_floats()
        for role, path in paths.items()
    }


def _arrays(paths: dict[str, str]) -> dict[str, np.ndarray]:
    return {
        role: read_band(path).values
        for role, path in paths.items()
    }


def _kernel_seconds_list(paths: dict[str, str], repeats: int) -> dict[str, float]:
    values = _samples(paths)
    nodata = float("nan")
    return {
        "ndvi": _median_seconds(
            lambda: calc_ndvi_list(values["nir"], values["red"], nodata), repeats
        ),
        "ndwi": _median_seconds(
            lambda: calc_ndwi_list(values["green"], values["nir"], nodata), repeats
        ),
        "evi": _median_seconds(
            lambda: calc_evi_list(
                values["nir"], values["red"], values["blue"], nodata
            ),
            repeats,
        ),
        "savi": _median_seconds(
            lambda: calc_savi_list(values["nir"], values["red"], nodata, soil_l=0.5),
            repeats,
        ),
    }


def _kernel_seconds_vectorized(paths: dict[str, str], repeats: int) -> dict[str, float]:
    values = _arrays(paths)
    nodata = float("nan")
    return {
        "ndvi": _median_seconds(
            lambda: calc_ndvi(values["nir"], values["red"], nodata), repeats
        ),
        "ndwi": _median_seconds(
            lambda: calc_ndwi(values["green"], values["nir"], nodata), repeats
        ),
        "evi": _median_seconds(
            lambda: calc_evi(values["nir"], values["red"], values["blue"], nodata),
            repeats,
        ),
        "savi": _median_seconds(
            lambda: calc_savi(values["nir"], values["red"], nodata, soil_l=0.5), repeats
        ),
    }


def _kernel_seconds(paths: dict[str, str], repeats: int) -> dict[str, float]:
    """改造前/改造后基线仍按逐像元 list 内核计时。"""
    return _kernel_seconds_list(paths, repeats)


def _timed_end_to_end(function, input_paths: list[str], output: Path) -> dict:
    _drop_file_cache(input_paths)
    start = time.perf_counter()
    function(str(output))
    cold = time.perf_counter() - start
    start = time.perf_counter()
    function(str(output))
    warm = time.perf_counter() - start
    return {"cold_seconds": cold, "warm_seconds": warm}


def _tool_seconds(paths: dict[str, str], directory: Path, repeats: int) -> dict:
    results = {}
    calls = {
        "ndvi": lambda out: compute_ndvi(paths["red"], paths["nir"], out),
        "ndwi": lambda out: compute_ndwi(paths["green"], paths["nir"], out),
        "evi": lambda out: compute_evi(paths["blue"], paths["red"], paths["nir"], out),
        "savi": lambda out: compute_savi(paths["red"], paths["nir"], out, soil_l=0.5),
    }
    for name, function in calls.items():
        measurements = [
            _timed_end_to_end(function, list(paths.values()), directory / f"{name}_{index}.tif")
            for index in range(repeats)
        ]
        results[name] = {
            "cold_seconds": statistics.median(item["cold_seconds"] for item in measurements),
            "warm_seconds": statistics.median(item["warm_seconds"] for item in measurements),
            "repeats": repeats,
        }
    return results


def _service_seconds(paths: dict[str, str], directory: Path, repeats: int) -> dict:
    try:
        from rs_agent.services.indices import BandInput, IndexService
    except ImportError:
        return {}
    service = IndexService()
    specs = {
        "ndvi": {"red": paths["red"], "nir": paths["nir"]},
        "ndwi": {"green": paths["green"], "nir": paths["nir"]},
        "evi": {"blue": paths["blue"], "red": paths["red"], "nir": paths["nir"]},
        "savi": {"red": paths["red"], "nir": paths["nir"]},
    }
    results = {}
    for name, mapping in specs.items():
        def run(output: str, mapping=mapping, name=name) -> None:
            bands = {
                role: BandInput(role=role, path=path, band=1)
                for role, path in mapping.items()
            }
            outcome = service.compute(
                name,
                bands,
                output_path=output,
                roles_confirmed=True,
                chunk_size=512,
            )
            if not getattr(outcome, "output_path", None):
                raise RuntimeError(f"IndexService 未写出结果：{outcome}")
        measurements = [
            _timed_end_to_end(
                run,
                list(mapping.values()),
                directory / f"service_{name}_{index}.tif",
            )
            for index in range(repeats)
        ]
        results[name] = {
            "cold_seconds": statistics.median(item["cold_seconds"] for item in measurements),
            "warm_seconds": statistics.median(item["warm_seconds"] for item in measurements),
            "repeats": repeats,
        }
    return results


def _markdown(payload: dict) -> str:
    machine = payload["machine"]
    size = payload["fixture"]
    lines = [
        "# 指数基线（NDVI / NDWI / EVI / SAVI）",
        "",
        "本文件由 `benchmarks/measure_indices.py` 生成，样例栅格只存在于临时目录，",
        "不入库。内核耗时只计算 `calc_*`；端到端包含读写 GeoTIFF。",
        "",
        "## 机器与数据",
        "",
        f"- 主机名：`{machine['hostname']}`",
        f"- CPU：{machine['cpu_model']}（nproc={machine['nproc']}）",
        f"- 内存：{machine['memory_mib']} MiB",
        f"- Python：{machine['python']}（`{machine['executable']}`）",
        f"- 尺寸：{size['width']} × {size['height']} = {size['pixel_count']} 像元",
        "- 页缓存：端到端每项先丢弃输入文件页缓存测冷读，再立即测热读；"
        "内核在内存中重复执行。",
        "",
    ]
    for phase, title in (("before", "改造前（旧 tools/indices.py）"), ("after", "改造后（IndexService）")):
        if phase not in payload:
            continue
        section = payload[phase]
        lines.extend([f"## {title}", "", "### `calc_*` 内核", "", "| 指数 | 中位耗时 (s) |", "| --- | ---: |"])
        for name, seconds in section["calc_kernels"].items():
            lines.append(f"| {name.upper()} | {seconds:.6f} |")
        lines.extend(["", "### 端到端 `compute_*`", "", "| 指数 | 冷读 (s) | 热读 (s) |", "| --- | ---: | ---: |"])
        for name, item in section["tools"].items():
            lines.append(
                f"| {name.upper()} | {item['cold_seconds']:.6f} | {item['warm_seconds']:.6f} |"
            )
        if section.get("service"):
            lines.extend(["", "### IndexService 端到端", "", "| 指数 | 冷读 (s) | 热读 (s) |", "| --- | ---: | ---: |"])
            for name, item in section["service"].items():
                lines.append(
                    f"| {name.upper()} | {item['cold_seconds']:.6f} | {item['warm_seconds']:.6f} |"
                )
        lines.append("")
    if "vectorized" in payload:
        section = payload["vectorized"]
        lines.extend(
            [
                "## 向量化后（`calc_*` 数组内核 + IndexService）",
                "",
                "### `calc_*` 内核（逐像元 list 对照）",
                "",
                "| 指数 | 中位耗时 (s) |",
                "| --- | ---: |",
            ]
        )
        for name, seconds in section["calc_kernels_list"].items():
            lines.append(f"| {name.upper()} | {seconds:.6f} |")
        lines.extend(
            [
                "",
                "### `calc_*` 内核（向量化）",
                "",
                "| 指数 | 中位耗时 (s) |",
                "| --- | ---: |",
            ]
        )
        for name, seconds in section["calc_kernels_vectorized"].items():
            lines.append(f"| {name.upper()} | {seconds:.6f} |")
        lines.extend(
            [
                "",
                "### 端到端 `compute_*`",
                "",
                "| 指数 | 冷读 (s) | 热读 (s) |",
                "| --- | ---: | ---: |",
            ]
        )
        for name, item in section["tools"].items():
            lines.append(
                f"| {name.upper()} | {item['cold_seconds']:.6f} | {item['warm_seconds']:.6f} |"
            )
        lines.extend(
            [
                "",
                "### IndexService 端到端",
                "",
                "| 指数 | 冷读 (s) | 热读 (s) |",
                "| --- | ---: | ---: |",
            ]
        )
        for name, item in section["service"].items():
            lines.append(
                f"| {name.upper()} | {item['cold_seconds']:.6f} | {item['warm_seconds']:.6f} |"
            )
        lines.append("")
    lines.extend(
        [
            "## 说明",
            "",
            "- `before` / `after` 是切片 2 保留的历史数字，没有覆盖；向量化后的新数字见对应小节。",
            "- 内核耗时只计算 `calc_*`，不含读写；端到端包含 GeoTIFF 读写，加速倍数通常远小于内核。",
            "- 不要把这些数字解释为固定加速结论；不同机器、文件系统、页缓存状态都会影响结果。",
            "- IndexService 按分块直接对 numpy 数组调用向量化内核；仍受分块边长和像元上限约束。",
            "",
        ]
    )
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--phase", choices=["before", "after", "vectorized"], default="after")
    parser.add_argument("--width", type=int, default=1000)
    parser.add_argument("--height", type=int, default=1000)
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--json", type=Path, default=DEFAULT_JSON)
    parser.add_argument("--markdown", type=Path, default=DEFAULT_MARKDOWN)
    args = parser.parse_args()

    payload = {}
    if args.json.is_file():
        try:
            payload = json.loads(args.json.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            payload = {}
    payload["machine"] = machine_info()
    payload["fixture"] = {
        "width": args.width,
        "height": args.height,
        "pixel_count": args.width * args.height,
        "repeats": args.repeats,
    }

    with tempfile.TemporaryDirectory(prefix="rsagent-index-bench-") as raw_directory:
        directory = Path(raw_directory)
        paths = _make_bands(directory, args.width, args.height)
        if args.phase == "vectorized":
            section = {
                "calc_kernels_list": _kernel_seconds_list(paths, args.repeats),
                "calc_kernels_vectorized": _kernel_seconds_vectorized(paths, args.repeats),
                "tools": _tool_seconds(paths, directory, args.repeats),
                "service": _service_seconds(paths, directory, args.repeats),
            }
        else:
            section = {
                "calc_kernels": _kernel_seconds(paths, args.repeats),
                "tools": _tool_seconds(paths, directory, args.repeats),
            }
            if args.phase == "after":
                section["service"] = _service_seconds(paths, directory, args.repeats)
        payload[args.phase] = section

    args.json.parent.mkdir(parents=True, exist_ok=True)
    args.json.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    args.markdown.parent.mkdir(parents=True, exist_ok=True)
    args.markdown.write_text(_markdown(payload), encoding="utf-8")
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
