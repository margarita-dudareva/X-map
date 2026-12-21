"""Редактор плана: доводка распознанного плана этажа в локальных координатах.

Отдельное окно со своим холстом, своим FeatureStore и без тайловой карты:
подложка — картинка плана, объекты — в пикселях этой картинки (ось Y на
холсте смотрит вверх, на диске — вниз, см. core/plan_io.py). Привязка плана к
общей карте (масштаб/поворот/перенос) делается отдельным шагом и сюда не
входит — поэтому правки здесь не зависят от проекции.

Инструменты те же, что в главном окне (tk_tools), плюс прилипание
(tk_snapping.SnappingManager: вершины и рёбра) и «Склеить зазоры»
(core/topology.py).
"""
import json
import os
import queue
import threading
import tkinter
from tkinter import filedialog, messagebox, simpledialog, ttk

import components_bridge
from core.layered_store import DEFAULT_LAYER, LayeredStore, VisibleView
from core.state_history import StateHistory
from core.plan_import import find_image, parse_import
from core.polygon_union import union_polygons
from core.plan_io import load_plan, recognition_to_features, save_plan
from core.plan_session import PlanSession  # noqa: F401 — для подсказок типов
from core.topology import close_gaps_in_store
from mapview.tk_canvas import DEFAULT_POLYGON_COLOR, MapCanvas
from .tk_attrs_panel import AttrsPanel
from .tk_image_overlay import load_image_bgra
from .tk_hotkeys import hotkey_action
from .tk_layers_panel import LayersPanel
from .tk_object_manager import ObjectManager
from .tk_plan_render import PlanBackdrop  # noqa: F401 — реэкспорт
from .tk_plan_tools import VertexEditTool
from .tk_snapping import SnappingManager
from .tk_statusbar import StatusBar
from .tk_toolbar import ROW_BREAK, Toolbar
from .tk_tools import (
    CircleTool, DeleteTool, LineTool, MoveTool, MultiSelectTool,
    OvalTool, PanTool, PointTool, PolygonTool, SquareTool,
    TransformTool, ZoomClickTool,
)
from .tk_undo import UndoManager

PLAN_TOOL_DEFS = [
    ("pan",      "✋ Перемещение"),
    ("zoom_in",  "🔍+ Приблизить"),
    ("zoom_out", "🔍− Отдалить"),
    ("home",     "🏠 Вписать план"),
    None,
    ("select",   "↖ Выбор / вершины"),
    ("multiselect", "⬚ Мультивыбор"),
    ("move",     "✥ Двигать"),
    ("transform", "⤢ Масштаб/поворот"),
    ROW_BREAK,
    ("point",    "📍 Точка"),
    ("line",     "〰 Линия"),
    ("polygon",  "⬡ Полигон"),
    ("square",   "⬜ Квадрат"),
    ("circle",   "⭕ Круг"),
    ("oval",     "🥚 Овал"),
    None,
    ("delete",   "🗑 Удалить"),
]

DEFAULT_SNAP_PX = 12        # радиус прилипания при рисовании, пиксели ЭКРАНА
DEFAULT_WELD_PX = 6         # допуск «Склеить зазоры», пиксели ПЛАНА
BACKDROP_OPACITY = 0.6
DEFAULT_FILL_OPACITY = 0.3
POLL_MS = 150
CREATING_TOOLS = {"point", "line", "polygon", "square", "circle", "oval"}


