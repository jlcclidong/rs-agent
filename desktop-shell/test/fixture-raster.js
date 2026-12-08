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
height = int(sys.argv[2]) if len(sys.argv) > 2 else 48
width = int(sys.argv[3]) if len(sys.argv) > 3 else 64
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

const REFLECTANCE_SCRIPT = `
import json
import sys
import numpy as np
import rasterio
from rasterio.transform import from_origin

path = sys.argv[1]
roles = json.loads(sys.argv[2])
grid = json.loads(sys.argv[3]) if len(sys.argv) > 3 else {}
scales = json.loads(sys.argv[4]) if len(sys.argv) > 4 else []
offsets = json.loads(sys.argv[5]) if len(sys.argv) > 5 else []
height = int(grid.get("height", 48))
width = int(grid.get("width", 64))
resolution_x = float(grid.get("resolutionX", grid.get("resolution", 10)))
resolution_y = float(grid.get("resolutionY", grid.get("resolution", resolution_x)))
origin_x = float(grid.get("originX", 500000))
origin_y = float(grid.get("originY", 5000000))
crs = grid.get("crs", "EPSG:32651")
base = {"blue": 0.08, "green": 0.18, "red": 0.24, "nir": 0.55}
rows = np.linspace(0.0, 1.0, height, dtype=np.float64)[:, None]
cols = np.linspace(0.0, 1.0, width, dtype=np.float64)[None, :]
planes = []
for index, role in enumerate(roles):
    value = base[role] + 0.10 * cols + 0.05 * rows + 0.01 * index
    planes.append(np.clip(np.broadcast_to(value, (height, width)), 0.0, 1.0))
data = np.stack(planes).astype(np.float32)
profile = {
    "driver": "GTiff",
    "height": height,
    "width": width,
    "count": len(roles),
    "dtype": "float32",
    "crs": crs,
    "transform": from_origin(origin_x, origin_y, resolution_x, resolution_y),
}
with rasterio.open(path, "w", **profile) as dataset:
    dataset.write(data)
    if scales:
        dataset.scales = [float(item) for item in scales]
    if offsets:
        dataset.offsets = [float(item) for item in offsets]
    for index, role in enumerate(roles, start=1):
        dataset.set_band_description(index, role)
        dataset.update_tags(index, ROLE=role)
print(path)
`;

const INTEGER_DN_SCRIPT = `
import json
import sys
import numpy as np
import rasterio
from rasterio.transform import from_origin

path = sys.argv[1]
roles = json.loads(sys.argv[2])
grid = json.loads(sys.argv[3]) if len(sys.argv) > 3 else {}
scales = json.loads(sys.argv[4]) if len(sys.argv) > 4 else []
offsets = json.loads(sys.argv[5]) if len(sys.argv) > 5 else []
height = int(grid.get("height", 48))
width = int(grid.get("width", 64))
resolution_x = float(grid.get("resolutionX", grid.get("resolution", 10)))
resolution_y = float(grid.get("resolutionY", grid.get("resolution", resolution_x)))
origin_x = float(grid.get("originX", 500000))
origin_y = float(grid.get("originY", 5000000))
crs = grid.get("crs", "EPSG:32651")
dtype = grid.get("dtype", "uint16")
base = {"blue": 800, "green": 1800, "red": 2400, "nir": 5500}
rows = np.linspace(0, 900, height, dtype=np.float64)[:, None]
cols = np.linspace(0, 1200, width, dtype=np.float64)[None, :]
planes = []
for index, role in enumerate(roles):
    value = base.get(role, 2000) + cols + rows + index * 50
    planes.append(np.broadcast_to(value, (height, width)))
data = np.stack(planes).astype(dtype)
profile = {
    "driver": "GTiff",
    "height": height,
    "width": width,
    "count": len(roles),
    "dtype": dtype,
    "crs": crs,
    "transform": from_origin(origin_x, origin_y, resolution_x, resolution_y),
}
with rasterio.open(path, "w", **profile) as dataset:
    dataset.write(data)
    if scales:
        dataset.scales = [float(item) for item in scales]
    if offsets:
        dataset.offsets = [float(item) for item in offsets]
    for index, role in enumerate(roles, start=1):
        dataset.set_band_description(index, role)
        dataset.update_tags(index, ROLE=role)
print(path)
`;

