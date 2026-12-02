"""Cross-platform remote-sensing algorithms extracted from the GeoDa desktop code.

A future agent should call :func:`call` or the module functions with numeric
arrays. This package does not open files, start ``GeoDa.exe``, or import
wxWidgets. Raster reading and writing belong to a separate adapter that can
use GDAL or rasterio on each platform.
"""

from .catalog import AlgorithmUnavailable, CATALOG, call, describe

__all__ = ["AlgorithmUnavailable", "CATALOG", "call", "describe"]
