"""Рендер «дна» холста редактора плана: белый фон + картинка плана +
полупрозрачная заливка полигонов — одним изображением под векторными
объектами.

Заливку нельзя нарисовать средствами Tk: у tkinter.Canvas нет прозрачности
полигонов, а stipple на macOS не работает (заливка получается сплошной и
закрывает картинку). Поэтому заливка смешивается с подложкой в numpy/cv2.
Картинка рисуется только видимым куском — размер результата не больше самого
холста при любом зуме.
"""
import tkinter

import cv2
import numpy as np

from mapview.tile_provider import bgr_to_ppm_bytes

DEFAULT_FILL_COLOR = "#185FA5"


def hex_to_bgr(color: str, default: str = DEFAULT_FILL_COLOR):
    """'#RRGGBB' -> (B, G, R). Названия цветов Tk здесь не разбираем —
    при ошибке берётся цвет по умолчанию, чтобы один кривой атрибут не
    ронял отрисовку."""
    for candidate in (color, default):
        if isinstance(candidate, str) and len(candidate) == 7 and candidate[0] == "#":
            try:
                r, g, b = (int(candidate[i:i + 2], 16) for i in (1, 3, 5))
                return (b, g, r)
            except ValueError:
                continue
    return (0, 0, 0)


class PlanBackdrop:
    """bgra=None — картинки нет, но заливка полигонов всё равно рисуется.

    fill_provider() -> [(points_map, color_hex), ...]; fill_opacity 0..1."""

    def __init__(self, canvas, bgra=None, opacity: float = 0.6):
        self.canvas = canvas
        self.bgr = None
        self.width = self.height = 0
        self.opacity = opacity
        self.visible = True
        self.fill_provider = None
        self.fill_opacity = 0.0
        self._photo = None
        self._item = None
        if bgra is not None:
            self.set_image(bgra)

    def set_image(self, bgra):
        self.height, self.width = bgra.shape[:2]
        # Прозрачность исходника «запекаем» на белый: холст редактора белый,
        # а дальше нужна только регулировка общей непрозрачности подложки.
        alpha = bgra[:, :, 3:4].astype(np.float32) / 255.0
        bgr = bgra[:, :, :3].astype(np.float32) * alpha + 255.0 * (1.0 - alpha)
        self.bgr = bgr.astype(np.uint8)

    def set_opacity(self, opacity: float):
        self.opacity = max(0.0, min(1.0, opacity))
        self.canvas.redraw()

    def set_fill_opacity(self, opacity: float):
        self.fill_opacity = max(0.0, min(1.0, opacity))
        self.canvas.redraw()

    def set_visible(self, visible: bool):
        self.visible = visible
        self.canvas.redraw()

    # ─── рендер ──────────────────────────────────────────────────────────

    def redraw(self):
        """Вызывается из MapCanvas.redraw() ПОСЛЕ отрисовки объектов —
        поэтому в конце опускаем картинку на самое дно."""
        self._item = None
        c = self.canvas
        width, height = c.width, c.height
        if width <= 1 or height <= 1:
            return

        fills = []
        if self.fill_provider is not None and self.fill_opacity > 0:
            fills = self.fill_provider()
        show_image = self.bgr is not None and self.visible
        placement = self._image_placement() if show_image else None
        if placement is None and not fills:
            return

        base = np.full((height, width, 3), 255, np.uint8)
        if placement is not None:
            self._paste_image(base, *placement)
        if fills:
            self._blend_fills(base, fills)

        self._photo = tkinter.PhotoImage(data=bgr_to_ppm_bytes(base), format="PPM")
        self._item = c.widget.create_image(0, 0, image=self._photo, anchor="nw")
        c.widget.tag_lower(self._item)

    def _image_placement(self):
        """(ix0, iy0, ix1, iy1, x0, y0, out_w, out_h) — какой кусок картинки
        и в какое место экрана он ложится; None — картинка вне вида."""
        c = self.canvas
        left, top = c.screen_to_map(0, 0)
        right, bottom = c.screen_to_map(c.width, c.height)
        # координаты холста (y вверх) -> пиксели картинки (y вниз)
        ix0, ix1 = max(0, int(np.floor(left))), min(self.width, int(np.ceil(right)))
        iy0, iy1 = max(0, int(np.floor(-top))), min(self.height, int(np.ceil(-bottom)))
        if ix1 <= ix0 or iy1 <= iy0:
            return None
        sx0, sy0 = c.map_to_screen(ix0, -iy0)
        sx1, sy1 = c.map_to_screen(ix1, -iy1)
        x0, y0 = round(sx0), round(sy0)
        out_w, out_h = round(sx1) - x0, round(sy1) - y0
        if out_w < 1 or out_h < 1:
            return None
        return ix0, iy0, ix1, iy1, x0, y0, out_w, out_h

    def _paste_image(self, base, ix0, iy0, ix1, iy1, x0, y0, out_w, out_h):
        crop = self.bgr[iy0:iy1, ix0:ix1]
        interp = cv2.INTER_AREA if out_w < crop.shape[1] else cv2.INTER_LINEAR
        out = cv2.resize(crop, (out_w, out_h), interpolation=interp)
        if self.opacity < 1.0:
            white = np.full_like(out, 255)
            out = cv2.addWeighted(out, self.opacity, white, 1.0 - self.opacity, 0)
        height, width = base.shape[:2]
        # кусок выровнен по границам пикселей плана и может чуть выступать за холст
        dx0, dy0 = max(0, x0), max(0, y0)
        dx1, dy1 = min(width, x0 + out_w), min(height, y0 + out_h)
        if dx1 > dx0 and dy1 > dy0:
            base[dy0:dy1, dx0:dx1] = out[dy0 - y0:dy1 - y0, dx0 - x0:dx1 - x0]

    def _blend_fills(self, base, fills):
        """Все полигоны красятся на копию и смешиваются ОДИН раз — места,
        где полигоны перекрываются, не темнеют по мере наложения."""
        c = self.canvas
        mupp = c.meters_per_pixel
        cx, cy = c.center
        half_w, half_h = c.width / 2, c.height / 2
        overlay = base.copy()
        for points, color in fills:
            if len(points) < 3:
                continue
            arr = np.asarray(points, dtype=np.float64)
            screen = np.empty_like(arr)
            screen[:, 0] = half_w + (arr[:, 0] - cx) / mupp
            screen[:, 1] = half_h - (arr[:, 1] - cy) / mupp
            # int32 у cv2 переполняется на огромных координатах (сильный
            # зум на далёкий полигон) — зажимаем в безопасный диапазон
            screen = np.clip(np.rint(screen), -30000, 30000).astype(np.int32)
            cv2.fillPoly(overlay, [screen], hex_to_bgr(color))
        base[:] = cv2.addWeighted(overlay, self.fill_opacity,
                                  base, 1.0 - self.fill_opacity, 0)
