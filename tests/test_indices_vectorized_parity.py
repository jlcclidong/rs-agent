"""向量化指数内核与逐像元 list 对照内核的精确 parity。

比较方式是 float32 比特完全相等，不使用 atol/rtol。
"""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pytest
import rasterio

from rs_agent.services.indices import IndexService, NeedsInput
from rs_algorithms.indices import (
    calc_evi,
    calc_evi_list,
    calc_ndvi,
    calc_ndvi_list,
    calc_ndwi,
    calc_ndwi_list,
    calc_savi,
    calc_savi_list,
)
from rs_algorithms.numeric import f32, prepare_band, prepare_band_array
from tests.raster_factory import write_tif

NAN = float("nan")
NODATA = -9999.0


def _flat(values) -> list:
    return np.asarray(values).reshape(-1).tolist()


def _bits(values) -> np.ndarray:
    return np.asarray(values, dtype=np.float32).reshape(-1).view(np.uint32)


def _assert_same_bits(actual, expected) -> None:
    np.testing.assert_array_equal(_bits(actual), _bits(expected))


def _next_after(value: float, direction: float) -> float:
    return float(np.nextafter(np.float32(value), np.float32(direction)))


def _grid(seed: int = 20261204, size: int = 300) -> dict[str, np.ndarray]:
    rng = np.random.default_rng(seed)
    bands = {
        "blue": rng.uniform(0.0, 1.0, size=(size, size)),
        "green": rng.uniform(0.0, 1.0, size=(size, size)),
        "red": rng.uniform(0.0, 1.0, size=(size, size)),
        "nir": rng.uniform(0.0, 1.0, size=(size, size)),
    }
    for array in bands.values():
        flat = array.reshape(-1)
        flat[::997] = NODATA
        flat[1::1499] = NAN
        flat[2::2003] = np.inf
        flat[3::2503] = -np.inf
        flat[4::3001] = NODATA - 0.0004  # 落在 is_index_nodata 的容差内
    return bands


def _prepared_list(values: np.ndarray, *, scale: float = 1.0, offset: float = 0.0) -> list[float]:
    return prepare_band(
        values.reshape(-1).tolist(),
        input_nodata=NODATA,
        output_nodata=NAN,
        scale=scale,
        offset=offset,
    )


def test_ndvi_vectorized_matches_list_exactly() -> None:
    bands = _grid()
    expected = calc_ndvi_list(_flat(bands["nir"]), _flat(bands["red"]), NAN)
    actual = calc_ndvi(bands["nir"], bands["red"], NAN)
    assert isinstance(actual, np.ndarray)
    _assert_same_bits(actual, expected)


def test_ndwi_vectorized_matches_list_exactly() -> None:
    bands = _grid()
    expected = calc_ndwi_list(_flat(bands["green"]), _flat(bands["nir"]), NAN)
    actual = calc_ndwi(bands["green"], bands["nir"], NAN)
    assert isinstance(actual, np.ndarray)
    _assert_same_bits(actual, expected)


def test_evi_vectorized_matches_list_exactly() -> None:
    bands = _grid()
    expected = calc_evi_list(
        _flat(bands["nir"]), _flat(bands["red"]), _flat(bands["blue"]), NAN
    )
    actual = calc_evi(bands["nir"], bands["red"], bands["blue"], NAN)
    assert isinstance(actual, np.ndarray)
    _assert_same_bits(actual, expected)


def test_savi_vectorized_matches_list_exactly() -> None:
    bands = _grid()
    expected = calc_savi_list(_flat(bands["nir"]), _flat(bands["red"]), NAN)
    actual = calc_savi(bands["nir"], bands["red"], NAN)
    assert isinstance(actual, np.ndarray)
    _assert_same_bits(actual, expected)


def test_nodata_sentinel_variants_match_list_exactly() -> None:
    bands = _grid(seed=7, size=120)
    for nodata in (NAN, NODATA, 0.0):
        _assert_same_bits(
            calc_ndvi(bands["nir"], bands["red"], nodata),
            calc_ndvi_list(_flat(bands["nir"]), _flat(bands["red"]), nodata),
        )
        _assert_same_bits(
            calc_ndwi(bands["green"], bands["nir"], nodata),
            calc_ndwi_list(_flat(bands["green"]), _flat(bands["nir"]), nodata),
        )
        _assert_same_bits(
            calc_evi(bands["nir"], bands["red"], bands["blue"], nodata),
            calc_evi_list(
                _flat(bands["nir"]), _flat(bands["red"]), _flat(bands["blue"]), nodata
            ),
        )
        _assert_same_bits(
            calc_savi(bands["nir"], bands["red"], nodata),
            calc_savi_list(_flat(bands["nir"]), _flat(bands["red"]), nodata),
        )


