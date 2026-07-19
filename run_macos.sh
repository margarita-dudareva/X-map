#!/bin/bash
# Запуск приложения на macOS через Python, встроенный в QGIS.
# Системный python3 не подойдёт — модуль qgis есть только в сборке QGIS.
# Поддерживает обе раскладки бандла: QGIS 3.x и QGIS 4.x (vcpkg).
set -e

QGIS_APP=$(ls -d /Applications/QGIS*.app 2>/dev/null | sort | head -1)
if [ -z "$QGIS_APP" ]; then
    echo "QGIS не найден в /Applications. Установите: brew install --cask qgis"
    exit 1
fi

if [ -x "$QGIS_APP/Contents/MacOS/bin/python3" ]; then
    # Раскладка QGIS 3.x
    PY="$QGIS_APP/Contents/MacOS/bin/python3"
    export PYTHONPATH="$QGIS_APP/Contents/Resources/python:$QGIS_APP/Contents/Resources/python/plugins:$PYTHONPATH"
else
    # Раскладка QGIS 4.x: python3.12 в MacOS, stdlib в Resources/python3.12
    PY=$(ls "$QGIS_APP/Contents/MacOS"/python3* 2>/dev/null | head -1)
    if [ -z "$PY" ]; then
        echo "Не найден встроенный Python в $QGIS_APP"
        exit 1
    fi
    STDLIB=$(ls -d "$QGIS_APP/Contents/Resources"/python3* 2>/dev/null | head -1)
    export PYTHONPATH="$STDLIB:$STDLIB/lib-dynload:$STDLIB/site-packages:$PYTHONPATH"
fi

exec "$PY" "$(cd "$(dirname "$0")" && pwd)/app/main.py" "$@"
