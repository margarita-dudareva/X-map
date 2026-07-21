#!/bin/bash
# Запуск приложения на macOS — чистый Python (Tkinter), QGIS не нужен.
# Использует app/.venv, если он создан (нужны tkinter + opencv-python + numpy —
# см. components/README.md, раздел "Запуск приложения"), иначе — python3.12
# из PATH (у него тоже должен быть рабочий tkinter, см. README).
set -e

DIR="$(cd "$(dirname "$0")" && pwd)"

if [ -x "$DIR/app/.venv/bin/python" ]; then
    PY="$DIR/app/.venv/bin/python"
else
    PY="python3.12"
fi

exec "$PY" "$DIR/app/main.py" "$@"