def test_savi_matches_cpp_intermediate_float_rounding() -> None:
    """SAVI 的除法先按 float 取整，再乘 double (1+L)。

    ``RSIndexCalculator.cpp::CalcSAVI`` 的表达式是
    ``(float)((n - r) / denom * (1.0 + L))``；C++ 里两 float 相除先得到
    float，然后与 double ``(1.0 + L)`` 相乘。旧实现把除法留在 float64，
    最后才取整，末位会与桌面端不一致。
    """
    cases = [
        (0.0236432496458292, 0.9009273648262024),
        (-0.34053656458854675, 0.5768573880195618),
        (-0.731916606426239, -0.1937740296125412),
        (-0.5930895209312439, -0.4753733277320862),
        (0.5007293224334717, -0.43918249011039734),
    ]
    nir = np.array([[item[0] for item in cases]], dtype=np.float64)
    red = np.array([[item[1] for item in cases]], dtype=np.float64)
    expected = []
    for near, visible in cases:
        denominator = f32(f32(near) + f32(visible) + 0.5)
        ratio = f32(f32(f32(near) - f32(visible)) / denominator)
        expected.append(f32(ratio * (1.0 + 0.5)))
    _assert_same_bits(calc_savi(nir, red, NAN), expected)
    _assert_same_bits(calc_savi_list(_flat(nir), _flat(red), NAN), expected)


def test_denominator_thresholds_include_below_and_above() -> None:
    epsilon = f32(1e-10)
    below = _next_after(epsilon, 0.0)
    above = _next_after(epsilon, math.inf)
    zero = 0.0

    nir = np.array([[zero, zero, zero]], dtype=np.float64)
    red = np.array([[below, above, zero]], dtype=np.float64)
    ndvi = calc_ndvi(nir, red, NAN)
    _assert_same_bits(ndvi, calc_ndvi_list(_flat(nir), _flat(red), NAN))
    assert np.isnan(ndvi[0, 0])
    assert ndvi[0, 1] == np.float32(-1.0)
    assert np.isnan(ndvi[0, 2])

    green = red
    near = nir
    ndwi = calc_ndwi(green, near, NAN)
    _assert_same_bits(ndwi, calc_ndwi_list(_flat(green), _flat(near), NAN))
    assert np.isnan(ndwi[0, 0])
    assert ndwi[0, 1] == np.float32(1.0)

    savi = calc_savi(nir, red, NAN, soil_l=0.0)
    _assert_same_bits(savi, calc_savi_list(_flat(nir), _flat(red), NAN, soil_l=0.0))
    assert np.isnan(savi[0, 0])
    assert savi[0, 1] == np.float32(-1.0)

    evi_epsilon = f32(0.05)
    evi_below = _next_after(evi_epsilon, 0.0)
    evi_above = _next_after(evi_epsilon, math.inf)
    near_evi = np.array([[evi_below, evi_above]], dtype=np.float64)
    zeros = np.zeros_like(near_evi)
    params = {"g": 2.5, "c1": 0.0, "c2": 0.0, "soil_l": 0.0}
    evi = calc_evi(near_evi, zeros, zeros, NAN, **params)
    _assert_same_bits(
        evi,
        calc_evi_list(_flat(near_evi), _flat(zeros), _flat(zeros), NAN, **params),
    )
    assert np.isnan(evi[0, 0])
    assert evi[0, 1] == np.float32(1.0)


def test_prepare_band_array_matches_list_and_clipping() -> None:
    samples = np.array(
        [-0.5, -1e-8, 0.0, 0.1, 0.5, 0.9999999, 1.0, 1.5, NAN, np.inf, -np.inf, NODATA, NODATA - 0.0004],
        dtype=np.float64,
    )
    for scale, offset in ((1.0, 0.0), (2.0, 0.0), (1.0, -0.5), (0.0001, -0.1), (1.0, 0.5)):
        expected = prepare_band(
            samples.tolist(),
            input_nodata=NODATA,
            output_nodata=NAN,
            scale=scale,
            offset=offset,
        )
        actual = prepare_band_array(
            samples,
            input_nodata=NODATA,
            output_nodata=NAN,
            scale=scale,
            offset=offset,
        )
        assert actual.dtype == np.float32
        _assert_same_bits(actual, expected)

    clipped = prepare_band_array(
        samples, input_nodata=NODATA, output_nodata=NAN, scale=2.0, offset=0.0
    )
    assert clipped[0] == np.float32(0.0)  # -0.5 * 2 < 0
    assert clipped[2] == np.float32(0.0)  # 0 * 2 == 0
    assert clipped[4] == np.float32(1.0)  # 0.5 * 2 == 1，刚好不裁剪
    assert clipped[6] == np.float32(1.0)  # 1.0 * 2 > 1

    shifted = prepare_band_array(
        samples, input_nodata=NODATA, output_nodata=NAN, scale=1.0, offset=-0.5
    )
    assert shifted[4] == np.float32(0.0)  # 0.5 - 0.5 == 0
    assert shifted[7] == np.float32(1.0)  # 1.5 - 0.5 == 1


