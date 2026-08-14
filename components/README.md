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

 ## Запуск приложения

Приложение (`app/main.py` → `app/ui/tk_app.py`) — чистый Python 3.12 на
Tkinter, QGIS больше не нужен (раньше требовал Python, встроенный в QGIS —
это осталось только историей в git). Нужен python3.12 с рабочим Tkinter
(на macOS через Homebrew — стандартный `python@3.12` собран **без**
Tkinter, нужен отдельно `python-tk@3.12`) плюс `opencv-python`/`numpy` для
подложки OSM и оверлея-изображений.

```bash
brew install python-tk@3.12   # только macOS + Homebrew python; на
                               # python.org-сборке и Windows Tkinter уже встроен
python3.12 -m venv app/.venv
app/.venv/bin/pip install opencv-python-headless numpy
```

### macOS / Windows

```bash
./run_macos.sh
```
```bat
run_windows.bat
```

Оба скрипта сами находят `app/.venv`, если он создан, иначе берут
`python3.12`/`python` из PATH.

## Окружение компонентов

Компонентам в этой папке отдельно нужны numpy/opencv/scipy — держим их в
своём venv, чтобы не смешивать зависимости с `app/`:

```bash
python3.12 -m venv components/.venv
components/.venv/bin/pip install numpy opencv-python-headless scipy
```

Мост ищет интерпретатор: `$X_MAP_COMPONENTS_PYTHON` →
`components/.venv` → `python3.12` в PATH.

## Импорт плана в приложении

Файл → «Импорт плана (распознавание)...»: изображение плана + JSON
привязки `{"src_points": [[px,py]×3], "dst_points": [[x,y]×3 EPSG:3857]}`
+ номер этажа → объекты появляются на карте через
`ObjectManager.load_features` (`app/ui/tk_object_manager.py`).

## Тесты

```bash
cd components && .venv/bin/python -m unittest discover -p "test_*.py" -v
cd georef_tool && ../.venv/bin/python -m unittest test_georef
cd ../floor_linker && ../.venv/bin/python -m unittest test_floor_linker
```

Тесты `app/` (в `app/tests/`: модель данных, карта, инструменты, UI — весь
переезд с QGIS) частью работают на голом stdlib, частью требуют
tkinter/opencv — там же, где создан `app/.venv`. `-t .` обязателен — иначе
`core`/`mapview`/`ui` не найдутся как пакеты:

```bash
cd app && python3 -m unittest discover -s tests -t . -v         # чистый Python
cd app && .venv/bin/python -m unittest discover -s tests -t . -v  # + tkinter/cv2
```
