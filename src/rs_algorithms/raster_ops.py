"""Array-level clip and band selection.

``ImageClip::ClipByPixel`` and band composite both copy selected samples.
Geographic windowing, RPC, and writing the GeoTIFF stay outside this package.
"""

from __future__ import annotations


def clip_pixels(samples: list[float], width: int, x: int, y: int, clip_width: int, clip_height: int) -> list[float]:
    if width <= 0 or clip_width <= 0 or clip_height <= 0:
        raise ValueError("width and clip size must be positive")
    height = len(samples) // width
    if x < 0 or y < 0 or x + clip_width > width or y + clip_height > height:
        raise ValueError("clip window is outside the raster")
    output: list[float] = []
    for row in range(y, y + clip_height):
        start = row * width + x
        output.extend(samples[start:start + clip_width])
    return output


def select_bands(bands: dict[int, list[float]], order: list[int]) -> list[list[float]]:
    """Return bands in the requested 1-based order."""
    if not order:
        raise ValueError("band order is empty")
    selected = []
    length = None
    for number in order:
        if number not in bands:
            raise KeyError(f"band {number} is not available")
        values = list(bands[number])
        if length is None:
            length = len(values)
        elif len(values) != length:
            raise ValueError("bands have different lengths")
        selected.append(values)
    return selected
