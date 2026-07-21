"""Ручной прогон tk_canvas.py на настоящих данных проекта. Не юнит-тест.

Важно: не вызывает root.update()/mainloop() — в этой (автоматизированной,
безголовой) среде такие вызовы виснут намертво, потому что Tk ждёт ответа
от WindowServer, к которому у процесса нет доступа. Проверка идёт через
canvas.find_all()/canvas.coords() — это безопасные, чисто структурные
запросы к уже созданным canvas-item'ам, без обращения к отрисовке.
При обычном запуске из Terminal.app (не из этой песочницы) root.update()/
mainloop() отработают нормально и появится настоящее окно.
"""
import os
import sys
import tkinter

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, APP_DIR)

from core.geo import lonlat_to_3857
from core.geojson_io import load_geojson_file, parse_features
from mapview.tk_canvas import MapCanvas

PROJECT_ROOT = os.path.dirname(APP_DIR)
DATA_DIR = os.path.join(PROJECT_ROOT, "data", "floor_1")
CACHE_DIR = os.path.join(PROJECT_ROOT, "cache", "tiles")


class FakeEvent:
    def __init__(self, x, y, delta=0, width=None, height=None):
        self.x, self.y, self.delta = x, y, delta
        self.width, self.height = width, height


def load_floor(floor_dir):
    features = {"Point": [], "Line": [], "Polygon": []}
    for name in ("points.geojson", "lines.geojson", "polygons.geojson"):
        data = load_geojson_file(os.path.join(floor_dir, name))
        if not data:
            continue
        for geom_type, geometry, props in parse_features(data):
            features[geom_type].append({"geometry": geometry, "attrs": props})
    return features


def main():
    root = tkinter.Tk()
    root.title("tk_canvas smoke test")

    canvas = MapCanvas(root, tile_cache_dir=None, width=900, height=700)
    canvas.widget.pack(fill="both", expand=True)
    # Реальный <Configure> не придёт без отображённого окна — эмулируем его,
    # как это в реальном приложении сделал бы сам Tk при показе окна.
    canvas._on_configure(FakeEvent(0, 0, width=900, height=700))

    features = load_floor(DATA_DIR)
    print("загружено: points=%d lines=%d polygons=%d" % (
        len(features["Point"]), len(features["Line"]), len(features["Polygon"])))
    canvas.set_features(features)
    print("items сразу после set_features (center=0,0, сильный зум):",
          len(canvas.widget.find_all()))

    all_points = [f["geometry"] for f in features["Point"]]
    if all_points:
        cx = sum(p[0] for p in all_points) / len(all_points)
        cy = sum(p[1] for p in all_points) / len(all_points)
    else:
        cx, cy = lonlat_to_3857(37.6173, 55.7558)

    canvas.set_view(cx, cy, meters_per_pixel=50.0)
    n_items = len(canvas.widget.find_all())
    print("items после центрирования на данных:", n_items)
    assert n_items > 0, "фичи не отрисовались"

    # Точки должны лечь рядом с центром холста (450, 350), раз мы
    # centered на их собственном centroid.
    point_items = [i for i in canvas.widget.find_all()
                   if canvas.widget.type(i) == "oval"]
    print("точечных items (oval):", len(point_items))
    for item in point_items:
        x0, y0, x1, y1 = canvas.widget.coords(item)
        cx_screen = (x0 + x1) / 2
        cy_screen = (y0 + y1) / 2
        assert abs(cx_screen - 450) < 900, "точка выпала далеко за экран"
        assert abs(cy_screen - 350) < 700, "точка выпала далеко за экран"
    print("все точки в разумных пределах экрана — OK")

    # ── пан ──────────────────────────────────────────────────────────────
    center_before = canvas.center
    canvas.pan_start(FakeEvent(400, 350))
    canvas.pan_move(FakeEvent(300, 300))
    canvas.pan_end(FakeEvent(300, 300))
    print("center до пана:", center_before)
    print("center после пана (сдвиг на -100,-50 экр.px):", canvas.center)
    expected_dx = -100 * canvas.meters_per_pixel
    expected_dy = 50 * canvas.meters_per_pixel
    assert abs(canvas.center[0] - (center_before[0] - expected_dx)) < 1e-6
    assert abs(canvas.center[1] - (center_before[1] - expected_dy)) < 1e-6
    print("математика пана верна — OK")

    # ── зум колесом к курсору (точка под курсором должна остаться на месте)
    before = canvas.screen_to_map(200, 200)
    mupp_before = canvas.meters_per_pixel
    canvas._on_wheel_windows_mac(FakeEvent(200, 200, delta=120))
    after = canvas.screen_to_map(200, 200)
    print("точка под курсором до/после зума (должна совпасть):", before, after)
    assert abs(before[0] - after[0]) < 1e-6 and abs(before[1] - after[1]) < 1e-6
    assert canvas.meters_per_pixel < mupp_before, "zoom-in должен уменьшать mupp"
    print("зум к курсору верен — OK")

    canvas.zoom_out()
    print("meters_per_pixel после zoom_out():", canvas.meters_per_pixel)

    # ── скрытие этажа ────────────────────────────────────────────────────
    canvas.set_hidden_floors({1})
    hidden_count = len(canvas.widget.find_all())
    print("items после скрытия этажа 1 (должно стать 0):", hidden_count)
    assert hidden_count == 0
    canvas.set_hidden_floors(set())
    restored_count = len(canvas.widget.find_all())
    print("items после показа обратно:", restored_count)
    assert restored_count == n_items

    root.destroy()
    print("SMOKE_OK")


if __name__ == "__main__":
    main()