/**
 * 现场生成浮点反射率夹具（0–1），并写入波段描述与 ROLE 标签。
 *
 * @param {string} destination 目标路径
 * @param {{roles?: string[], width?: number, height?: number,
 *   resolution?: number, resolutionX?: number, resolutionY?: number,
 *   originX?: number, originY?: number, crs?: string,
 *   scale?: number|number[], offset?: number|number[]}} [options]
 *   默认蓝/绿/红/近红外四波段、EPSG:32651、10 m、64×48；
 *   缺 blue 的三波段夹具可用于验证 EVI 停问；网格参数用于构造同 CRS 不同网格的对照；
 *   scale/offset 用于构造文件里明确写了系数的浮点反射率。
 */
function createReflectanceFixture(destination, options = {}) {
  fs.mkdirSync(path.dirname(destination), { recursive: true });
  const roles = options.roles || ['blue', 'green', 'red', 'nir'];
  const grid = {};
  for (const key of [
    'width',
    'height',
    'resolution',
    'resolutionX',
    'resolutionY',
    'originX',
    'originY',
    'crs',
  ]) {
    if (options[key] !== undefined) {
      grid[key] = options[key];
    }
  }
  const scales = calibrationList(options.scale, roles.length);
  const offsets = calibrationList(options.offset, roles.length);
  const result = spawnSync(
    pythonPath(),
    [
      '-c',
      REFLECTANCE_SCRIPT,
      destination,
      JSON.stringify(roles),
      JSON.stringify(grid),
      JSON.stringify(scales),
      JSON.stringify(offsets),
    ],
    { encoding: 'utf8' },
  );
  if (result.status !== 0) {
    throw new Error(`生成反射率夹具失败：${result.stderr || result.stdout}`);
  }
  return destination;
}

/**
 * 现场生成整型 DN 夹具（默认 uint16）；可选写入文件级 scale/offset。
 *
 * @param {string} destination 目标路径
 * @param {{roles?: string[], width?: number, height?: number,
 *   resolution?: number, resolutionX?: number, resolutionY?: number,
 *   originX?: number, originY?: number, crs?: string, dtype?: string,
 *   scale?: number|number[], offset?: number|number[]}} [options]
 */
function createIntegerDnFixture(destination, options = {}) {
  fs.mkdirSync(path.dirname(destination), { recursive: true });
  const roles = options.roles || ['blue', 'green', 'red', 'nir'];
  const grid = {
    width: options.width ?? 64,
    height: options.height ?? 48,
    resolution: options.resolution ?? 10,
    crs: options.crs ?? 'EPSG:32651',
    dtype: options.dtype ?? 'uint16',
  };
  for (const key of ['resolutionX', 'resolutionY', 'originX', 'originY']) {
    if (options[key] !== undefined) {
      grid[key] = options[key];
    }
  }
  const scales = calibrationList(options.scale, roles.length);
  const offsets = calibrationList(options.offset, roles.length);
  const result = spawnSync(
    pythonPath(),
    [
      '-c',
      INTEGER_DN_SCRIPT,
      destination,
      JSON.stringify(roles),
      JSON.stringify(grid),
      JSON.stringify(scales),
      JSON.stringify(offsets),
    ],
    { encoding: 'utf8' },
  );
  if (result.status !== 0) {
    throw new Error(`生成整型 DN 夹具失败：${result.stderr || result.stdout}`);
  }
  return destination;
}

function calibrationList(value, count) {
  if (value === undefined || value === null) {
    return [];
  }
  if (Array.isArray(value)) {
    return value.map((item) => Number(item));
  }
  return Array.from({ length: count }, () => Number(value));
}

/**
 * 生成小尺寸三波段 GeoTIFF；默认 64×48，大图测试可显式给宽高。
 *
 * @param {string} destination 目标路径
 * @param {{width?: number, height?: number}} [options]
 */
function createFixtureGeoTiff(destination, options = {}) {
  fs.mkdirSync(path.dirname(destination), { recursive: true });
  const width = Number(options.width) || 64;
  const height = Number(options.height) || 48;
  const result = spawnSync(
    pythonPath(),
    ['-c', SCRIPT, destination, String(height), String(width)],
    { encoding: 'utf8' },
  );
  if (result.status !== 0) {
    throw new Error(`生成测试 GeoTIFF 失败：${result.stderr || result.stdout}`);
  }
  return destination;
}

module.exports = {
  createFixtureGeoTiff,
  createIntegerDnFixture,
  createReflectanceFixture,
  pythonPath,
};
