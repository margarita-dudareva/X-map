"""Автотест 13.4: ни один компонент не импортирует qgis или PyQt.

Проверяет все .py в подпапках components/ разбором AST —
ловит и обычные import, и from-import, и условные импорты.
"""

import ast
import os
import unittest

FORBIDDEN = {"qgis", "PyQt4", "PyQt5", "PyQt6", "PySide2", "PySide6"}

COMPONENTS_DIR = os.path.dirname(os.path.abspath(__file__))


def _component_files():
    for entry in sorted(os.listdir(COMPONENTS_DIR)):
        subdir = os.path.join(COMPONENTS_DIR, entry)
        if not os.path.isdir(subdir) or entry.startswith("."):
            continue
        for fname in sorted(os.listdir(subdir)):
            if fname.endswith(".py"):
                yield os.path.join(subdir, fname)


def _imported_roots(path):
    with open(path, "r", encoding="utf-8") as f:
        tree = ast.parse(f.read(), filename=path)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name.split(".")[0]
        elif isinstance(node, ast.ImportFrom) and node.module:
            yield node.module.split(".")[0]


class NoQgisImportsTest(unittest.TestCase):

    def test_components_exist(self):
        files = list(_component_files())
        self.assertGreaterEqual(
            len(files), 3,
            "ожидались файлы компонентов в components/*/")

    def test_no_forbidden_imports(self):
        violations = []
        for path in _component_files():
            for root in _imported_roots(path):
                if root in FORBIDDEN:
                    rel = os.path.relpath(path, COMPONENTS_DIR)
                    violations.append(f"{rel}: import {root}")
        self.assertEqual(
            violations, [],
            "компоненты не должны импортировать qgis/PyQt:\n"
            + "\n".join(violations))


if __name__ == "__main__":
    unittest.main()
