"""Index kernel inventory.

Only the four index kernels kept by the product are listed here. Radiometric
calibration and scene metadata parsing are still importable modules because the
index service depends on them, but they are no longer user-facing algorithms.
"""

from __future__ import annotations

from . import indices


class AlgorithmUnavailable(RuntimeError):
    def __init__(self, name: str, reason: str, source: str):
        super().__init__(f"{name} 不能从这套可移植算法里直接调用：{reason}")
        self.name = name
        self.reason = reason
        self.source = source


def _ready(name: str, summary: str, source: str, run) -> dict:
    return {"name": name, "status": "ready", "summary": summary, "source": source, "run": run}


CATALOG: dict[str, dict] = {
    "ndvi": _ready(
        "ndvi",
        "NDVI block, including scale, offset, and the internal NaN sentinel",
        "BuildTools/RemoteSensing/RSIndexCalculator.cpp",
        indices.compute_ndvi,
    ),
    "ndwi": _ready(
        "ndwi",
        "NDWI = (Green - NIR) / (Green + NIR)",
        "BuildTools/RemoteSensing/RSIndexCalculator.cpp",
        lambda green, nir, nodata=-9999.0: indices.calc_ndwi(green, nir, nodata),
    ),
    "evi": _ready(
        "evi",
        "EVI with the desktop default coefficients",
        "BuildTools/RemoteSensing/RSIndexCalculator.cpp",
        indices.calc_evi,
    ),
    "savi": _ready(
        "savi",
        "SAVI with soil factor L",
        "BuildTools/RemoteSensing/RSIndexCalculator.cpp",
        indices.calc_savi,
    ),
}


def call(name: str, **kwargs):
    """Run one catalogued index. Unknown names raise a clear error."""
    try:
        entry = CATALOG[name]
    except KeyError as exc:
        known = ", ".join(sorted(CATALOG))
        raise KeyError(f"unknown algorithm {name}. Known: {known}") from exc
    if entry["status"] != "ready":
        raise AlgorithmUnavailable(name, entry["reason"], entry["source"])
    return entry["run"](**kwargs)


def describe() -> list[dict]:
    rows = []
    for entry in CATALOG.values():
        rows.append(
            {
                "name": entry["name"],
                "status": entry["status"],
                "source": entry["source"],
                "summary": entry.get("summary") or entry.get("reason"),
            }
        )
    return rows
