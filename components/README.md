# components — собственные компоненты вместо встроенных в QGIS

Раздел 13 спецификации. Каждый компонент — самостоятельная программа:
чистый Python 3.12, без импортов qgis/PyQt (проверяется автотестом
`test_no_qgis_imports.py`), обмен с приложением — JSON-файлы через
subprocess (мост: `app/components_bridge.py`).

| Компонент | Задача |
|---|---|
| `cadastre_recognizer/` | 13.1 — распознавание плана (стены, комнаты, лестницы, лифты) |
| `georef_tool/` | 13.2 — аффинная привязка пиксели → EPSG:3857 |
| `floor_linker/` | 13.3 — межэтажное связывание лифтов/лестниц |

## Окружение

Компонентам нужны numpy/opencv/scipy, которых нет в питоне QGIS:

```bash
python3.12 -m venv components/.venv
components/.venv/bin/pip install numpy opencv-python-headless scipy
```

Мост ищет интерпретатор: `$X_MAP_COMPONENTS_PYTHON` →
`components/.venv` → `python3.12` в PATH.

## Импорт плана в приложении

Файл → «Импорт плана (распознавание)...»: изображение плана + JSON
привязки `{"src_points": [[px,py]×3], "dst_points": [[x,y]×3 EPSG:3857]}`
+ номер этажа → объекты появляются на карте через штатный
`load_from_geojson`.

## Тесты

```bash
cd components && .venv/bin/python -m unittest discover -p "test_*.py" -v
cd georef_tool && ../.venv/bin/python -m unittest test_georef
cd ../floor_linker && ../.venv/bin/python -m unittest test_floor_linker
```
