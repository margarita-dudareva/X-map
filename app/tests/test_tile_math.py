import math
import unittest

from core.geo import lonlat_to_3857
from mapview.tile_math import (
    zoom_for_scale, native_mupp, tile_index, tile_origin, visible_tiles,
    TILE_SIZE, EARTH_CIRCUMFERENCE,
)


def reference_tile_xy(lon, lat, z):
    """Независимая эталонная реализация стандартной формулы OSM slippy-map
    (через lon/lat напрямую), чтобы перепроверить tile_index."""
    n = 2 ** z
    tx = int((lon + 180.0) / 360.0 * n)
    lat_rad = math.radians(lat)
    ty = int((1.0 - math.asinh(math.tan(lat_rad)) / math.pi) / 2.0 * n)
    return tx, ty


class TestZoomForScale(unittest.TestCase):
    def test_native_mupp_matches_zoom(self):
        for z in range(0, 20):
            mupp = native_mupp(z)
            self.assertEqual(zoom_for_scale(mupp), z)

    def test_clamped_to_zmax(self):
        self.assertEqual(zoom_for_scale(0.001, zmax=19), 19)

    def test_clamped_to_zmin(self):
        self.assertEqual(zoom_for_scale(1_000_000_000, zmin=0), 0)


class TestTileIndexAgainstReference(unittest.TestCase):
    CASES = [
        (37.6173, 55.7558, 15),   # Москва
        (-122.4194, 37.7749, 12),  # Сан-Франциско
        (0.0, 0.0, 5),
        (139.6917, 35.6895, 10),  # Токио
    ]

    def test_matches_reference_formula(self):
        for lon, lat, z in self.CASES:
            x, y = lonlat_to_3857(lon, lat)
            tx, ty = tile_index(x, y, z)
            ref_tx, ref_ty = reference_tile_xy(lon, lat, z)
            self.assertEqual((tx, ty), (ref_tx, ref_ty),
                              f"lon={lon} lat={lat} z={z}")


class TestTileOriginRoundTrip(unittest.TestCase):
    def test_point_falls_inside_its_own_tile(self):
        lon, lat, z = 37.6173, 55.7558, 14
        x, y = lonlat_to_3857(lon, lat)
        tx, ty = tile_index(x, y, z)
        ox, oy = tile_origin(tx, ty, z)
        size = native_mupp(z) * TILE_SIZE
        self.assertLessEqual(ox, x)
        self.assertLessEqual(x, ox + size)
        self.assertLessEqual(oy - size, y)
        self.assertLessEqual(y, oy)


class TestVisibleTiles(unittest.TestCase):
    def test_single_tile_at_low_zoom_wide_view(self):
        tiles = visible_tiles(0, 0, native_mupp(0), 256, 256, 0)
        # На z=0 мир — один тайл; список может содержать соседей "с запасом",
        # но (0,0,0) обязан быть внутри.
        self.assertIn((0, 0, 0), tiles)

    def test_center_tile_present_for_city_view(self):
        lon, lat, z = 37.6173, 55.7558, 15
        x, y = lonlat_to_3857(lon, lat)
        mupp = native_mupp(z)
        tiles = visible_tiles(x, y, mupp, 800, 600, z)
        expected = tile_index(x, y, z) + (z,)
        self.assertIn(expected, tiles)

    def test_tile_x_wraps_around_antimeridian(self):
        n = 2 ** 3
        # Точка у самого края мира по x — соседний тайл должен обернуться
        x = EARTH_CIRCUMFERENCE / 2
        tiles = visible_tiles(x, 0, native_mupp(3), 2000, 200, 3)
        for tx, ty, z in tiles:
            self.assertTrue(0 <= tx < n)


if __name__ == "__main__":
    unittest.main()
