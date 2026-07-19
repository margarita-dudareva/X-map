# floor_linker

Межэтажное связывание лифтов и лестниц (13.3).
Чистый Python 3.12 + numpy + scipy (венгерский алгоритм).
Без qgis/PyQt.

## Использование

```python
from floor_linker import link_floors
result = link_floors(data, tolerance=1.5)
```

```bash
python3.12 floor_linker.py --input floors.json --output links.json [--tolerance 1.5]
```

## Алгоритм

Этажи сортируются по номеру; связываются пары, идущие подряд.
Для каждой пары и каждого типа (elevators, stairs) строится матрица
евклидовых расстояний; допустимы пары ближе tolerance (1.5 м по
умолчанию). Однозначное назначение — `scipy.optimize.linear_sum_assignment`.

В `conflicts` попадают точки, у которых были кандидаты в пределах
tolerance, но пара не сложилась (кандидатов забрали более близкие
соседи) — со списком кандидатов для ручного разбора. Точка без
кандидатов вовсе — не связь и не конфликт (нормальный случай:
лестница не идёт выше этажа).

## Форматы

Вход: `{ "floors": { "1": { "elevators": [{"id","x","y"}], "stairs": [...] }, ... } }`
Выход: `{ "links": [{"from_id","to_id","type"}], "conflicts": [{"floor_from","floor_to","type","id","candidates"}] }`

`type` в выходе — в единственном числе: `elevator` | `stair`.

## Тесты

```bash
python3.12 -m unittest test_floor_linker -v
```
