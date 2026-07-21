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
from unittest import mock

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, APP_DIR)

from ui.tk_app import MainWindow

PROJECT_ROOT = os.path.dirname(APP_DIR)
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

    # ── 2b. баг: клик по объекту В ЛЕВОЙ ПАНЕЛИ (а не по канвасу через
    # SelectTool) не показывал атрибуты справа — _on_left_panel_item_clicked
    # только центрировал вид, но не звал attrs_panel.load_object() ────────
    app.attrs_panel.clear()
    assert app.attrs_panel._obj_id is None
    app._on_left_panel_item_clicked("P-001")
    assert app.attrs_panel._obj_id == "P-001", "клик в левой панели должен показать атрибуты справа"
    assert app._selected_geom_type == "Point"
    print("2b. клик по объекту в левой панели -> атрибуты справа появились — OK")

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
        import ui.tk_project_manager as pm_module
        with mock.patch.object(pm_module.storage, "_settings_path",
                                return_value=os.path.join(tmp, "settings.json")):
            # save_as() дёргает filedialog — обходим напрямую через _save_files
            app.proj_mgr._save_files(
                app.proj_mgr._save_candidates(), keep_existing=False,
                project_dir=tmp)
            manifest_path = os.path.join(tmp, "project.json")
            assert os.path.exists(manifest_path)
            print("7a. сохранение проекта в", tmp, "— OK")

            with mock.patch("ui.tk_project_manager.messagebox.askyesno", return_value=True):
                app.proj_mgr.new_project()
            assert app.obj_mgr.count() == 0

            app.proj_mgr.load_from_dir(tmp)
            assert app.obj_mgr.count() == 1
            assert app.root.title() == "Indoor Mapping Tool — Мой проект"
            print("7b. новый проект -> загрузка обратно — OK, объектов:",
                  app.obj_mgr.count())

    # ── 8. загрузка настоящих данных проекта (data/floor_1) ─────────────
    with mock.patch("ui.tk_project_manager.messagebox.askyesno", return_value=True):
        app.proj_mgr.new_project()
    for name in ("points.geojson", "lines.geojson", "polygons.geojson"):
        path = os.path.join(REAL_DATA_DIR, name)
        if os.path.exists(path):
            app.proj_mgr._load_geojson_path(path)
    print("8. загружено из настоящих файлов проекта, объектов:", app.obj_mgr.count())
    assert app.obj_mgr.count() > 0
    assert len(app.canvas.widget.find_all()) > 0

    # ── 9. оверлей: загрузка (кнопки "Оверлей" на тулбаре больше нет —
    # только "Файл -> Наложить изображение...", здесь эмулируем сам load) ──
    import numpy as np
    import cv2
    test_img_path = os.path.join(tempfile.gettempdir(), "_app_smoke_overlay.png")
    cv2.imwrite(test_img_path, np.full((50, 100, 3), (0, 128, 255), dtype=np.uint8))
    assert "overlay" not in app.toolbar._vars, "кнопка 'Оверлей' должна быть удалена с тулбара"
    app.overlay_mgr.load(test_img_path)
    assert app._current_tool is app.tools["overlay"], "после загрузки должен включиться drag-инструмент"
    print("9. оверлей загружен (без кнопки на тулбаре), режим редактирования включён — OK")

    # ── 10. "Сохранить" — блокирует перетаскивание и прячет панель ──────
    app.overlay_mgr._on_save_click()
    assert app.overlay_mgr.item.locked is True
    print("10. 'Сохранить' заблокировал оверлей — OK")

    # ── 11. оверлей есть в левой панели как объект своего этажа ─────────
    OBJ_ID = app.overlay_mgr.OBJ_ID
    assert OBJ_ID in app.left_panel._obj_nodes, "оверлей не попал в левую панель"
    initial_floor = app.overlay_mgr.item.floor
    assert initial_floor == app.obj_mgr.current_floor
    print("11. оверлей в левой панели, этаж по умолчанию:", initial_floor)

    # ── 12. клик по картинке в левой панели -> атрибуты + СНОВА можно
    # двигать/крутить/масштабировать, как при первой вставке ────────────
    app._on_left_panel_item_clicked(OBJ_ID)
    assert app.attrs_panel._obj_id == OBJ_ID
    assert app._selected_geom_type == "Image"
    assert "id" not in app.attrs_panel._editors, "у оверлея не должно быть поля id"
    assert "name" in app.attrs_panel._editors
    assert "floor" in app.attrs_panel._editors
    assert app.overlay_mgr.item.locked is False, "клик по оверлею должен снова разрешить редактирование"
    assert app._current_tool is app.tools["overlay"]

    center_screen = app.canvas.map_to_screen(*app.overlay_mgr.item.center)
    press_event = type("E", (), {"x": round(center_screen[0]), "y": round(center_screen[1])})()
    app.tools["overlay"]._on_press(press_event)
    assert app.tools["overlay"]._mode == "move", "перетаскивание должно снова работать"
    app.tools["overlay"]._on_release(press_event)
    print("12. клик по оверлею в списке разблокировал его и включил перетаскивание — OK")

    # ── 12b. баг: если НЕ жать "Сохранить" и не переключать инструмент
    # на тулбаре, а вместо этого кликнуть на другой (обычный) объект в
    # левой панели — инструмент "оверлей" остаётся текущим (клик по
    # обычному объекту тулбар/инструмент не трогает). Раньше повторный
    # клик по картинке в этом состоянии вызывал toolbar.activate("overlay")
    # поверх УЖЕ активного инструмента "оверлей" -> лишний цикл
    # деактивации/активации -> deactivate() через on_deactivate() снова
    # блокировал оверлей и прятал панель, хотя её только что показал
    # start_editing(). ──────────────────────────────────────────────────
    other_obj_id = app.obj_mgr.get_all()[0]["id"]
    app._on_left_panel_item_clicked(other_obj_id)
    assert app._current_tool is app.tools["overlay"], "клик по обычному объекту не должен трогать текущий инструмент"
    assert app.overlay_mgr.item.locked is False
    assert app.overlay_mgr.panel.frame.winfo_manager() != ""

    app._on_left_panel_item_clicked(OBJ_ID)  # снова кликнули на картинку
    assert app.overlay_mgr.item.locked is False, "повторный клик по картинке не должен заблокировать её обратно"
    assert app.overlay_mgr.panel.frame.winfo_manager() != "", "панель редактирования должна остаться видимой"
    assert app._current_tool is app.tools["overlay"]
    print("12b. клик на другой объект и обратно на картинку — панель редактирования не пропала — OK")

    # ── 13. переключение на другой инструмент (Выбор) должно убрать
    # плавающую панель, а не оставить её висеть поверх карты ────────────
    assert app.overlay_mgr.panel.frame.winfo_manager() != "", "панель должна быть показана"
    app.toolbar.activate("select")
    assert app._current_tool is app.tools["select"]
    assert app.overlay_mgr.item.locked is True, "переключение инструмента должно зафиксировать оверлей"
    assert app.overlay_mgr.panel.frame.winfo_manager() == "", "панель должна была скрыться"
    print("13. переключение на 'Выбор' убрало панель оверлея и заблокировало его — OK")

    # ── 13b. "через раз": строка оверлея в дереве осталась выделенной
    # (переключение инструмента её не трогало) — повторный клик по НЕЙ ЖЕ
    # не даёт Tk <<TreeviewSelect>> (выбор не меняется), раньше из-за этого
    # редактирование не включалось; теперь есть отдельный Button-1-хендлер ──
    node = app.left_panel._obj_nodes[OBJ_ID]
    assert app.left_panel.tree.selection() == (node,), "строка оверлея должна остаться выбранной"
    app.left_panel._emit_if_already_selected(node)
    assert app.overlay_mgr.item.locked is False, "повторный клик по уже выбранной строке должен снова включить редактирование"
    assert app._current_tool is app.tools["overlay"]
    print("13b. повторный клик по уже выбранной строке оверлея — снова включил редактирование — OK")

    app.toolbar.activate("select")
    assert app.overlay_mgr.item.locked is True
    print("13c. вернули в заблокированное состояние для следующих шагов — OK")

    # ── 14. изменение названия и этажа через панель атрибутов (снова
    # входим в редактирование через список, как в п.12) ─────────────────
    app._on_left_panel_item_clicked(OBJ_ID)
    app.attrs_panel._editors["name"].set("План 2 этажа")
    app.attrs_panel._editors["floor"].set(2)
    app.attrs_panel._on_save()
    assert app.overlay_mgr.item.name == "План 2 этажа"
    assert app.overlay_mgr.item.floor == 2
    assert 2 in app.left_panel._floor_nodes
    print("14. переименование + смена этажа оверлея через атрибуты — OK")

    # ── 15. скрытие этажа 2 прячет и оверлей тоже ───────────────────────
    app._on_floor_visibility(2, False)
    assert app.overlay_mgr.item.floor in app.canvas.get_hidden_floors()
    app._on_floor_visibility(2, True)
    print("15. скрытие этажа прячет оверлей вместе с остальным этажом — OK")

    # ── 16. удаление оверлея убирает его и из левой панели ──────────────
    app.overlay_mgr.remove()
    assert OBJ_ID not in app.left_panel._obj_nodes
    print("16. удаление оверлея убрало его из левой панели — OK")

    os.remove(test_img_path)
    root.destroy()
    print("APP_SMOKE_OK")


if __name__ == "__main__":
    main()
