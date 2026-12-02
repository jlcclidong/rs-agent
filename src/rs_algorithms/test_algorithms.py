"""Checks that the extracted algorithms follow the desktop rules."""

from __future__ import annotations

import math
import unittest
from pathlib import Path

from rs_algorithms import CATALOG, call
from rs_algorithms.indices import calc_ndvi
from rs_algorithms.numeric import f32
from rs_algorithms.sixs import resolve_executable


def _sixs_example() -> Path:
    """包内示例优先；桌面仓库若仍保留 6SV-1.1 目录，则继续用那份输入。"""
    packaged = Path(__file__).resolve().parent / "vendor" / "sixs" / "examples" / "Example_In_1.txt"
    if packaged.is_file():
        return packaged
    return Path(__file__).resolve().parents[1] / "6SV-1.1" / "Examples" / "Example_In_1.txt"


class AlgorithmPackageTest(unittest.TestCase):
    def test_ndvi_matches_block_pipeline(self):
        result = call("ndvi", red=[0.2, float("nan")], nir=[0.6, 0.4])
        near, visible = f32(0.6), f32(0.2)
        expected = f32(f32(near - visible) / f32(near + visible))
        self.assertEqual(result[0], expected)
        self.assertEqual(result[1], f32(-9999.0))
        self.assertEqual(result[0], calc_ndvi([0.6], [0.2], float("nan"))[0])

    def test_band_math_ndvi_expression(self):
        red = [0.25]
        nir = [0.5]
        parsed = call("band_math", expression="(B2-B1)/(B2+B1)", bands={1: red, 2: nir}, nodata=-9999.0)
        direct = calc_ndvi(nir, red, -9999.0)
        self.assertEqual(parsed, direct)

    def test_landsat_c2_radiometry(self):
        from rs_algorithms.radiometry import LANDSAT_C2_SR_GAIN, LANDSAT_C2_SR_OFFSET
        value = call(
            "radiometric_calibration",
            samples=[10000.0, 0.0],
            gain=LANDSAT_C2_SR_GAIN,
            offset=LANDSAT_C2_SR_OFFSET,
            input_nodata=0.0,
        )
        self.assertAlmostEqual(value[0], 10000.0 * 0.0000275 - 0.2, places=7)
        self.assertEqual(value[1], -9999.0)

    def test_mlc_separates_two_classes(self):
        samples = [(1, [0.0]), (1, [0.1]), (1, [-0.1]), (2, [5.0]), (2, [5.2]), (2, [4.8])]
        signatures = call("mlc_train", samples=samples)
        labels = call("mlc_predict", pixels=[[0.0], [5.0]], signatures=signatures)
        self.assertEqual(labels, [1, 2])

    def test_majority_and_small_patch(self):
        grid = [1, 1, 1, 1, 2, 1, 1, 1, 1]
        self.assertEqual(call("majority_filter", class_map=grid, width=3, kernel_size=3)[4], 1)
        speckled = [1, 1, 1, 1, 2, 1, 1, 1, 1]
        cleaned = call("remove_small_patches", class_map=speckled, width=3, min_pixels=2)
        self.assertEqual(cleaned[4], 1)

    def test_accuracy_perfect_map(self):
        metric = call("accuracy", pairs=[(0, 0), (1, 1), (0, 0)], class_count=2)
        self.assertEqual(metric.overall, 1.0)
        self.assertEqual(metric.kappa, 1.0)

    def test_mosaic_average_skips_nodata(self):
        averaged = call("mosaic", mode="average", layers=[[1.0, -9999.0], [3.0, 4.0]], nodata=-9999.0)
        self.assertEqual(averaged[0], 2.0)
        self.assertEqual(averaged[1], 4.0)

    def test_kmeans_finds_two_groups(self):
        rows = [[0.0], [0.1], [-0.1], [10.0], [10.2], [9.8]]
        model = call("kmeans", rows=rows, classes=2, seed=1)
        labels = model.predict(rows)
        self.assertEqual(len(set(labels)), 2)
        self.assertEqual(labels[0], labels[1])
        self.assertNotEqual(labels[0], labels[3])

    def test_clip_and_band_order(self):
        clipped = call("clip", samples=[1, 2, 3, 4, 5, 6], width=3, x=1, y=0, clip_width=2, clip_height=2)
        self.assertEqual(clipped, [2, 3, 5, 6])
        ordered = call("select_bands", bands={1: [1], 2: [2], 3: [3]}, order=[3, 1])
        self.assertEqual(ordered, [[3], [1]])

    def test_scene_algorithms_are_ready(self):
        for name in (
            "atmospheric_landsat8",
            "atmospheric_sentinel2",
            "atmospheric_gf",
            "ortho_correction",
            "reference_matching",
            "rpc_refinement",
        ):
            self.assertEqual(CATALOG[name]["status"], "ready")
        with self.assertRaises(KeyError):
            call("not_a_real_algorithm")

    def test_sixs_matches_repository_example(self):
        try:
            resolve_executable()
        except RuntimeError as exc:
            self.skipTest(str(exc))
        example = _sixs_example()
        coefficients = call("sixs", input_text=example.read_text(encoding="utf-8"))
        self.assertAlmostEqual(coefficients["xa"], 0.00685, places=5)
        self.assertAlmostEqual(coefficients["xb"], 0.03870, places=5)
        self.assertAlmostEqual(coefficients["xc"], 0.06820, places=5)

    def test_sixs_landsat8_accepts_desktop_input(self):
        try:
            resolve_executable()
        except RuntimeError as exc:
            self.skipTest(str(exc))
        coefficients = call(
            "sixs_landsat8", band=4, sza=40.0, saz=100.0, month=7, day=23, atmos_mode=3,
        )
        self.assertTrue(all(math.isfinite(coefficients[name]) for name in ("xa", "xb", "xc")))
        self.assertNotEqual(coefficients["xa"], 0.0)

    def test_sixs_coefficient_application(self):
        # radiance = 1*100 + 0 = 100; y = 0.01*100 - 0 = 1; surface = 1/(1+0) = 1
        scaled = call("atmospheric_landsat8_apply", samples=[100.0, 0.0], xa=0.01, xb=0.0, xc=0.0, gain=1.0, bias=0.0)
        self.assertEqual(scaled, [10000, -9999])
        surface = call("atmospheric_reflectance_apply", samples=[10000.0], xa=1.0, xb=0.0, xc=0.0)
        self.assertEqual(surface, [1.0])

    def test_translation_bias_and_band_role(self):
        model = call("rpc_translation", points=[
            {"ortho_x": 0.0, "ortho_y": 0.0, "reference_x": 2.0, "reference_y": -1.0},
            {"ortho_x": 10.0, "ortho_y": 5.0, "reference_x": 12.0, "reference_y": 4.0},
        ], threshold=1.0)
        moved = call("rpc_apply", parameters=model["parameters"], x=3.0, y=4.0)
        self.assertEqual(moved, (5.0, 3.0))
        self.assertEqual(call("landsat_band_role", spacecraft=8, band_number=5), "nir")
        self.assertTrue(call("point_in_polygon", x=0.5, y=0.5, polygon=[(0, 0), (1, 0), (1, 1), (0, 1)]))


if __name__ == "__main__":
    unittest.main()
