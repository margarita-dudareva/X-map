"""Интеграционный смоук Этапа 3: оверлей-изображение на реальном
tk_canvas.MapCanvas — загрузка, панель, перетаскивание (move/scale/rotate),
поведение при пане/зуме канваса. Без root.update()/mainloop() (см. заметку
в _smoke_tk_canvas.py).
"""
import os
import sys
import tkinter

import numpy as np
import cv2

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from mapview.tk_canvas import MapCanvas
from ui.tk_image_overlay import ImageOverlayManager

SCRATCH_DIR = os.environ.get("SCRATCH_DIR", "/tmp")


class FakeEvent:
    def __init__(self, x, y, width=None, height=None):
        self.x, self.y = x, y
        self.width, self.height = width, height


def main():
    root = tkinter.Tk()
    canvas = MapCanvas(root, tile_cache_dir=None, width=900, height=700)
    canvas._on_configure(FakeEvent(0, 0, width=900, height=700))
    canvas.center = (0.0, 0.0)
    canvas.meters_per_pixel = 1.0

    messages = []
    mgr = ImageOverlayManager(canvas, status_cb=lambda msg: messages.append(msg))

    test_image_path = os.path.join(SCRATCH_DIR, "_overlay_test.png")
    img = np.zeros((200, 400, 3), dtype=np.uint8)
    img[:, :] = (0, 128, 255)  # BGR
    cv2.imwrite(test_image_path, img)

    ok = mgr.load(test_image_path)
    assert ok, "оверлей не загрузился"
    print("1. загрузка:", messages[-1])
    print("   центр:", mgr.item.center, "width_map:", mgr.item.width_map)
    assert mgr.item.center == canvas.center

    print("2. панель загружена, opacity_var:", mgr.panel.opacity_var.get())

    # ── перемещение ──────────────────────────────────────────────────────
    mgr.tool.activate()
    center_screen = canvas.map_to_screen(*mgr.item.center)
    press = FakeEvent(round(center_screen[0]), round(center_screen[1]))
    mgr.tool._on_press(press)
    assert mgr.tool._mode == "move", mgr.tool._mode
    mgr.tool._on_drag(FakeEvent(press.x + 30, press.y + 15))
    mgr.tool._on_release(FakeEvent(press.x + 30, press.y + 15))
    print("3. центр после перемещения (+30,+15 экр.px):", mgr.item.center)
    assert abs(mgr.item.center[0] - 30.0) < 1e-6
    assert abs(mgr.item.center[1] - (-15.0)) < 1e-6

    # ── масштаб (тащим угловой маркер) ──────────────────────────────────
    half_w, half_h = mgr.item.half_size_px()
    center_screen = canvas.map_to_screen(*mgr.item.center)
    corner = FakeEvent(round(center_screen[0] + half_w), round(center_screen[1] + half_h))
    mgr.tool._on_press(corner)
    assert mgr.tool._mode == "scale", mgr.tool._mode
    width_before = mgr.item.width_map
    new_corner = FakeEvent(
        round(center_screen[0] + half_w * 2), round(center_screen[1] + half_h * 2))
    mgr.tool._on_drag(new_corner)
    mgr.tool._on_release(new_corner)
    print("4. width_map до/после масштаба:", width_before, "->", mgr.item.width_map)
    assert mgr.item.width_map > width_before * 1.8

    # ── поворот (тащим верхний маркер) ──────────────────────────────────
    half_w, half_h = mgr.item.half_size_px()
    center_screen = canvas.map_to_screen(*mgr.item.center)
    top = FakeEvent(round(center_screen[0]), round(center_screen[1] - half_h - 24))
    mgr.tool._on_press(top)
    assert mgr.tool._mode == "rotate", mgr.tool._mode
    rotated_pt = FakeEvent(
        round(center_screen[0] + half_h + 24), round(center_screen[1]))
    mgr.tool._on_drag(rotated_pt)
    mgr.tool._on_release(rotated_pt)
    print("5. rotation после поворота курсора на ~90°:", mgr.item.rotation)
    assert abs(mgr.item.rotation - 90.0) < 2.0
    mgr.tool.deactivate()

    # ── прозрачность через панель ───────────────────────────────────────
    mgr.panel.opacity_var.set(40)
    mgr.panel._on_scale(40)
    print("6. opacity после слайдера=40:", mgr.item.opacity)
    assert abs(mgr.item.opacity - 0.4) < 1e-6

    # ── оверлей остаётся на месте (в тех же координатах карты) при пане/зуме
    center_before = mgr.item.center
    canvas.set_view(100.0, 50.0, meters_per_pixel=2.0)
    assert mgr.item.center == center_before
    print("7. оверлей пережил pan/zoom канваса, центр в координатах карты не изменился:",
          mgr.item.center)
    items_after = canvas.widget.find_all()
    assert len(items_after) > 0
    print("   items на канвасе после pan/zoom (оверлей + маркеры... но handles скрыты):",
          len(items_after))

    # ── удаление через панель ───────────────────────────────────────────
    mgr.panel._on_remove_click()
    assert mgr.item is None
    print("8. удаление оверлея через панель — OK")

    os.remove(test_image_path)
    root.destroy()
    print("OVERLAY_SMOKE_OK")


if __name__ == "__main__":
    main()