class PlanEditor:
    def __init__(self, master, floor: int = 1, on_close=None, recognizer=None,
                 session=None):
        self.master = master
        # PlanSession — автосохранение работы; None — не сохранять (тесты)
        self.session = session
        self._autosave_id = None
        self.on_close = on_close
        # Подменяется в тестах; по умолчанию — настоящий распознаватель.
        self.recognizer = recognizer or components_bridge.recognize_plan

        self.top = tkinter.Toplevel(master)
        self.top.title("Редактор плана")
        self.top.geometry("1180x760")
        self.top.protocol("WM_DELETE_WINDOW", self.close)

        self.image_path = None       # файл, который сейчас лежит под объектами
        self.source_image = None     # исходный скан (для повторного распознавания)
        self.image_size = None
        self.plan_path = None
        self.backdrop = None  # создаётся ниже, когда есть холст
        self._dirty = False
        self._loading = False
        self._commit_pending = False
        self._commit_after_id = None
        self._recognition_queue = None
        self._pending_actions = {}

        # ── раскладка ────────────────────────────────────────────────────
        self.toolbar = Toolbar(self.top, tool_defs=PLAN_TOOL_DEFS)
        self.toolbar.frame.pack(side="top", fill="x")
        self._build_action_bar()

        self.status = StatusBar(self.top)
        self.status.frame.pack(side="bottom", fill="x")

        paned = tkinter.PanedWindow(self.top, orient="horizontal", sashwidth=4)
        paned.pack(side="top", fill="both", expand=True)
        self.layers_panel = LayersPanel(paned)
        self.canvas = MapCanvas(paned, tile_cache_dir=None)
        self.canvas.polygon_fill = False  # контур поверх подложки, а не заливка
        self.attrs_panel = AttrsPanel(paned)
        paned.add(self.layers_panel.frame, width=290, minsize=250)
        paned.add(self.canvas.widget, width=700, stretch="always")
        paned.add(self.attrs_panel.frame, width=260, minsize=200)

        # ── данные ────────────────────────────────────────────────────────
        self.store = LayeredStore()
        self.undo_mgr = UndoManager()
        self.obj_mgr = ObjectManager(self.store, self.undo_mgr)
        self.obj_mgr.current_floor = floor
        # прилипаем ко всему видимому (и к заблокированным слоям), а не
        # только к тому, что сейчас можно редактировать
        self.snapping = SnappingManager(VisibleView(self.store),
                                        tolerance_px=DEFAULT_SNAP_PX)
        self._selection = []
        self._selected_geom_type = "Point"

        self.obj_mgr.object_created.connect(self._on_store_changed)
        self.obj_mgr.object_deleted.connect(self._on_store_changed)
        self.obj_mgr.object_updated.connect(self._on_store_changed)

        self.layers_panel.layer_toggled.connect(self._on_layer_toggled)
        self.layers_panel.active_changed.connect(self._on_active_layer_changed)
        self.layers_panel.add_requested.connect(self.add_layer_dialog)
        self.layers_panel.rename_requested.connect(self.rename_layer_dialog)
        self.layers_panel.delete_requested.connect(self.delete_layer_dialog)

        # «Дно» холста (картинка + заливка) создаётся один раз: картинку
        # потом подменяют через set_image, подписки на redraw не копятся.
        self.backdrop = PlanBackdrop(self.canvas)
        self.backdrop.opacity = self.opacity_scale.get() / 100.0
        self.backdrop.fill_opacity = self.fill_scale.get() / 100.0
        self.backdrop.fill_provider = self._fill_items
        self.canvas.add_redraw_callback(self.backdrop.redraw)

        self._build_tools()
        self.toolbar.tool_changed.connect(self._on_tool_changed)

        self.attrs_panel.attrs_saved.connect(self._on_attrs_saved)
        self.attrs_panel.delete_requested.connect(self._on_delete_requested)
        self.attrs_panel.multi_attrs_saved.connect(self._on_multi_attrs_saved)
        self.attrs_panel.multi_delete_requested.connect(self._on_multi_delete_requested)
        self.attrs_panel.merge_requested.connect(self._on_merge_requested)
        self.attrs_panel.duplicate_requested.connect(self._duplicate_items)
        self.canvas.feature_double_clicked.connect(self._on_feature_double_clicked)

        self._bind_keys()
        self._focus_canvas_on_click()
        self._reset_history()
        self.toolbar.activate("select")
        self._refresh_layers_panel()
        self._update_title()

    # ─── панель действий ─────────────────────────────────────────────────

    def _build_action_bar(self):
        # Две строки: в одну не влезает при обычной ширине окна.
        bar = ttk.Frame(self.top)
        bar.pack(side="top", fill="x", pady=(0, 2))
        bar2 = ttk.Frame(self.top)
        bar2.pack(side="top", fill="x", pady=(0, 2))

        files = ttk.LabelFrame(bar, text="План")
        files.pack(side="left", padx=4)
        ttk.Button(files, text="Подложка…", command=self.open_backdrop_dialog
                   ).pack(side="left", padx=2, pady=2)
        self.recognize_btn = ttk.Button(files, text="Распознать",
                                        command=self.recognize_dialog)
        self.recognize_btn.pack(side="left", padx=2, pady=2)
        ttk.Button(files, text="Импорт JSON…", command=self.import_json_dialog
                   ).pack(side="left", padx=2, pady=2)
        ttk.Button(files, text="Открыть…", command=self.open_plan_dialog
                   ).pack(side="left", padx=2, pady=2)
        ttk.Button(files, text="Сохранить", command=self.save
                   ).pack(side="left", padx=2, pady=2)
        ttk.Button(files, text="Сохранить как…", command=self.save_as
                   ).pack(side="left", padx=2, pady=2)

        edit = ttk.LabelFrame(bar2, text="Правка")
        edit.pack(side="left", padx=4)
        self.undo_btn = ttk.Button(edit, text="↶ Отменить", command=self._undo,
                                   state="disabled")
        self.undo_btn.pack(side="left", padx=2, pady=2)
        self.redo_btn = ttk.Button(edit, text="↷ Вернуть", command=self._redo,
                                   state="disabled")
        self.redo_btn.pack(side="left", padx=2, pady=2)

        snap = ttk.LabelFrame(bar2, text="Прилипание")
        snap.pack(side="left", padx=4)
        self.snap_enabled = tkinter.BooleanVar(value=True)
        ttk.Checkbutton(snap, text="вкл.", variable=self.snap_enabled
                        ).pack(side="left", padx=2)
        ttk.Label(snap, text="радиус, px экрана").pack(side="left")
        self.snap_px = tkinter.IntVar(value=DEFAULT_SNAP_PX)
        ttk.Spinbox(snap, from_=2, to=60, width=4, textvariable=self.snap_px
                    ).pack(side="left", padx=2, pady=2)

        fill = ttk.LabelFrame(bar2, text="Заливка")
        fill.pack(side="left", padx=4)
        ttk.Label(fill, text="прозрачность").pack(side="left")
        self.fill_scale = ttk.Scale(fill, from_=0, to=100, length=110,
                                    command=self._on_fill_opacity)
        self.fill_scale.set(DEFAULT_FILL_OPACITY * 100)
        self.fill_scale.pack(side="left", padx=2, pady=2)

        gaps = ttk.LabelFrame(bar2, text="Зазоры")
        gaps.pack(side="left", padx=4)
        ttk.Label(gaps, text="допуск, px плана").pack(side="left")
        self.weld_px = tkinter.DoubleVar(value=DEFAULT_WELD_PX)
        ttk.Spinbox(gaps, from_=0.5, to=100, increment=0.5, width=5,
                    textvariable=self.weld_px).pack(side="left", padx=2, pady=2)
        ttk.Button(gaps, text="Склеить", command=self.close_gaps
                   ).pack(side="left", padx=2, pady=2)

        back = ttk.LabelFrame(bar, text="Вид")
        back.pack(side="left", padx=4)
        self.labels_visible = tkinter.BooleanVar(value=True)
        ttk.Checkbutton(back, text="подписи", variable=self.labels_visible,
                        command=self._on_labels_visible).pack(side="left", padx=2)
        self.backdrop_visible = tkinter.BooleanVar(value=True)
        ttk.Checkbutton(back, text="подложка", variable=self.backdrop_visible,
                        command=self._on_backdrop_visible).pack(side="left", padx=2)
        self.opacity_scale = ttk.Scale(back, from_=5, to=100, length=100,
                                       command=self._on_opacity)
        self.opacity_scale.set(BACKDROP_OPACITY * 100)
        self.opacity_scale.pack(side="left", padx=2, pady=2)

    def _bind_keys(self):
        # Окно живёт внутри приложения, где на root навешены bind_all
        # (Ctrl/Cmd+Z/C/V -> главное окно). Событие из этого окна дошло бы и
        # до них — "break" на toplevel'е останавливает цепочку до bind_all.
        def bind(seqs, key, fn, in_entry_noop=True):
            def handler(event):
                if in_entry_noop and isinstance(
                        event.widget, (tkinter.Entry, ttk.Entry, ttk.Spinbox,
                                       tkinter.Text)):
                    return "break"  # сам Entry уже обработал (class-binding)
                self._debounced(key, fn)
                return "break"
            for seq in seqs:
                self.top.bind(seq, handler)

        # В полях ввода Tk своей отмены текста не имеет, а фокус остаётся в
        # спинбоксе/атрибутах и после клика по кнопкам (ttk-кнопки на macOS
        # фокус не забирают) — поэтому undo/redo работают и оттуда.
        bind(("<Control-z>", "<Command-z>", "<<Undo>>"), "undo", self._undo,
             in_entry_noop=False)
        bind(("<Control-Z>", "<Command-Z>", "<Control-y>", "<<Redo>>"),
             "redo", self._redo, in_entry_noop=False)
        bind(("<Control-c>", "<Command-c>", "<<Copy>>"), "copy", self._copy)
        bind(("<Control-v>", "<Command-v>", "<<Paste>>"), "paste", self._paste)
        bind(("<Control-s>", "<Command-s>"), "save", self.save, in_entry_noop=False)

        # Русская (и любая не-латинская) раскладка: ⌘Z приходит как
        # Cyrillic_ya, и привязки выше не срабатывают. Ловим сочетание по
        # символу/коду клавиши. Для латиницы этот биндинг не вызывается —
        # более конкретные <Command-z> и т.п. перекрывают <Key>.
        actions = {"undo": self._undo, "redo": self._redo, "copy": self._copy,
                   "paste": self._paste, "save": self.save}

        def on_key(event):
            action = hotkey_action(event)
            if action is None:
                return None
            if isinstance(event.widget, (tkinter.Entry, ttk.Entry, ttk.Spinbox,
                                         tkinter.Text)) and action in ("copy", "paste"):
                event.widget.event_generate(
                    "<<Copy>>" if action == "copy" else "<<Paste>>")
                return "break"
            self._debounced(action, actions[action])
            return "break"

        self.top.bind("<Key>", on_key)

    def _focus_canvas_on_click(self):
        """Клик по карте переводит на неё клавиатурный фокус (иначе после
        ввода в поле допуска/атрибутов фокус остаётся там). Отдельный bindtag,
        а не bind на виджете: инструменты при смене снимают свои биндинги на
        <ButtonPress-1> целиком и унесли бы за собой и этот."""
        tag = f"PlanCanvasFocus{id(self)}"
        self.canvas.widget.bindtags((tag,) + self.canvas.widget.bindtags())
        self.top.bind_class(tag, "<ButtonPress-1>",
                            lambda e: e.widget.focus_set(), add="+")

    def _debounced(self, key, fn):
        if self._pending_actions.get(key):
            return
        self._pending_actions[key] = True
        self.top.after_idle(lambda: self._pending_actions.pop(key, None))
        fn()

    # ─── инструменты ─────────────────────────────────────────────────────

    def _snap_fn(self, point, exclude=None):
        if not self.snap_enabled.get():
            return point
        try:
            self.snapping.tolerance_px = max(1, int(self.snap_px.get()))
        except (tkinter.TclError, ValueError):
            pass  # пустое поле при наборе — оставляем прежний радиус
        snapped = self.snapping.snap(point, self.canvas.meters_per_pixel,
                                     floor=self.obj_mgr.current_floor,
                                     exclude=exclude)
        return snapped if snapped is not None else point

    def _build_tools(self):
        snap = self._snap_fn
        tool_select = VertexEditTool(self.canvas, self.store,
                                     get_selection=lambda: self._selection,
                                     snap_fn=snap)
        tool_multi = MultiSelectTool(self.canvas, self.store,
                                     get_selection=lambda: self._selection)
        tool_point = PointTool(self.canvas, snap_fn=snap)
        tool_line = LineTool(self.canvas, snap_fn=snap)
        tool_polygon = PolygonTool(self.canvas, snap_fn=snap)
        tool_circle = CircleTool(self.canvas, snap_fn=snap)
        tool_oval = OvalTool(self.canvas, snap_fn=snap)
        tool_square = SquareTool(self.canvas, snap_fn=snap)
        tool_delete = DeleteTool(self.canvas, self.store)
        tool_move = MoveTool(self.canvas, self.store)
        tool_transform = TransformTool(self.canvas, self.store)

        tool_select.object_selected.connect(self._on_object_selected)
        tool_select.selection_cleared.connect(lambda: self._on_selection_changed([]))
        tool_select.selection_changed.connect(self._on_selection_changed)
        tool_multi.selection_changed.connect(self._on_selection_changed)
        tool_point.point_created.connect(self.obj_mgr.create_point)
        tool_line.line_created.connect(self.obj_mgr.create_line)
        for t in (tool_polygon, tool_circle, tool_oval, tool_square):
            t.polygon_created.connect(self.obj_mgr.create_polygon)
        tool_delete.object_deleted.connect(
            lambda obj_id, gt: self.obj_mgr.delete(obj_id, gt))
        for t in (tool_select, tool_move, tool_transform):
            t.geom_changed.connect(self._on_geometry_changed)

        self.tools = {
            "pan": PanTool(self.canvas),
            "zoom_in": ZoomClickTool(self.canvas, zoom_in=True),
            "zoom_out": ZoomClickTool(self.canvas, zoom_in=False),
            "select": tool_select, "multiselect": tool_multi,
            "point": tool_point, "line": tool_line, "polygon": tool_polygon,
            "circle": tool_circle, "oval": tool_oval, "square": tool_square,
            "delete": tool_delete,
            "move": tool_move, "transform": tool_transform,
        }
        self._current_tool = None

    def _on_tool_changed(self, name: str):
        if name == "home":
            self.fit_view()
            return
        if name not in self.tools:
            return
        if self._current_tool is not None:
            self._current_tool.deactivate()
        self._current_tool = self.tools[name]
        self._current_tool.activate()
        self.canvas.widget.focus_set()
        if name in CREATING_TOOLS and not self.store.layer_editable(
                self.store.active_layer):
            self.status.show(
                f"Слой «{self.store.active_layer}» скрыт или заблокирован — "
                "новые объекты не будут видны. Выберите другой слой.",
                timeout_ms=7000)

    # ─── данные <-> холст ────────────────────────────────────────────────

    def _refresh_canvas(self):
        self.canvas.set_features({
            gt: self.store.visible_features(gt)
            for gt in ("Point", "Line", "Polygon", "Relation")})

    def _on_store_changed(self, *args):
        if self._loading:
            return
        # слой объекту могли сменить правкой атрибута — заводим его в списке
        self.store.ensure_layers_from_features()
        self._mark_dirty()
        self._commit()
        self._refresh_layers_panel()
        self._refresh_canvas()

    def _on_geometry_changed(self, obj_id, geom_type, geometry):
        self._mark_dirty()
        self._commit()
        self._refresh_canvas()
        self.status.show(f"Геометрия {obj_id} изменена")

    # ─── история (Ctrl+Z / Ctrl+Shift+Z) ─────────────────────────────────

    def _reset_history(self):
        self._commit_pending = False
        self.history = StateHistory(self.store.snapshot())
        self._update_history_buttons()

    def _update_history_buttons(self):
        self.undo_btn.config(state="normal" if self.history.can_undo() else "disabled")
        self.redo_btn.config(state="normal" if self.history.can_redo() else "disabled")

    def _commit(self):
        """Фиксирует состояние в истории. Откладывается до простоя Tk: одно
        действие пользователя может поднять несколько сигналов (объединение
        = удаление + создание) — в историю это должен быть один шаг."""
        if self._loading or self._commit_pending:
            return
        self._commit_pending = True
        self._commit_after_id = self.top.after_idle(self._flush_commit)
        self._schedule_autosave()

    def _flush_commit(self):
        if not self._commit_pending:
            return
        self._commit_pending = False
        self.history.commit(self.store.snapshot())
        self._update_history_buttons()

    def _undo(self):
        self._flush_commit()
        state = self.history.undo()
        if state is None:
            self.status.show("Нечего отменять", timeout_ms=2000)
            return
        self._apply_state(state)
        self._update_history_buttons()
        self.status.show("Отменено. Ctrl+Shift+Z — вернуть", timeout_ms=2500)

    def _redo(self):
        self._flush_commit()
        state = self.history.redo()
        if state is None:
            self.status.show("Нечего возвращать", timeout_ms=2000)
            return
        self._apply_state(state)
        self._update_history_buttons()
        self.status.show("Возвращено", timeout_ms=2000)

    def _apply_state(self, state):
        self.store.restore(state)
        self.obj_mgr.sync_counters()
        self._selection = []
        self.canvas.set_selection([])
        self.attrs_panel.clear()
        self._mark_dirty()
        self._refresh_layers_panel()
        self._refresh_canvas()

    def _mark_dirty(self):
        self._schedule_autosave()
        if not self._dirty:
            self._dirty = True
            self._update_title()

    def _update_title(self):
        name = os.path.basename(self.plan_path) if self.plan_path else "без имени"
        self.top.title(f"Редактор плана — {name}{' *' if self._dirty else ''}")

    def _replace_features(self, features, layers=None):
        """features: [(geom_type, geometry_canvas, attrs), ...] — полная
        замена содержимого редактора (распознавание/открытие плана).
        layers — набор слоёв с флагами (иначе выводится из attrs["layer"])."""
        self._loading = True
        try:
            self.obj_mgr.clear()
            self.store.reset_layers(layers)
            self.obj_mgr.load_features(
                [(gt, geom, dict(attrs)) for gt, geom, attrs in features],
                self.obj_mgr.current_floor)
            self.store.ensure_layers_from_features()
            self.obj_mgr.sync_counters()
        finally:
            self._loading = False
        self._refresh_layers_panel()
        self._reset_history()  # новый документ — прежняя история не нужна
        self.undo_mgr = UndoManager()  # стек отмены от прежнего содержимого не нужен
        self.obj_mgr.undo_mgr = self.undo_mgr
        self._selection = []
        self.canvas.set_selection([])
        self.attrs_panel.clear()
        self._refresh_canvas()

    # ─── подложка и вид ──────────────────────────────────────────────────

    def load_backdrop(self, path: str) -> bool:
        bgra = load_image_bgra(path)
        if bgra is None:
            self.status.show(f"Не удалось открыть изображение: {path}")
            return False
        self.backdrop.set_image(bgra)
        self.image_path = path
        self.image_size = (self.backdrop.width, self.backdrop.height)
        self.fit_view()
        return True

    def _fill_items(self):
        """Что заливать: полигоны видимых слоёв (и скрытые слои — не рисуем)."""
        hidden = self.canvas.get_hidden_floors()
        return [(f["geometry"], f["attrs"].get("color") or DEFAULT_POLYGON_COLOR)
                for f in self.store.visible_features("Polygon")
                if f["attrs"].get("floor", 1) not in hidden]

    def open_backdrop_dialog(self):
        path = filedialog.askopenfilename(
            parent=self.top, title="Изображение плана здания",
            filetypes=[("Изображения", "*.png *.jpg *.jpeg *.tif *.tiff"),
                       ("Все файлы", "*.*")])
        if path and self.load_backdrop(path):
            self.source_image = path
            self._mark_dirty()
            self.status.show("Подложка загружена. «Распознать» — найти стены и комнаты")

    def fit_view(self):
        """Вписывает в окно подложку (если есть), иначе — все объекты."""
        self.top.update_idletasks()
        if self.image_size:
            w, h = self.image_size
            cx, cy, span_x, span_y = w / 2, -h / 2, w, h
        else:
            pts = []
            for gt in ("Point", "Line", "Polygon"):
                for f in self.store.all_features(gt):
                    pts.extend([f["geometry"]] if gt == "Point" else f["geometry"])
            if not pts:
                return
            xs, ys = [p[0] for p in pts], [p[1] for p in pts]
            cx, cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
            span_x, span_y = max(xs) - min(xs) or 100.0, max(ys) - min(ys) or 100.0
        mupp = max(span_x / max(self.canvas.width, 1),
                   span_y / max(self.canvas.height, 1)) * 1.05
        self.canvas.set_view(cx, cy, meters_per_pixel=mupp)

    def _on_backdrop_visible(self):
        if self.backdrop is not None:
            self.backdrop.set_visible(self.backdrop_visible.get())

    def _on_fill_opacity(self, value):
        if self.backdrop is not None:
            self.backdrop.set_fill_opacity(float(value) / 100.0)

    def _on_opacity(self, value):
        if self.backdrop is not None:
            self.backdrop.set_opacity(float(value) / 100.0)

    # ─── распознавание ───────────────────────────────────────────────────

    def recognize_dialog(self):
        if self._recognition_queue is not None:
            return  # уже идёт
        src = self.source_image
        if not src:
            self.open_backdrop_dialog()
            src = self.source_image
            if not src:
                return
        if self.store.count() and not messagebox.askyesno(
                "Распознать", "Текущие объекты плана будут заменены "
                "результатом распознавания. Продолжить?", parent=self.top):
            return
        stem, _ = os.path.splitext(src)
        self.start_recognition(src, stem + "_aligned.png")

    def start_recognition(self, src: str, aligned: str):
        """Распознавание — отдельный процесс на секунды-минуты: считаем в
        фоновом потоке, а Tk трогаем только из главного (опрос очереди)."""
        self._recognition_queue = q = queue.Queue()
        self.recognize_btn.config(state="disabled")
        self.status.show("Распознавание плана…", timeout_ms=0)

        def work():
            try:
                q.put(("ok", self.recognizer(src, save_aligned=aligned)))
            except Exception as e:  # noqa: BLE001 — показываем любую причину
                q.put(("error", str(e)))

        threading.Thread(target=work, daemon=True).start()
        self.top.after(POLL_MS, lambda: self._poll_recognition(src, aligned))

    def _poll_recognition(self, src: str, aligned: str):
        q = self._recognition_queue
        if q is None:
            return
        try:
            kind, payload = q.get_nowait()
        except queue.Empty:
            self.top.after(POLL_MS, lambda: self._poll_recognition(src, aligned))
            return
        self._recognition_queue = None
        self.recognize_btn.config(state="normal")
        if kind == "error":
            self.status.show("Распознавание не удалось")
            messagebox.showerror("Распознать", payload, parent=self.top)
            return
        self.apply_recognition(payload, src, aligned)

    def apply_recognition(self, recog: dict, src: str, aligned: str):
        # Координаты результата — в пикселях ВЫРОВНЕННОГО снимка: подложкой
        # должен быть он, а не исходный скан.
        if os.path.exists(aligned):
            self.load_backdrop(aligned)
        self.source_image = src
        features = recognition_to_features(recog, self.obj_mgr.current_floor)
        self._replace_features(features)
        self._mark_dirty()
        self.status.show(f"Распознано объектов: {len(features)}")

    # ─── слои ────────────────────────────────────────────────────────────

    def _refresh_layers_panel(self):
        self.layers_panel.refresh(
            self.store.layers, self.store.layer_counts(), self.store.active_layer)

    def _after_layers_changed(self):
        """Видимость/блокировка/состав слоёв поменялись: выделение могло
        попасть на недоступный объект, холст и панель надо перерисовать."""
        still = [(gt, oid) for gt, oid in self._selection
                 if (f := self.store.find(gt, oid)) is not None
                 and self.store.is_editable(f)]
        if still != self._selection:
            self._selection = still
            self.canvas.set_selection(still)
            if not still:
                self.attrs_panel.clear()
        self._mark_dirty()
        self._commit()
        self._refresh_layers_panel()
        self._refresh_canvas()

    def _on_layer_toggled(self, name: str, key: str, value: bool):
        self.store.set_flags(name, **{key: value})
        self._after_layers_changed()
        state = {"visible": "показан" if value else "скрыт",
                 "locked": "заблокирован" if value else "разблокирован"}[key]
        self.status.show(f"Слой «{name}» {state}", timeout_ms=2500)

    def _on_active_layer_changed(self, name: str):
        self.store.active_layer = name
        if not self.store.layer_editable(name):
            self.status.show(
                f"Слой «{name}» скрыт или заблокирован — рисовать в нём нельзя",
                timeout_ms=5000)

    def add_layer_dialog(self):
        name = simpledialog.askstring("Новый слой", "Название слоя:", parent=self.top)
        if name is None:
            return
        if not self.store.add_layer(name):
            self.status.show("Слой с таким именем уже есть (или имя пустое)")
            return
        self.store.active_layer = name.strip()
        self._after_layers_changed()

    def rename_layer_dialog(self, name: str):
        new = simpledialog.askstring("Переименовать слой", "Новое название:",
                                     initialvalue=name, parent=self.top)
        if new is None or new.strip() == name:
            return
        if not self.store.rename_layer(name, new):
            self.status.show("Не переименовано: имя пустое или уже занято")
            return
        self._after_layers_changed()

    def delete_layer_dialog(self, name: str):
        if len(self.store.layers) == 1:
            self.status.show("Нельзя удалить последний слой")
            return
        count = self.store.layer_counts().get(name, 0)
        if not messagebox.askyesno(
                "Удалить слой",
                f"Удалить слой «{name}» вместе с объектами ({count})?\n"
                "Отменить это действие нельзя.", parent=self.top):
            return
        self.store.delete_layer(name)
        self._after_layers_changed()
        self.status.show(f"Слой «{name}» удалён, объектов: {count}")

    def _on_labels_visible(self):
        self.canvas.show_labels = self.labels_visible.get()
        self.canvas.redraw()

    # ─── импорт JSON ─────────────────────────────────────────────────────

    def import_json_dialog(self):
        paths = filedialog.askopenfilenames(
            parent=self.top, title="JSON с комнатами / стенами",
            filetypes=[("JSON", "*.json"), ("Все файлы", "*.*")])
        for path in paths:
            self.import_json(path)

    def import_json(self, path: str) -> bool:
        """Файл -> слои. Картинку плана подтягивает сам, если она ещё не
        загружена (имя берётся из поля "image" рядом с JSON). Слой с тем же
        именем после подтверждения заменяется — повторный импорт не плодит
        дубликаты."""
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            result = parse_import(data, self.obj_mgr.current_floor)
        except (OSError, ValueError, KeyError, TypeError) as e:
            messagebox.showerror("Импорт JSON", f"{os.path.basename(path)}: {e}",
                                 parent=self.top)
            return False

        had_backdrop = self.image_size is not None
        if not had_backdrop:
            image = find_image(result["image"], path)
            if image and self.load_backdrop(image):
                self.source_image = image
        if result["size"] and self.image_size and result["size"] != self.image_size:
            messagebox.showwarning(
                "Импорт JSON",
                f"Размер в файле {result['size'][0]}×{result['size'][1]}, а подложка "
                f"{self.image_size[0]}×{self.image_size[1]} — объекты могут не лечь "
                "на картинку.", parent=self.top)

        counts = self.store.layer_counts()
        clash = [l["name"] for l in result["layers"] if counts.get(l["name"])]
        if clash and not messagebox.askyesno(
                "Импорт JSON",
                "Слои уже есть: " + ", ".join(f"«{n}»" for n in clash) +
                ".\nЗаменить их содержимое импортируемым? Правки в них будут потеряны.",
                parent=self.top):
            return False

        added = self.apply_import(result, replace=clash)
        if not had_backdrop and not self.image_size:
            self.fit_view()
        self.status.show(
            f"{os.path.basename(path)}: слоёв {len(result['layers'])}, объектов {added}")
        return True

    def apply_import(self, result: dict, replace=()) -> int:
        """Добавляет слои и объекты разобранного импорта; слои из replace
        предварительно очищаются. Возвращает число добавленных объектов."""
        self._loading = True
        try:
            # Нетронутый пустой «Основной» после импорта только мешает:
            # убираем его и делаем активным первый импортированный слой.
            pristine = (list(self.store.layers) == [DEFAULT_LAYER]
                        and self.store.count() == 0)
            for name in replace:
                self.store.clear_layer(name)
            for layer in result["layers"]:
                self.store.add_layer(layer["name"], layer["visible"], layer["locked"])
            self.obj_mgr.sync_counters()
            taken = {(gt, f["attrs"]["id"]) for gt in ("Point", "Line", "Polygon", "Relation")
                     for f in self.store.all_features(gt)}
            parsed = []
            for geom_type, geometry, attrs in result["features"]:
                attrs = dict(attrs)
                base, n = attrs.get("id"), 1
                while base and (geom_type, attrs["id"]) in taken:
                    n += 1
                    attrs["id"] = f"{base}_{n}"
                taken.add((geom_type, attrs.get("id")))
                parsed.append((geom_type, geometry, attrs))
            if pristine and result["layers"]:
                del self.store.layers[DEFAULT_LAYER]
                self.store.active_layer = next(
                    (l["name"] for l in result["layers"]
                     if self.store.layer_editable(l["name"])),
                    result["layers"][0]["name"])
            self.obj_mgr.load_features(parsed, self.obj_mgr.current_floor)
            self.obj_mgr.sync_counters()
        finally:
            self._loading = False
        self._mark_dirty()
        self._commit()
        self._refresh_layers_panel()
        self._refresh_canvas()
        return len(result["features"])

    # ─── склейка зазоров ─────────────────────────────────────────────────

    def close_gaps(self):
        try:
            tolerance = float(self.weld_px.get())
        except (tkinter.TclError, ValueError):
            self.status.show("Допуск склейки должен быть числом")
            return
        stats, _ = close_gaps_in_store(
            self.store, tolerance, floor=self.obj_mgr.current_floor)
        if not stats["changed"]:
            self.status.show("Зазоров в пределах допуска не найдено")
            return
        self._mark_dirty()
        self._commit()
        self._refresh_canvas()
        self.status.show(
            f"Склейка: изменено объектов {stats['changed']}, "
            f"сведено вершин {stats['welded']}, прижато к рёбрам {stats['snapped']}. "
            "«↶ Отменить» — вернуть")

    # ─── файл плана ──────────────────────────────────────────────────────

    def open_plan_dialog(self):
        if not self._confirm_discard():
            return
        path = filedialog.askopenfilename(
            parent=self.top, title="Открыть план",
            filetypes=[("План", "*.plan.json *.json"), ("Все файлы", "*.*")])
        if path:
            self.open_plan(path)

    def open_plan(self, path: str) -> bool:
        try:
            plan = load_plan(path)
        except (OSError, ValueError, KeyError) as e:
            messagebox.showerror("Открыть план", f"Не удалось открыть: {e}",
                                 parent=self.top)
            return False
        self.obj_mgr.current_floor = plan["floor"]
        self.plan_path = path
        if plan["image"] and os.path.exists(plan["image"]):
            self.load_backdrop(plan["image"])
            self.source_image = plan["image"]
        elif plan["image"]:
            self.status.show(f"Подложка не найдена: {plan['image']}", timeout_ms=8000)
        self._replace_features(plan["features"], plan["layers"])
        self._dirty = False
        self._update_title()
        if not self.image_size:
            self.fit_view()
        self.status.show(f"Открыт план: {os.path.basename(path)}, "
                         f"объектов: {len(plan['features'])}")
        self._autosave()
        return True

    def save(self) -> bool:
        if not self.plan_path:
            return self.save_as()
        return self._write(self.plan_path)

    def save_as(self) -> bool:
        initial = (os.path.splitext(self.image_path)[0] + ".plan.json"
                   if self.image_path else "plan.json")
        path = filedialog.asksaveasfilename(
            parent=self.top, title="Сохранить план",
            initialdir=os.path.dirname(initial) or None,
            initialfile=os.path.basename(initial), defaultextension=".json",
            filetypes=[("План", "*.json")])
        if not path:
            return False
        return self._write(path)

    def _write(self, path: str) -> bool:
        try:
            save_plan(path, self.image_path, self.image_size,
                      self.obj_mgr.current_floor, self.store,
                      layers=self.store.layers_as_list())
        except OSError as e:
            messagebox.showerror("Сохранить план", f"Ошибка записи: {e}",
                                 parent=self.top)
            return False
        self.plan_path = path
        self._dirty = False
        self._update_title()
        self._autosave()
        self.status.show(f"Сохранено: {path}")
        return True

    # ─── автосохранение и «продолжить с места остановки» ────────────────

    AUTOSAVE_DELAY_MS = 1500

    def _has_content(self) -> bool:
        return bool(self.image_path) or any(
            self.store.all_features(gt) for gt in ("Point", "Line", "Polygon", "Relation"))

    def _schedule_autosave(self):
        if self.session is None or self._loading or self._autosave_id is not None:
            return
        self._autosave_id = self.top.after(self.AUTOSAVE_DELAY_MS, self._autosave)

    def _autosave(self) -> bool:
        """Пишет снимок работы в сессию. Ошибки диска не мешают работе —
        только сообщение в строке состояния."""
        if self._autosave_id is not None:
            try:
                self.top.after_cancel(self._autosave_id)
            except tkinter.TclError:
                pass
            self._autosave_id = None
        if self.session is None or self._loading or not self._has_content():
            return False
        try:
            self.session.write(
                lambda path: save_plan(
                    path, self.image_path, self.image_size,
                    self.obj_mgr.current_floor, self.store,
                    layers=self.store.layers_as_list()),
                plan_path=self.plan_path, source_image=self.source_image,
                dirty=self._dirty, floor=self.obj_mgr.current_floor,
                objects=sum(self.store.count(gt) for gt in
                            ("Point", "Line", "Polygon", "Relation")))
        except OSError as e:
            self.status.show(f"Автосохранение не удалось: {e}", timeout_ms=6000)
            return False
        return True

    def offer_restore(self) -> bool:
        """При открытии редактора: если есть прошлая работа — спрашивает,
        продолжить ли её. True — работа загружена."""
        if self.session is None:
            return False
        meta = self.session.read_meta()
        if meta is None:
            return False
        name = os.path.basename(meta["plan_path"]) if meta.get("plan_path") else "без имени"
        when = str(meta.get("saved_at", "")).replace("T", " ")[:16]
        if meta.get("dirty"):
            text = (f"Открыть последнюю работу?\n\nПлан: {name}\n"
                    f"Объектов: {meta.get('objects', '?')}, сохранено {when}\n"
                    "В ней есть изменения, не записанные в файл плана.")
        else:
            text = (f"Открыть последний план?\n\n{name}\n"
                    f"Объектов: {meta.get('objects', '?')}, {when}")
        if not messagebox.askyesno("Редактор плана", text, parent=self.top):
            return False
        return self.restore_session(meta)

    def restore_session(self, meta: dict | None = None) -> bool:
        meta = meta or (self.session.read_meta() if self.session else None)
        if meta is None:
            return False
        plan_path = meta.get("plan_path")
        if not meta.get("dirty") and plan_path and os.path.exists(plan_path):
            return self.open_plan(plan_path)  # без правок — берём сам файл
        try:
            plan = load_plan(self.session.plan_file)
        except (OSError, ValueError, KeyError) as e:
            messagebox.showerror("Редактор плана", f"Не удалось восстановить: {e}",
                                 parent=self.top)
            return False
        self.obj_mgr.current_floor = plan["floor"]
        self.plan_path = plan_path
        if plan["image"] and os.path.exists(plan["image"]):
            self.load_backdrop(plan["image"])
        elif plan["image"]:
            self.status.show(f"Подложка не найдена: {plan['image']}", timeout_ms=8000)
        self.source_image = meta.get("source_image") or plan["image"]
        self._replace_features(plan["features"], plan["layers"])
        self._dirty = bool(meta.get("dirty"))
        self._update_title()
        if not self.image_size:
            self.fit_view()
        self.status.show(f"Восстановлена прошлая работа: объектов {len(plan['features'])}"
                         + (" (не сохранено в файл)" if self._dirty else ""))
        return True

    def _confirm_discard(self) -> bool:
        """True — можно продолжать (сохранили/отказались от правок)."""
        if not self._dirty:
            return True
        extra = ("\n\n«Нет» — в файл не записывать: работа всё равно останется "
                 "в автосохранении, и при следующем открытии редактора "
                 "предложим продолжить." if self.session is not None else "")
        answer = messagebox.askyesnocancel(
            "Редактор плана", "Сохранить изменения плана в файл?" + extra,
            parent=self.top)
        if answer is None:
            return False
        return self.save() if answer else True

    def close(self):
        if not self._confirm_discard():
            return
        self._flush_commit()
        if self._commit_after_id is not None:
            self.top.after_cancel(self._commit_after_id)
        self._autosave()  # финальный снимок (отменяет и отложенный таймер)
        self.status.cancel()
        self.top.destroy()
        if self.on_close is not None:
            self.on_close()

    # ─── выбор/атрибуты (как в главном окне) ─────────────────────────────

    def _on_object_selected(self, obj_id, geom_type, attrs):
        self._selected_geom_type = geom_type
        self._selection = [(geom_type, obj_id)]
        self.canvas.set_selection(self._selection)
        self.attrs_panel.load_object(obj_id, geom_type, attrs)
        self.status.show(f"Выбран: {obj_id}", timeout_ms=3000)

    def _on_selection_changed(self, items):
        self._selection = list(items)
        self.canvas.set_selection(self._selection)
        if not items:
            self.attrs_panel.clear()
            return
        if len(items) == 1:
            geom_type, obj_id = items[0]
            feature = self.store.find(geom_type, obj_id)
            if feature is None:
                self.attrs_panel.clear()
            else:
                self._on_object_selected(obj_id, geom_type, dict(feature["attrs"]))
            return
        loaded = [(obj_id, gt, dict(f["attrs"])) for gt, obj_id in items
                  if (f := self.store.find(gt, obj_id)) is not None]
        self.attrs_panel.load_multi(loaded)
        self.status.show(f"Выделено объектов: {len(loaded)}", timeout_ms=3000)

    def _on_feature_double_clicked(self, geom_type, obj_id):
        feature = self.store.find(geom_type, obj_id)
        if feature is not None:
            self._on_object_selected(obj_id, geom_type, dict(feature["attrs"]))

    def _on_attrs_saved(self, obj_id, attrs):
        self.obj_mgr.save_attrs(obj_id, self._selected_geom_type, attrs)

    def _on_delete_requested(self, obj_id):
        self.obj_mgr.delete(obj_id, self._selected_geom_type)
        self.attrs_panel.clear()

    def _on_multi_attrs_saved(self, items, attrs):
        for obj_id, geom_type in items:
            self.obj_mgr.save_attrs(obj_id, geom_type, attrs)
        self.status.show(f"Изменено объектов: {len(items)}")

    def _on_multi_delete_requested(self, items):
        for obj_id, geom_type in items:
            self.obj_mgr.delete(obj_id, geom_type)
        self._selection = []
        self.canvas.set_selection([])
        self.attrs_panel.clear()
        self.status.show(f"Удалено объектов: {len(items)}")

    def _on_merge_requested(self, items):
        if len(items) >= 2 and {gt for _, gt in items} == {"Polygon"}:
            self._merge_polygons(items)
            return
        # линии: склейка точек в порядке выбора (ObjectManager.merge)
        first = self.store.find(items[0][1], items[0][0]) if items else None
        layer = first["attrs"].get("layer") if first else None
        new_id = self.obj_mgr.merge(items)
        if new_id and layer:
            # результат остаётся в слое исходных объектов, а не в активном
            gt = items[0][1]
            self.store.set_attrs(gt, new_id, {"layer": layer})
            self._on_store_changed()
        self._selection = []
        self.canvas.set_selection([])
        self.attrs_panel.clear()
        self.status.show(
            f"Объединено в {new_id}" if new_id else
            "Не удалось объединить — нужно 2+ объектов одного типа (линия или полигон)")

    def _merge_polygons(self, items):
        """Полигоны -> один по общему контуру (core/polygon_union.py), а не
        выпуклая оболочка: соседние комнаты должны слиться без «захвата»
        пустого места. Допуск — тот же, что у «Склеить зазоры»."""
        features = [self.store.find(gt, oid) for oid, gt in items]
        features = [f for f in features if f is not None]
        try:
            tolerance = float(self.weld_px.get())
        except (tkinter.TclError, ValueError):
            tolerance = DEFAULT_WELD_PX
        result = union_polygons([f["geometry"] for f in features], tolerance)
        ring, holes = result.ring, result.holes
        if ring is None:
            self.status.show(
                "Не объединено: фигуры не соприкасаются в пределах допуска "
                f"({tolerance:g} px), допуск слишком велик для их размеров или форма "
                "сложная. Поправьте допуск в блоке «Зазоры» или сначала нажмите "
                "«Склеить».", timeout_ms=10000)
            return

        # у результата — слой и атрибуты первого выбранного; привязки к
        # исходному файлу и посчитанная площадь к новой фигуре не относятся
        base = {k: v for k, v in features[0]["attrs"].items()
                if k not in ("id", "area", "area_px", "src_id")}
        for obj_id, geom_type in items:
            self.obj_mgr.delete(obj_id, geom_type)
        prev_floor = self.obj_mgr.current_floor
        self.obj_mgr.current_floor = base.get("floor", prev_floor)
        try:
            new_id = self.obj_mgr.create_polygon(ring)
        finally:
            self.obj_mgr.current_floor = prev_floor
        self.store.set_attrs("Polygon", new_id, base)
        self._on_store_changed()  # слой/атрибуты могли поменяться
        self._on_selection_changed([("Polygon", new_id)])
        note = f" (дыр отброшено: {holes})" if holes else ""
        if result.approximate:
            note += (" — контуры неровные, объединено приблизительно (точность ~1 px); "
                     "при желании поправьте вершины")
        self.status.show(f"Объединено {len(features)} фигур в {new_id}{note}",
                         timeout_ms=9000 if result.approximate else 4000)

    def _duplicate_items(self, items):
        if not self.obj_mgr.copy_to_clipboard(items):
            return
        self._on_selection_changed(self.obj_mgr.paste_clipboard())

    def _copy(self):
        items = [(obj_id, gt) for gt, obj_id in self._selection]
        if self.obj_mgr.copy_to_clipboard(items):
            self.status.show("Скопировано", timeout_ms=2000)

    def _paste(self):
        created = self.obj_mgr.paste_clipboard()
        if created:
            self._on_selection_changed(created)
            self.status.show(f"Вставлено: {len(created)}", timeout_ms=2000)
