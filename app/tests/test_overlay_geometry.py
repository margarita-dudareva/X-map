import math
import unittest

from mapview.overlay_geometry import (
    rotate_point, hit_test, scale_factor, angle_delta,
    ROTATE_HANDLE_OFFSET,
)


class TestRotatePoint(unittest.TestCase):
    def test_zero_rotation_is_identity(self):
        self.assertEqual(rotate_point(3, 4, 0), (3.0, 4.0))

    def test_90_degrees(self):
        x, y = rotate_point(1, 0, 90)
        self.assertAlmostEqual(x, 0.0, places=9)
        self.assertAlmostEqual(y, 1.0, places=9)

    def test_preserves_length(self):
        x, y = rotate_point(5, 12, 37)
        self.assertAlmostEqual(math.hypot(x, y), 13.0, places=9)


class TestHitTest(unittest.TestCase):
    def test_center_is_move(self):
        self.assertEqual(hit_test(0, 0, 100, 50, 0), "move")

    def test_inside_body_is_move(self):
        self.assertEqual(hit_test(40, 20, 100, 50, 0), "move")

    def test_far_outside_is_none(self):
        self.assertIsNone(hit_test(500, 500, 100, 50, 0))

    def test_corner_is_scale(self):
        self.assertEqual(hit_test(100, 50, 100, 50, 0), "scale")

    def test_near_corner_within_margin_is_scale(self):
        self.assertEqual(hit_test(103, 52, 100, 50, 0), "scale")

    def test_rotate_handle_above_top_edge(self):
        dy = -50 - ROTATE_HANDLE_OFFSET
        self.assertEqual(hit_test(0, dy, 100, 50, 0), "rotate")

    def test_hit_test_accounts_for_rotation(self):
        # Изображение повёрнуто на 90°: то, что было правым нижним углом
        # (100, 50) в собственных координатах, теперь на экране лежит в
        # точке rotate_point(100, 50, 90).
        half_w, half_h = 100, 50
        screen_dx, screen_dy = rotate_point(half_w, half_h, 90)
        self.assertEqual(
            hit_test(screen_dx, screen_dy, half_w, half_h, 90), "scale")

    def test_body_hit_shifts_with_rotation(self):
        # Точка, которая была бы "move" при rotation=0, но после поворота
        # оказывается за пределами изображения на экране.
        half_w, half_h = 100, 20
        # Точка близко к правому краю в собственных координатах
        lx, ly = 95, 0
        dx, dy = rotate_point(lx, ly, 45)
        self.assertEqual(hit_test(dx, dy, half_w, half_h, 45), "move")


class TestScaleFactor(unittest.TestCase):
    def test_double_distance_doubles_factor(self):
        self.assertAlmostEqual(scale_factor(10, 0, 20, 0), 2.0)

    def test_same_point_is_factor_one(self):
        self.assertAlmostEqual(scale_factor(10, 0, 10, 0), 1.0)

    def test_zero_press_distance_is_safe(self):
        self.assertAlmostEqual(scale_factor(0, 0, 20, 0), 1.0)

    def test_clamped_to_min_factor(self):
        self.assertAlmostEqual(
            scale_factor(100, 0, 0.001, 0, min_factor=0.05), 0.05)


class TestAngleDelta(unittest.TestCase):
    def test_no_movement_is_zero(self):
        self.assertAlmostEqual(angle_delta(10, 0, 10, 0), 0.0)

    def test_quarter_turn(self):
        self.assertAlmostEqual(angle_delta(10, 0, 0, 10), 90.0)

    def test_half_turn(self):
        self.assertAlmostEqual(abs(angle_delta(10, 0, -10, 0)), 180.0)


if __name__ == "__main__":
    unittest.main()
