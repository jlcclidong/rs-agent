"""Checks that the retained index kernels follow the desktop rules."""

from __future__ import annotations

import unittest

from rs_algorithms import CATALOG, call
from rs_algorithms.indices import calc_ndvi
from rs_algorithms.numeric import f32


class AlgorithmPackageTest(unittest.TestCase):
    def test_catalog_only_lists_indices(self):
        self.assertEqual(set(CATALOG), {"ndvi", "ndwi", "evi", "savi"})

    def test_ndvi_matches_block_pipeline(self):
        result = call("ndvi", red=[0.2, float("nan")], nir=[0.6, 0.4])
        near, visible = f32(0.6), f32(0.2)
        expected = f32(f32(near - visible) / f32(near + visible))
        self.assertEqual(result[0], expected)
        self.assertEqual(result[1], f32(-9999.0))
        self.assertEqual(result[0], calc_ndvi([0.6], [0.2], float("nan"))[0])

    def test_landsat_c2_radiometry(self):
        from rs_algorithms.radiometry import LANDSAT_C2_SR_GAIN, LANDSAT_C2_SR_OFFSET
        from rs_algorithms.radiometry import calibrate_band

        value = calibrate_band(
            [10000.0, 0.0],
            LANDSAT_C2_SR_GAIN,
            LANDSAT_C2_SR_OFFSET,
            input_nodata=0.0,
        )
        self.assertAlmostEqual(value[0], 10000.0 * 0.0000275 - 0.2, places=7)
        self.assertEqual(value[1], -9999.0)


if __name__ == "__main__":
    unittest.main()
