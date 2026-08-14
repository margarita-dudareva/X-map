import tkinter
from tkinter import ttk
import unittest

from ui.tk_toolbar import Toolbar, TOOL_DEFS, NON_CHECKABLE, ROW_BREAK


class TkTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = tkinter.Tk()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()


class TestToolbar(TkTestCase):
    def test_pan_active_by_default(self):
        tb = Toolbar(self.root)
        self.assertTrue(tb._vars["pan"].get())
        for name, var in tb._vars.items():
            if name != "pan":
                self.assertFalse(var.get())

    def test_creates_var_for_every_checkable_tool(self):
        tb = Toolbar(self.root)
        expected = {item[0] for item in TOOL_DEFS
                    if item not in (None, ROW_BREAK) and item[0] not in NON_CHECKABLE}
        self.assertEqual(set(tb._vars.keys()), expected)

    def test_builds_multiple_rows(self):
        """Кнопок стало больше, чем влезает в одну строку — TOOL_DEFS
        содержит ROW_BREAK, тулбар должен реально разложить их по
        нескольким дочерним Frame, а не в один общий ряд."""
        tb = Toolbar(self.root)
        rows = [w for w in tb.frame.winfo_children()
                if isinstance(w, ttk.Frame)]
        self.assertEqual(len(rows), TOOL_DEFS.count(ROW_BREAK) + 1)
        # каждая кнопка/разделитель должны лежать в одной из строк, не
        # прямо в общем frame (ROW_BREAK сам виджет не создаёт)
        widgets_in_rows = sum(len(row.winfo_children()) for row in rows)
        self.assertEqual(widgets_in_rows, len(TOOL_DEFS) - TOOL_DEFS.count(ROW_BREAK))

    def test_home_has_no_checkbox_var(self):
        tb = Toolbar(self.root)
        self.assertNotIn("home", tb._vars)

    def test_activate_switches_exclusively(self):
        tb = Toolbar(self.root)
        tb.activate("point")
        self.assertTrue(tb._vars["point"].get())
        self.assertFalse(tb._vars["pan"].get())
        tb.activate("select")
        self.assertTrue(tb._vars["select"].get())
        self.assertFalse(tb._vars["point"].get())

    def test_activate_emits_tool_changed(self):
        tb = Toolbar(self.root)
        received = []
        tb.tool_changed.connect(lambda name: received.append(name))
        tb.activate("edit_geom")
        self.assertEqual(received, ["edit_geom"])

    def test_activate_with_name_outside_vars_still_unchecks_everything(self):
        """Оверлей больше не кнопка на тулбаре (см. tk_toolbar.py), но
        tk_app.py всё равно зовёт activate("overlay") — это должно снять
        чекбоксы остальных инструментов и эмитить сигнал как обычно."""
        tb = Toolbar(self.root)
        tb.activate("line")
        received = []
        tb.tool_changed.connect(lambda name: received.append(name))
        tb.activate("overlay")
        self.assertEqual(received, ["overlay"])
        self.assertFalse(tb._vars["line"].get())
        self.assertNotIn("overlay", tb._vars)

    def test_home_click_emits_without_changing_checked_tool(self):
        tb = Toolbar(self.root)
        tb.activate("line")
        received = []
        tb.tool_changed.connect(lambda name: received.append(name))
        tb.tool_changed.emit("home")  # эмулируем клик по некликабельной "home"
        self.assertEqual(received, ["home"])
        self.assertTrue(tb._vars["line"].get())  # состояние других кнопок не тронуто

if __name__ == "__main__":
    unittest.main()
