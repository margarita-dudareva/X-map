# georef_tool

Привязка плана к карте (13.2): аффинное преобразование
пиксели плана → координаты EPSG:3857 методом наименьших квадратов.
Чистый Python 3.12 + numpy. Без qgis/PyQt.

## API

```python
from georef import fit, transform

matrix = fit(src_points, dst_points)   # >= 3 пар [x, y]; numpy 3x3
coords = transform(points, matrix)     # [[x, y], ...]
```

При числе пар больше трёх невязка минимизируется по МНК.
`ValueError` — меньше 3 пар, разные длины, коллинеарные точки.

## Тесты

```bash
python3.12 -m unittest test_georef -v
```

Покрытие: сдвиг, масштаб, поворот, их комбинация, МНК по зашумлённым
точкам, вырожденные и некорректные входы.
