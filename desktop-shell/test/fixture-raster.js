'use strict';

/**
 * 测试专用：用仓库 .venv 的 rasterio 现场生成小 GeoTIFF，不依赖样例大图。
 */

const fs = require('node:fs');
const path = require('node:path');
const { spawnSync } = require('node:child_process');

const ROOT = path.resolve(__dirname, '..');

function pythonPath() {
  if (process.env.RS_AGENT_PYTHON) {
    return process.env.RS_AGENT_PYTHON;
  }
  const venv = path.resolve(ROOT, '..', '.venv', 'bin', 'python');
  return fs.existsSync(venv) ? venv : 'python3';
}

const SCRIPT = `
import sys
import numpy as np
import rasterio
from rasterio.transform import from_origin

path = sys.argv[1]
height, width = 48, 64
rows = np.linspace(20, 240, height, dtype=np.float64)[:, None]
cols = np.linspace(10, 250, width, dtype=np.float64)[None, :]
data = np.stack([
    np.broadcast_to(rows, (height, width)),
    np.broadcast_to(cols, (height, width)),
    (rows + cols) / 2.0,
]).astype(np.uint8)
profile = {
    "driver": "GTiff",
    "height": height,
    "width": width,
    "count": 3,
    "dtype": "uint8",
    "crs": "EPSG:32651",
    "transform": from_origin(500000, 5000000, 10, 10),
}
with rasterio.open(path, "w", **profile) as dataset:
    dataset.write(data)
print(path)
`;

function createFixtureGeoTiff(destination) {
  fs.mkdirSync(path.dirname(destination), { recursive: true });
  const result = spawnSync(pythonPath(), ['-c', SCRIPT, destination], {
    encoding: 'utf8',
  });
  if (result.status !== 0) {
    throw new Error(`生成测试 GeoTIFF 失败：${result.stderr || result.stdout}`);
  }
  return destination;
}

module.exports = { createFixtureGeoTiff, pythonPath };
