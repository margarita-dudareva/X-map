"""Горячие клавиши, не зависящие от раскладки клавиатуры.

Tk сопоставляет ``<Command-z>`` / ``<Control-z>`` с keysym'ом нажатой
клавиши, а при русской раскладке это ``Cyrillic_ya`` — привязки не
срабатывают вовсе (на macOS Tk при этом не шлёт и ``<<Undo>>``). Здесь
сочетание определяется по символу, который ОС сообщает вместе с
модификатором (при ⌘/Ctrl это латинская буква), а если его нет — по
аппаратному коду клавиши.
"""
from __future__ import annotations

import sys

_SHIFT = 0x1
_CONTROL = 0x4
_COMMAND = 0x8  # Mod1: ⌘ на macOS (на других ОС это Alt — не учитываем)

# Виртуальные коды клавиш macOS (ANSI), не зависят от раскладки.
_MAC_KEYCODES = {6: "z", 7: "x", 8: "c", 9: "v", 1: "s", 16: "y"}


def _letter(event) -> str | None:
    char = getattr(event, "char", "") or ""
    if len(char) == 1 and char.isascii() and char.isalpha():
        return char.lower()
    if sys.platform == "darwin":
        # на macOS keycode = (виртуальный код << 24) | символ
        code = int(getattr(event, "keycode", 0)) >> 24
        return _MAC_KEYCODES.get(code)
    return None


def hotkey_action(event) -> str | None:
    """'undo' | 'redo' | 'copy' | 'paste' | 'save' для ⌘/Ctrl+буква, иначе None."""
    state = int(getattr(event, "state", 0))
    mod = _CONTROL | (_COMMAND if sys.platform == "darwin" else 0)
    if not state & mod:
        return None
    letter = _letter(event)
    if letter == "z":
        return "redo" if state & _SHIFT else "undo"
    if letter == "y":
        return "redo"
    if letter == "c":
        return "copy"
    if letter == "v":
        return "paste"
    if letter == "s":
        return "save"
    return None
