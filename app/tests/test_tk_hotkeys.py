import sys
import unittest
from types import SimpleNamespace

from ui.tk_hotkeys import hotkey_action

CMD = 0x8
CTRL = 0x4
SHIFT = 0x1


def ev(char="", state=0, keycode=0):
    return SimpleNamespace(char=char, state=state, keycode=keycode)


class TestHotkeyAction(unittest.TestCase):
    def test_ctrl_letters(self):
        self.assertEqual(hotkey_action(ev("z", CTRL)), "undo")
        self.assertEqual(hotkey_action(ev("Z", CTRL | SHIFT)), "redo")
        self.assertEqual(hotkey_action(ev("y", CTRL)), "redo")
        self.assertEqual(hotkey_action(ev("c", CTRL)), "copy")
        self.assertEqual(hotkey_action(ev("v", CTRL)), "paste")
        self.assertEqual(hotkey_action(ev("s", CTRL)), "save")

    def test_without_modifier_is_none(self):
        self.assertIsNone(hotkey_action(ev("z", 0)))
        self.assertIsNone(hotkey_action(ev("z", SHIFT)))

    def test_other_letters_are_none(self):
        self.assertIsNone(hotkey_action(ev("q", CTRL)))

    @unittest.skipUnless(sys.platform == "darwin", "только macOS")
    def test_command_with_russian_layout(self):
        # реальное событие при ⌘Z на русской раскладке: char='z', keycode=6<<24|ord('z')
        self.assertEqual(hotkey_action(ev("z", CMD, (6 << 24) | 0x7A)), "undo")
        self.assertEqual(hotkey_action(ev("Z", CMD | SHIFT, (6 << 24) | 0x5A)), "redo")

    @unittest.skipUnless(sys.platform == "darwin", "только macOS")
    def test_keycode_fallback_when_char_is_cyrillic(self):
        self.assertEqual(hotkey_action(ev("я", CMD, 6 << 24)), "undo")
        self.assertEqual(hotkey_action(ev("с", CMD, 8 << 24)), "copy")

    def test_alt_is_not_command_off_mac(self):
        if sys.platform != "darwin":
            self.assertIsNone(hotkey_action(ev("z", CMD)))


if __name__ == "__main__":
    unittest.main()
