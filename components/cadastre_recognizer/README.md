# cadastre_recognizer

Распознавание поэтажного плана из растрового изображения (13.1).
Чистый Python 3.12, зависимости: numpy, opencv-python (разрешительные
лицензии). Без импортов qgis/PyQt.

## Использование

```bash
python3.12 recognize.py --input plan.png --output result.json [--min-wall-px 4] [--save-aligned aligned.png]
```

## Конвейер

deskew → denoise (median) → adaptive threshold → морфологическое
открытие (толстые штрихи = стены) → findContours + Douglas-Peucker →
полилинии стен; закрытие проёмов → connected components → полигоны
комнат; HoughLinesP + кластеризация параллельных равноотстоящих
отрезков → лестницы; проверка «прямоугольник с двумя нарисованными
диагоналями» → лифты.

## Формат результата

```json
{
  "walls":     [[[x, y], ...], ...],
  "rooms":     [[[x, y], ...], ...],
  "stairs":    [[x, y], ...],
  "elevators": [[x, y], ...]
}
```

Координаты — в пикселях выровненного (deskew) изображения. Само выровненное
изображение (серое, тот же размер) пишется в `--save-aligned` — его нужно
использовать как подложку, иначе при наклонном скане объекты не совпадут с планом.
Ошибки пишутся в stderr, код возврата ненулевой
(1 — ошибка обработки/IO, 2 — неверные аргументы).

## Установка зависимостей

```bash
python3.12 -m venv .venv && .venv/bin/pip install numpy opencv-python-headless
```
