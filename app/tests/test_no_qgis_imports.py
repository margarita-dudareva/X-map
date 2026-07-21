"""Финальная зачистка Этапа 5: ни один файл app/ (core/mapview/ui/tests/
smoke) не импортирует qgis или PyQt — всё приложение, не только
components/, теперь чистый Python.

Проверка через AST — ловит и обычные import, и from-import, и условные
импорты внутри функций.
"""

import ast
import os
import unittest

FORBIDDEN = {"qgis", "PyQt4", "PyQt5", "PyQt6", "PySide2", "PySide6"}

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKIP_DIRS = {".venv", "__pycache__"}


def _app_files():
    for dirpath, dirnames, filenames in os.walk(APP_DIR):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for fname in sorted(filenames):
            if fname.endswith(".py"):
                yield os.path.join(dirpath, fname)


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

    def test_app_files_exist(self):
        files = list(_app_files())
        self.assertGreaterEqual(
            len(files), 10, "ожидались файлы приложения в app/")

    def test_no_forbidden_imports(self):
        violations = []
        for path in _app_files():
            for root in _imported_roots(path):
                if root in FORBIDDEN:
                    rel = os.path.relpath(path, APP_DIR)
                    violations.append(f"{rel}: import {root}")
        self.assertEqual(
            violations, [],
            "app/ не должен импортировать qgis/PyQt:\n" + "\n".join(violations))


if __name__ == "__main__":
    unittest.main()
