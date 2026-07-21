"""Интеграционный смоук Этапа 2: canvas + tools + object_manager +
snapping + geojson_io вместе, на настоящих данных проекта. Не юнит-тест —
скрипт с assert'ами и печатью, без root.update()/mainloop() (см. заметку в
_smoke_tk_canvas.py про зависание в этой безголовой среде).
"""
import os
import sys
import tkinter

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, APP_DIR)

from core.feature_store import FeatureStore
from core.geojson_io import load_geojson_file, parse_features
from mapview.tk_canvas import MapCanvas
from ui.tk_undo import UndoManager
from ui.tk_object_manager import ObjectManager
from ui.tk_snapping import SnappingManager
from ui.tk_tools import PointTool, LineTool, PolygonTool, SelectTool, DeleteTool, EditGeomTool

PROJECT_ROOT = os.path.dirname(APP_DIR)
DATA_DIR = os.path.join(PROJECT_ROOT, "data", "floor_1")


class FakeEvent:
    def __init__(self, x, y, width=None, height=None):
        self.x, self.y = x, y
        self.width, self.height = width, height


def refresh_canvas(canvas, store):
    canvas.set_features({
        "Point": store.get_all("Point"),
        "Line": store.get_all("Line"),
        "Polygon": store.get_all("Polygon"),
    })


def main():
    root = tkinter.Tk()
    canvas = MapCanvas(root, tile_cache_dir=None, width=900, height=700)
    canvas._on_configure(FakeEvent(0, 0, width=900, height=700))
    canvas.center = (0.0, 0.0)
    canvas.meters_per_pixel = 1.0

    store = FeatureStore()
    undo = UndoManager()
    obj_mgr = ObjectManager(store, undo)
    snapping = SnappingManager(store, tolerance_px=15)

    for sig in (obj_mgr.object_created, obj_mgr.object_deleted,
                obj_mgr.object_updated, obj_mgr.cleared):
        sig.connect(lambda *a, **kw: refresh_canvas(canvas, store))

    def snap_fn(pt):
        return snapping.snap(pt, canvas.meters_per_pixel) or pt

    point_tool = PointTool(canvas, snap_fn=snap_fn)
    line_tool = LineTool(canvas, snap_fn=snap_fn)
    polygon_tool = PolygonTool(canvas, snap_fn=snap_fn)
    select_tool = SelectTool(canvas, store)
    delete_tool = DeleteTool(canvas, store)
    edit_tool = EditGeomTool(canvas, store, snap_fn=snap_fn)

    point_tool.point_created.connect(
        lambda x, y: obj_mgr.create_point(x, y))
    line_tool.line_created.connect(
        lambda pts: obj_mgr.create_line(pts))
    polygon_tool.polygon_created.connect(
        lambda pts: obj_mgr.create_polygon(pts))
    select_tool.object_selected.connect(
        lambda obj_id, gt, attrs: obj_mgr.select(obj_id, gt))
    delete_tool.object_deleted.connect(
        lambda obj_id, gt: obj_mgr.delete(obj_id, gt))

    # ── 1. создание точки через PointTool ──────────────────────────────
    point_tool.activate()
    point_tool._on_release(FakeEvent(450, 350))  # экранный центр -> (0,0)
    point_tool.deactivate()
    assert obj_mgr.count() == 1, obj_mgr.count()
    assert store.find("Point", "P-001")["geometry"] == (0.0, 0.0)
    print("1. создание точки через инструмент — OK, объектов:", obj_mgr.count())
    print("   items на канвасе:", len(canvas.widget.find_all()))

    # ── 2. снаппинг: вторая точка рядом с первой должна прилипнуть ─────
    point_tool.activate()
    point_tool._on_release(FakeEvent(455, 350))  # (5,0) экр. -> должно прилипнуть к (0,0)
    point_tool.deactivate()
    assert obj_mgr.count() == 2
    snapped_feature = store.find("Point", "P-002")
    print("2. снаппинг второй точки к первой:", snapped_feature["geometry"])
    assert snapped_feature["geometry"] == (0.0, 0.0), "не прилипло"

    # ── 3. выбор объекта ────────────────────────────────────────────────
    selected = []
    obj_mgr.selection_changed.connect(lambda *a: selected.append(a))
    select_tool.activate()
    select_tool._on_release(FakeEvent(450, 350))
    select_tool.deactivate()
    assert selected and selected[0][0] == "P-001"
    print("3. выбор объекта кликом — OK:", selected[0][:2])

    # ── 4. редактирование вершины (точки) ──────────────────────────────
    edit_tool.activate()
    edit_tool._on_press(FakeEvent(450, 350))     # рядом с P-001 (0,0)
    edit_tool._on_drag(FakeEvent(470, 350))
    edit_tool._on_release(FakeEvent(470, 350))
    edit_tool.deactivate()
    moved = store.find("Point", "P-001")["geometry"]
    print("4. точка P-001 после перетаскивания вершины:", moved)
    assert moved == (20.0, 0.0), moved

    # ── 5. создание линии ────────────────────────────────────────────────
    line_tool.activate()
    line_tool._on_left(FakeEvent(450, 350))
    line_tool._on_left(FakeEvent(550, 350))
    line_tool._finish()
    line_tool.deactivate()
    assert obj_mgr.count() == 3
    print("5. создание линии — OK, точек в линии:",
          len(store.get_all("Line")[0]["geometry"]))

    # ── 6. создание полигона ────────────────────────────────────────────
    polygon_tool.activate()
    polygon_tool._on_left(FakeEvent(450, 350))
    polygon_tool._on_left(FakeEvent(550, 350))
    polygon_tool._on_left(FakeEvent(550, 250))
    polygon_tool._finish()
    polygon_tool.deactivate()
    assert obj_mgr.count() == 4
    print("6. создание полигона — OK")

    # ── 7. удаление + отмена ─────────────────────────────────────────────
    # P-001 после шага 4 передвинута на map (20, 0) -> экран (470, 350)
    before = obj_mgr.count()
    delete_tool.activate()
    delete_tool._on_release(FakeEvent(470, 350))  # удаляем P-001
    delete_tool.deactivate()
    assert obj_mgr.count() == before - 1
    assert store.find("Point", "P-001") is None
    print("7a. удаление через DeleteTool — OK")

    assert obj_mgr.undo() is True
    assert store.find("Point", "P-001") is not None
    print("7b. отмена удаления (Ctrl+Z) восстановила объект — OK")

    # ── 8. загрузка настоящих данных проекта ────────────────────────────
    obj_mgr.clear()
    assert obj_mgr.count() == 0
    total_loaded = 0
    for name in ("points.geojson", "lines.geojson", "polygons.geojson"):
        data = load_geojson_file(os.path.join(DATA_DIR, name))
        if not data:
            continue
        parsed = parse_features(data)
        obj_mgr.load_features(parsed, floor=1)
        total_loaded += len(parsed)
    print("8. загружено из настоящих файлов проекта:", total_loaded,
          "obj_mgr.count():", obj_mgr.count())
    assert obj_mgr.count() == total_loaded

    # ── 9. видимость по этажам через canvas ─────────────────────────────
    n_before = len(canvas.widget.find_all())
    canvas.set_hidden_floors({1})
    n_hidden = len(canvas.widget.find_all())
    print("9. items до/после скрытия этажа 1:", n_before, "->", n_hidden)
    assert n_hidden == 0
    canvas.set_hidden_floors(set())
    assert len(canvas.widget.find_all()) == n_before

    root.destroy()
    print("STAGE2_SMOKE_OK")


if __name__ == "__main__":
    main()
