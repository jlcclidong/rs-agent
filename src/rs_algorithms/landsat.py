"""Landsat band-role table from ``LandsatMTLParser::inferRole``."""

from __future__ import annotations

_L89 = {
    1: "coastal", 2: "blue", 3: "green", 4: "red", 5: "nir",
    6: "swir1", 7: "swir2", 8: "pan", 9: "cirrus", 10: "tirs1", 11: "tirs2",
}
_L7 = {
    1: "blue", 2: "green", 3: "red", 4: "nir", 5: "swir1",
    6: "tirs1", 7: "swir2", 8: "pan",
}
_L5 = {1: "blue", 2: "green", 3: "red", 4: "nir", 5: "swir1", 6: "tirs1", 7: "swir2"}


def band_role(spacecraft: int, band_number: int) -> str:
    if spacecraft in (8, 9):
        table = _L89
    elif spacecraft == 7:
        table = _L7
    elif spacecraft == 5:
        table = _L5
    else:
        return "unknown"
    return table.get(band_number, "unknown")