def test_evi_clamps_to_unit_interval() -> None:
    positive = calc_evi(
        np.array([[1.0]]), np.array([[0.0]]), np.array([[0.0]]), NAN
    )
    assert positive[0, 0] == np.float32(1.0)
    _assert_same_bits(
        positive,
        calc_evi_list([1.0], [0.0], [0.0], NAN),
    )

    params = {"g": 2.5, "c1": 0.0, "c2": 0.0, "soil_l": 1.0}
    negative = calc_evi(
        np.array([[0.0]]), np.array([[1.0]]), np.array([[0.0]]), NAN, **params
    )
    assert negative[0, 0] == np.float32(-1.0)
    _assert_same_bits(
        negative,
        calc_evi_list([0.0], [1.0], [0.0], NAN, **params),
    )
    assert np.all(negative >= np.float32(-1.0))
    assert np.all(negative <= np.float32(1.0))


def _service_fixture(tmp_path: Path) -> dict[str, np.ndarray]:
    rng = np.random.default_rng(991)
    shape = (5, 7)
    bands = {
        "blue": rng.uniform(0.02, 0.18, size=shape).astype(np.float32),
        "green": rng.uniform(0.04, 0.25, size=shape).astype(np.float32),
        "red": rng.uniform(0.03, 0.30, size=shape).astype(np.float32),
        "nir": rng.uniform(0.15, 0.75, size=shape).astype(np.float32),
    }
    for array in bands.values():
        array[0, 0] = np.float32(NODATA)
        array[1, 1] = np.float32(NAN)
        array[2, 2] = np.float32(NODATA - 0.0004)
    return bands


@pytest.mark.parametrize(
    "index, roles",
    [
        ("ndvi", ("nir", "red")),
        ("ndwi", ("green", "nir")),
        ("evi", ("nir", "red", "blue")),
        ("savi", ("nir", "red")),
    ],
)
def test_index_service_chunked_matches_list_kernel(
    tmp_path: Path, index: str, roles: tuple[str, ...]
) -> None:
    bands = _service_fixture(tmp_path)
    paths = {
        role: write_tif(tmp_path / f"{role}.tif", bands[role], nodata=NODATA)
        for role in ("blue", "green", "red", "nir")
    }
    prepared = {
        role: _prepared_list(bands[role])
        for role in roles
    }
    if index == "ndvi":
        expected = calc_ndvi_list(prepared["nir"], prepared["red"], NAN)
    elif index == "ndwi":
        expected = calc_ndwi_list(prepared["green"], prepared["nir"], NAN)
    elif index == "evi":
        expected = calc_evi_list(
            prepared["nir"], prepared["red"], prepared["blue"], NAN
        )
    else:
        expected = calc_savi_list(prepared["nir"], prepared["red"], NAN, soil_l=0.5)
    expected_array = np.asarray(expected, dtype=np.float32)
    expected_array[~np.isfinite(expected_array)] = np.float32(NODATA)

    outcome = IndexService().compute(
        index,
        {role: paths[role] for role in roles},
        output_path=str(tmp_path / f"{index}.tif"),
        roles_confirmed=True,
        chunk_size=2,
    )
    assert not isinstance(outcome, NeedsInput)
    assert outcome.chunk_count > 1
    with rasterio.open(outcome.output_path) as dataset:
        actual = dataset.read(1).reshape(-1)
    _assert_same_bits(actual, expected_array.reshape(-1))


def test_index_service_volume_limit_still_applies(tmp_path: Path) -> None:
    bands = _service_fixture(tmp_path)
    paths = {
        role: write_tif(tmp_path / f"{role}.tif", bands[role], nodata=NODATA)
        for role in ("red", "nir")
    }
    outcome = IndexService(max_pixels=1).compute(
        "ndvi",
        paths,
        output_path=str(tmp_path / "ndvi.tif"),
        roles_confirmed=True,
    )
    assert isinstance(outcome, NeedsInput)
    assert outcome.reason == "volume_limit_exceeded"
