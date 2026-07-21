import unittest

from core.geo import lonlat_to_3857, merc_to_lonlat

# Эталонные значения сверены с реальным QgsCoordinateTransform
# (EPSG:4326 -> EPSG:3857) через встроенный в QGIS Python.
QGIS_REFERENCE = [
    ((37.6173, 55.7558), (4187538.6810178095, 7509955.142338095)),
    ((0.0, 0.0), (0.0, 0.0)),
    ((-122.4194, 37.7749), (-13627665.271218073, 4547675.354340557)),
    ((37.0, 55.9), (4118821.159351122, 7538534.18554885)),
]


class TestLonLatTo3857(unittest.TestCase):
    def test_matches_qgis_reference(self):
        for (lon, lat), (ex, ey) in QGIS_REFERENCE:
            x, y = lonlat_to_3857(lon, lat)
            self.assertAlmostEqual(x, ex, places=3)
            self.assertAlmostEqual(y, ey, places=3)

    def test_origin_is_zero(self):
        x, y = lonlat_to_3857(0.0, 0.0)
        self.assertAlmostEqual(x, 0.0, places=6)
        self.assertAlmostEqual(y, 0.0, places=6)


class TestRoundTrip(unittest.TestCase):
    def test_round_trip_various_points(self):
        for lon, lat in [(37.6173, 55.7558), (-122.4194, 37.7749),
                         (0.0, 0.0), (179.9, -60.0), (-179.9, 84.0)]:
            x, y = lonlat_to_3857(lon, lat)
            lon2, lat2 = merc_to_lonlat(x, y)
            self.assertAlmostEqual(lon, lon2, places=9)
            self.assertAlmostEqual(lat, lat2, places=9)


if __name__ == "__main__":
    unittest.main()
