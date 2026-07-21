"""Интеграционный смоук Этапа 4: настоящий tk_app.MainWindow целиком —
меню, тулбар, панели, canvas, оверлей — на настоящих данных проекта. Без
root.update()/mainloop() (виснут в этой безголовой среде, см. заметку в
_smoke_tk_canvas.py); обработчики дёргаются напрямую, как и в остальных
смоук-скриптах Этапов 1-3.
"""
import json
import os
import sys
import tempfile
import tkinter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from tk_app import MainWindow

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REAL_DATA_DIR = os.path.join(PROJECT_ROOT, "data", "floor_1")


class FakeEvent:
    def __init__(self, x, y, width=None, height=None):
        self.x, self.y = x, y
        self.width, self.height = width, height


def main():
    root = tkinter.Tk()
    app = MainWindow(root, tile_cache_dir=None)
    app.canvas._on_configure(FakeEvent(0, 0, width=900, height=700))

    # ── 1. создание точки инструментом с тулбара ────────────────────────
    app.toolbar.activate("point")
    assert app._current_tool is app.tools["point"]
    app.tools["point"]._on_release(FakeEvent(450, 350))
    assert app.obj_mgr.count() == 1
    assert app.left_panel.count() == 1
    print("1. точка через тулбар+инструмент — OK, объектов:", app.obj_mgr.count())

    # ── 2. выбор -> обновление панели атрибутов ─────────────────────────
    app.toolbar.activate("select")
    app.tools["select"]._on_release(FakeEvent(450, 350))
    assert app.attrs_panel._obj_id == "P-001"
    print("2. выбор объекта -> attrs_panel загрузила:", app.attrs_panel._obj_id)

    # ── 3. редактирование атрибутов через панель ────────────────────────
    app.attrs_panel._editors["name"].set("Вход")
    app.attrs_panel._on_save()
    assert app.store.find("Point", "P-001")["attrs"]["name"] == "Вход"
    print("3. сохранение атрибутов через панель — OK")

    # ── 4. переключение инструмента снимает бинды предыдущего ───────────
    app.toolbar.activate("line")
    assert app._current_tool is app.tools["line"]
    app.toolbar.activate("pan")
    assert app._current_tool is app.tools["pan"]
    print("4. переключение инструментов без коллизий бинд-ов — OK")

    # ── 5. удаление + Ctrl+Z ─────────────────────────────────────────────
    app.toolbar.activate("delete")
    app.tools["delete"]._on_release(FakeEvent(450, 350))
    assert app.obj_mgr.count() == 0
    assert app.left_panel.count() == 0
    app._undo()
    assert app.obj_mgr.count() == 1
    assert app.left_panel.count() == 1
    print("5. удаление + Ctrl+Z восстановление — OK")

    # ── 6. видимость этажа через левую панель ───────────────────────────
    app._on_floor_visibility(1, False)
    assert len(app.canvas.widget.find_all()) == 0
    app._on_floor_visibility(1, True)
    assert len(app.canvas.widget.find_all()) > 0
    print("6. скрытие/показ этажа через левую панель — OK")

    # ── 7. сохранение и загрузка настоящего проекта (temp-копия) ────────
    with tempfile.TemporaryDirectory() as tmp:
        import tk_project_manager as pm_module
        from unittest import mock
        with mock.patch.object(pm_module.storage, "_settings_path",
                                return_value=os.path.join(tmp, "settings.json")):
            # save_as() дёргает filedialog — обходим напрямую через _save_files
            app.proj_mgr._save_files(
                app.proj_mgr._save_candidates(), keep_existing=False,
                project_dir=tmp)
            manifest_path = os.path.join(tmp, "project.json")
            assert os.path.exists(manifest_path)
            print("7a. сохранение проекта в", tmp, "— OK")

            with mock.patch("tk_project_manager.messagebox.askyesno", return_value=True):
                app.proj_mgr.new_project()
            assert app.obj_mgr.count() == 0

            app.proj_mgr.load_from_dir(tmp)
            assert app.obj_mgr.count() == 1
            assert app.root.title() == "Indoor Mapping Tool — Мой проект"
            print("7b. новый проект -> загрузка обратно — OK, объектов:",
                  app.obj_mgr.count())

    # ── 8. загрузка настоящих данных проекта (data/floor_1) ─────────────
    with mock.patch("tk_project_manager.messagebox.askyesno", return_value=True):
        app.proj_mgr.new_project()
    for name in ("points.geojson", "lines.geojson", "polygons.geojson"):
        path = os.path.join(REAL_DATA_DIR, name)
        if os.path.exists(path):
            app.proj_mgr._load_geojson_path(path)
    print("8. загружено из настоящих файлов проекта, объектов:", app.obj_mgr.count())
    assert app.obj_mgr.count() > 0
    assert len(app.canvas.widget.find_all()) > 0

    # ── 9. оверлей: загрузка + переключение тулбара на "overlay" ────────
    import numpy as np
    import cv2
    test_img_path = os.path.join(tempfile.gettempdir(), "_app_smoke_overlay.png")
    cv2.imwrite(test_img_path, np.full((50, 100, 3), (0, 128, 255), dtype=np.uint8))
    app.overlay_mgr.load(test_img_path)
    assert app.toolbar._vars["overlay"].get() is True, "тулбар не переключился на overlay"
    assert app._current_tool is app.tools["overlay"]
    os.remove(test_img_path)
    print("9. оверлей загружен, тулбар авто-переключился на 'overlay' — OK")

    root.destroy()
    print("APP_SMOKE_OK")


if __name__ == "__main__":
    main()
