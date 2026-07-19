"""Юнит-тесты georef_tool: поворот, масштаб, сдвиг, комбинации, ошибки."""

import unittest

import numpy as np

from georef import fit, transform


SQUARE = [[0, 0], [100, 0], [100, 100], [0, 100]]


def apply_expected(pts, angle_deg=0.0, scale=1.0, tx=0.0, ty=0.0):
    """Опорная реализация: поворот -> масштаб -> сдвиг."""
    a = np.radians(angle_deg)
    rot = np.array([[np.cos(a), -np.sin(a)],
                    [np.sin(a), np.cos(a)]])
    out = (np.asarray(pts, float) @ rot.T) * scale + [tx, ty]
    return out.tolist()


class FitTransformTest(unittest.TestCase):

    def check_roundtrip(self, **kwargs):
        dst = apply_expected(SQUARE, **kwargs)
        matrix = fit(SQUARE[:3], dst[:3])
        got = transform(SQUARE, matrix)
        np.testing.assert_allclose(got, dst, atol=1e-6)

    def test_translation(self):
        self.check_roundtrip(tx=4_187_000.0, ty=7_508_000.0)

    def test_scale(self):
        self.check_roundtrip(scale=2.5)

    def test_rotation(self):
        self.check_roundtrip(angle_deg=30)

    def test_rotation_scale_translation(self):
        # Реалистичная привязка: пиксели плана -> метры EPSG:3857
        self.check_roundtrip(angle_deg=-12.0, scale=0.85,
                             tx=4_187_312.5, ty=7_508_941.2)

    def test_least_squares_over_noisy_points(self):
        # Больше трёх пар с шумом: МНК должен усреднить ошибку
        rng = np.random.default_rng(7)
        src = rng.uniform(0, 1000, (20, 2))
        dst = np.asarray(apply_expected(src, angle_deg=15, scale=1.2,
                                        tx=500, ty=-300))
        noisy = dst + rng.normal(0, 0.5, dst.shape)
        matrix = fit(src, noisy)
        got = np.asarray(transform(src, matrix))
        # Восстановленное преобразование ближе к истине, чем шум
        self.assertLess(np.abs(got - dst).max(), 1.0)

    def test_transform_single_point(self):
        matrix = fit(SQUARE[:3], apply_expected(SQUARE[:3], tx=10, ty=20))
        np.testing.assert_allclose(
            transform([5, 5], matrix), [15.0, 25.0], atol=1e-9)

    def test_matrix_shape_and_last_row(self):
        matrix = fit(SQUARE[:3], apply_expected(SQUARE[:3], scale=3))
        self.assertEqual(matrix.shape, (3, 3))
        np.testing.assert_array_equal(matrix[2], [0.0, 0.0, 1.0])

    def test_too_few_points(self):
        with self.assertRaises(ValueError):
            fit(SQUARE[:2], SQUARE[:2])

    def test_length_mismatch(self):
        with self.assertRaises(ValueError):
            fit(SQUARE[:3], SQUARE[:4])

    def test_collinear_points(self):
        src = [[0, 0], [10, 10], [20, 20]]
        with self.assertRaises(ValueError):
            fit(src, apply_expected(src, tx=5))

    def test_bad_matrix_shape(self):
        with self.assertRaises(ValueError):
            transform([[0, 0]], np.eye(2))


if __name__ == "__main__":
    unittest.main()
