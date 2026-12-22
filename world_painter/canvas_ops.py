"""Operacje rysunkowe bez antyaliasingu oraz historia Undo/Redo dla płócien NumPy."""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache
from typing import Literal, Optional, Sequence
import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage

BrushShape = Literal["circle", "square"]
RectMode = Literal["replace", "add", "subtract"]

_STRUCT4 = np.array([[0, 1, 0], [1, 1, 1], [0, 1, 0]], dtype=np.int32)


@lru_cache(maxsize=256)
def make_brush_offsets(size: int, shape: BrushShape = "circle") -> tuple[np.ndarray, np.ndarray]:
    """Zwraca przesunięcia (dy, dx) dla pędzla o rozmiarze `size` (>= 1) bez antyaliasingu."""
    s = max(1, int(size))
    if s == 1:
        return np.array([0], dtype=np.int32), np.array([0], dtype=np.int32)

    if shape == "square":
        start = -(s // 2)
        end = start + s
        ys, xs = np.mgrid[start:end, start:end]
        return ys.ravel().astype(np.int32), xs.ravel().astype(np.int32)

    # Kształt kołowy wyśrodkowany na (0, 0) o średnicy `s`
    r = (s - 1) / 2.0
    lim = int(np.ceil(r))
    ys, xs = np.mgrid[-lim : lim + 1, -lim : lim + 1]
    if s % 2 == 0:
        # Dla parzystej średnicy przesuwamy środek o 0.5 px dla symetrii
        dist2 = (xs - 0.5) ** 2 + (ys - 0.5) ** 2
        lim_r = (s / 2.0) ** 2 + 0.01
    else:
        dist2 = xs ** 2 + ys ** 2
        lim_r = (r + 0.25) ** 2
    mask = dist2 <= lim_r
    if not np.any(mask):
        return np.array([0], dtype=np.int32), np.array([0], dtype=np.int32)
    return ys[mask].astype(np.int32), xs[mask].astype(np.int32)


def _apply_points(
    arr: np.ndarray,
    pts_x: np.ndarray,
    pts_y: np.ndarray,
    value: int,
    size: int,
    shape: BrushShape,
    clip_mask: Optional[np.ndarray],
) -> Optional[tuple[int, int, int, int]]:
    h, w = arr.shape
    dy, dx = make_brush_offsets(size, shape)
    all_y = (pts_y[:, None] + dy[None, :]).ravel()
    all_x = (pts_x[:, None] + dx[None, :]).ravel()

    valid = (all_x >= 0) & (all_x < w) & (all_y >= 0) & (all_y < h)
    if not np.any(valid):
        return None
    vx = all_x[valid]
    vy = all_y[valid]

    if clip_mask is not None:
        keep = clip_mask[vy, vx] == 1
        if not np.any(keep):
            return None
        vx = vx[keep]
        vy = vy[keep]

    arr[vy, vx] = np.uint8(value)
    return int(vx.min()), int(vy.min()), int(vx.max()) + 1, int(vy.max()) + 1


def _bresenham_points(x0: int, y0: int, x1: int, y1: int) -> tuple[np.ndarray, np.ndarray]:
    """Zwraca całkowite współrzędne pikseli odcinka algorytmem Bresenhama."""
    dx = abs(x1 - x0)
    dy = abs(y1 - y0)
    sx = 1 if x0 < x1 else -1
    sy = 1 if y0 < y1 else -1
    err = dx - dy

    xs: list[int] = []
    ys: list[int] = []
    cx, cy = x0, y0
    while True:
        xs.append(cx)
        ys.append(cy)
        if cx == x1 and cy == y1:
            break
        e2 = 2 * err
        if e2 > -dy:
            err -= dy
            cx += sx
        if e2 < dx:
            err += dx
            cy += sy
    return np.array(xs, dtype=np.int32), np.array(ys, dtype=np.int32)


def stamp_point(
    arr: np.ndarray,
    x: int,
    y: int,
    value: int,
    size: int = 1,
    shape: BrushShape = "circle",
    clip_mask: Optional[np.ndarray] = None,
) -> Optional[tuple[int, int, int, int]]:
    """Stawia pojedynczy ślad pędzla na tablicy."""
    return _apply_points(
        arr,
        np.array([int(x)], dtype=np.int32),
        np.array([int(y)], dtype=np.int32),
        value,
        size,
        shape,
        clip_mask,
    )


def stamp_line(
    arr: np.ndarray,
    x0: int,
    y0: int,
    x1: int,
    y1: int,
    value: int,
    size: int = 1,
    shape: BrushShape = "circle",
    clip_mask: Optional[np.ndarray] = None,
) -> Optional[tuple[int, int, int, int]]:
    """Rysuje odcinek bez antyaliasingu i zwraca zmieniony prostokąt (x0, y0, x1, y1) lub None."""
    px, py = _bresenham_points(int(x0), int(y0), int(x1), int(y1))
    return _apply_points(arr, px, py, value, size, shape, clip_mask)


def stroke_polyline(
    arr: np.ndarray,
    points: Sequence[tuple[int, int]],
    value: int,
    size: int = 1,
    shape: BrushShape = "circle",
    closed: bool = False,
    clip_mask: Optional[np.ndarray] = None,
) -> Optional[tuple[int, int, int, int]]:
    """Rysuje łamaną (lub zamknięty wielokąt obrysowy) z podanych punktów."""
    if not points:
        return None
    if len(points) == 1:
        return stamp_point(arr, points[0][0], points[0][1], value, size, shape, clip_mask)

    xs_list: list[np.ndarray] = []
    ys_list: list[np.ndarray] = []
    n = len(points)
    count = n if closed else n - 1
    for i in range(count):
        p0 = points[i]
        p1 = points[(i + 1) % n]
        px, py = _bresenham_points(int(p0[0]), int(p0[1]), int(p1[0]), int(p1[1]))
        xs_list.append(px)
        ys_list.append(py)
    all_x = np.concatenate(xs_list)
    all_y = np.concatenate(ys_list)
    return _apply_points(arr, all_x, all_y, value, size, shape, clip_mask)


def fill_rect(
    arr: np.ndarray,
    x0: int,
    y0: int,
    x1: int,
    y1: int,
    value: int,
    mode: RectMode = "add",
    clip_mask: Optional[np.ndarray] = None,
) -> Optional[tuple[int, int, int, int]]:
    """Wypełnia prostokąt (współrzędne końcowe włącznie) z opcjonalnym trybem zastąpienia całości."""
    h, w = arr.shape
    lx0 = max(0, min(int(x0), int(x1)))
    lx1 = min(w - 1, max(int(x0), int(x1)))
    ly0 = max(0, min(int(y0), int(y1)))
    ly1 = min(h - 1, max(int(y0), int(y1)))

    if mode == "replace":
        if clip_mask is None:
            arr[:] = 0
            if lx0 <= lx1 and ly0 <= ly1:
                arr[ly0 : ly1 + 1, lx0 : lx1 + 1] = np.uint8(value)
            return 0, 0, w, h
        else:
            arr[clip_mask == 1] = 0

    if lx0 > lx1 or ly0 > ly1:
        return None

    target_val = np.uint8(0 if mode == "subtract" else value)
    sub = arr[ly0 : ly1 + 1, lx0 : lx1 + 1]
    if clip_mask is not None:
        sub_clip = clip_mask[ly0 : ly1 + 1, lx0 : lx1 + 1] == 1
        if not np.any(sub_clip):
            return None
        sub[sub_clip] = target_val
    else:
        sub[:] = target_val
    return lx0, ly0, lx1 + 1, ly1 + 1


def fill_full_canvas_rect(arr: np.ndarray, value: int = 1) -> tuple[int, int, int, int]:
    """Wypełnia całe płótno pojedynczym prostokątem (pełny obrys mapy)."""
    h, w = arr.shape
    arr[:] = np.uint8(value)
    return 0, 0, w, h


def stroke_rect(
    arr: np.ndarray,
    x0: int,
    y0: int,
    x1: int,
    y1: int,
    value: int,
    size: int = 1,
    shape: BrushShape = "square",
    clip_mask: Optional[np.ndarray] = None,
) -> Optional[tuple[int, int, int, int]]:
    """Rysuje prostokątną krawędź z użyciem zadanego pędzla."""
    lx0, lx1 = min(int(x0), int(x1)), max(int(x0), int(x1))
    ly0, ly1 = min(int(y0), int(y1)), max(int(y0), int(y1))
    pts = [(lx0, ly0), (lx1, ly0), (lx1, ly1), (lx0, ly1)]
    return stroke_polyline(arr, pts, value, size=size, shape=shape, closed=True, clip_mask=clip_mask)


def fill_polygon(
    arr: np.ndarray,
    points: Sequence[tuple[int, int]],
    value: int,
    clip_mask: Optional[np.ndarray] = None,
) -> Optional[tuple[int, int, int, int]]:
    """Wypełnia wielokąt binarnie (bez antyaliasingu) przy użyciu PIL ImageDraw."""
    if len(points) < 3:
        return stroke_polyline(arr, points, value, size=1, closed=False, clip_mask=clip_mask)

    h, w = arr.shape
    xs = [int(p[0]) for p in points]
    ys = [int(p[1]) for p in points]
    bx0 = max(0, min(xs))
    by0 = max(0, min(ys))
    bx1 = min(w - 1, max(xs))
    by1 = min(h - 1, max(ys))
    if bx0 > bx1 or by0 > by1:
        return None

    bw = bx1 - bx0 + 1
    bh = by1 - by0 + 1
    mask_img = Image.new("L", (bw, bh), 0)
    draw = ImageDraw.Draw(mask_img)
    local_pts = [(int(p[0]) - bx0, int(p[1]) - by0) for p in points]
    draw.polygon(local_pts, fill=1, outline=1)
    poly_mask = np.asarray(mask_img, dtype=bool)

    if clip_mask is not None:
        poly_mask &= clip_mask[by0 : by1 + 1, bx0 : bx1 + 1] == 1
    if not np.any(poly_mask):
        return None
    arr[by0 : by1 + 1, bx0 : bx1 + 1][poly_mask] = np.uint8(value)
    return bx0, by0, bx1 + 1, by1 + 1


def flood_fill(
    arr: np.ndarray,
    x: int,
    y: int,
    new_value: int,
    clip_mask: Optional[np.ndarray] = None,
) -> Optional[tuple[int, int, int, int]]:
    """Szybkie 4-spójne wypełnienie kubełkiem z poszanowaniem maski przycinania."""
    h, w = arr.shape
    ix, iy = int(x), int(y)
    if not (0 <= ix < w and 0 <= iy < h):
        return None
    if clip_mask is not None and clip_mask[iy, ix] != 1:
        return None

    target_val = int(arr[iy, ix])
    if target_val == int(new_value):
        return None

    region_mask = arr == target_val
    if clip_mask is not None:
        region_mask &= clip_mask == 1

    labeled, _ = ndimage.label(region_mask, structure=_STRUCT4)
    lbl = int(labeled[iy, ix])
    if lbl == 0:
        return None

    hit = labeled == lbl
    ys, xs = np.nonzero(hit)
    x0, x1 = int(xs.min()), int(xs.max()) + 1
    y0, y1 = int(ys.min()), int(ys.max()) + 1
    arr[hit] = np.uint8(new_value)
    return x0, y0, x1, y1


def auto_fill_enclosed_outline_if_needed(stage1_canvas: np.ndarray) -> bool:
    """
    Jeśli użytkownik w Etapie 1 narysował wyłącznie zamknięty kontur (`2`) bez wypełnienia
    wnętrza (`1`), automatycznie wypełnia wnętrze niedotykające krawędzi płótna wartością `1`
    i wchłania granicę konturu do aktywnego obszaru.
    """
    if np.any(stage1_canvas == 1):
        return False
    if not np.any(stage1_canvas == 2):
        return False

    h, w = stage1_canvas.shape
    empty = stage1_canvas == 0
    labeled, num = ndimage.label(empty, structure=_STRUCT4)
    if num == 0:
        # Całe płótno było linią konturu
        stage1_canvas[stage1_canvas == 2] = 1
        return True

    border_labels = set()
    border_labels.update(np.unique(labeled[0, :]).tolist())
    border_labels.update(np.unique(labeled[h - 1, :]).tolist())
    border_labels.update(np.unique(labeled[:, 0]).tolist())
    border_labels.update(np.unique(labeled[:, w - 1]).tolist())
    border_labels.discard(0)

    all_labels = set(range(1, num + 1))
    enclosed = all_labels - border_labels
    if not enclosed:
        return False

    inside_mask = np.isin(labeled, list(enclosed))
    stage1_canvas[inside_mask] = 1
    stage1_canvas[stage1_canvas == 2] = 1
    return True


@dataclass
class HistoryEntry:
    """Pojedyncza operacja na warstwie rastrowej (przechowuje wyłącznie zmieniony wycinek)."""

    layer: Literal["stage1", "borders"]
    x0: int
    y0: int
    before: np.ndarray
    after: np.ndarray


class CanvasHistory:
    """Lekka historia Undo/Redo dla operacji rastrowych."""

    def __init__(self, max_steps: int = 50) -> None:
        self.max_steps = max(1, int(max_steps))
        self._undo: list[HistoryEntry] = []
        self._redo: list[HistoryEntry] = []

    def clear(self) -> None:
        self._undo.clear()
        self._redo.clear()

    @property
    def can_undo(self) -> bool:
        return len(self._undo) > 0

    @property
    def can_redo(self) -> bool:
        return len(self._redo) > 0

    def push_diff(
        self,
        layer: Literal["stage1", "borders"],
        before_full: np.ndarray,
        after_full: np.ndarray,
        bbox: Optional[tuple[int, int, int, int]] = None,
    ) -> bool:
        """Rejestruje różnicę między stanem przed i po operacji. Zwraca True jeśli zaszła zmiana."""
        if bbox is not None:
            x0, y0, x1, y1 = bbox
            b_crop = before_full[y0:y1, x0:x1]
            a_crop = after_full[y0:y1, x0:x1]
            diff = b_crop != a_crop
            if not np.any(diff):
                return False
            ys, xs = np.nonzero(diff)
            rx0 = x0 + int(xs.min())
            rx1 = x0 + int(xs.max()) + 1
            ry0 = y0 + int(ys.min())
            ry1 = y0 + int(ys.max()) + 1
        else:
            diff = before_full != after_full
            if not np.any(diff):
                return False
            ys, xs = np.nonzero(diff)
            rx0, rx1 = int(xs.min()), int(xs.max()) + 1
            ry0, ry1 = int(ys.min()), int(ys.max()) + 1

        entry = HistoryEntry(
            layer=layer,
            x0=rx0,
            y0=ry0,
            before=before_full[ry0:ry1, rx0:rx1].copy(),
            after=after_full[ry0:ry1, rx0:rx1].copy(),
        )
        self._undo.append(entry)
        if len(self._undo) > self.max_steps:
            self._undo.pop(0)
        self._redo.clear()
        return True

    def push_crop_diff(
        self,
        layer: Literal["stage1", "borders"],
        x0: int,
        y0: int,
        before_crop: np.ndarray,
        after_crop: np.ndarray,
    ) -> bool:
        """Rejestruje różnicę bezpośrednio z małych wycinków (bez kopiowania całego płótna)."""
        diff = before_crop != after_crop
        if not np.any(diff):
            return False
        ys, xs = np.nonzero(diff)
        lx0, lx1 = int(xs.min()), int(xs.max()) + 1
        ly0, ly1 = int(ys.min()), int(ys.max()) + 1
        entry = HistoryEntry(
            layer=layer,
            x0=int(x0) + lx0,
            y0=int(y0) + ly0,
            before=before_crop[ly0:ly1, lx0:lx1].copy(),
            after=after_crop[ly0:ly1, lx0:lx1].copy(),
        )
        self._undo.append(entry)
        if len(self._undo) > self.max_steps:
            self._undo.pop(0)
        self._redo.clear()
        return True

    def undo(self, stage1_canvas: np.ndarray, border_mask: np.ndarray) -> Optional[Literal["stage1", "borders"]]:
        if not self._undo:
            return None
        entry = self._undo.pop()
        arr = stage1_canvas if entry.layer == "stage1" else border_mask
        h, w = entry.before.shape
        arr[entry.y0 : entry.y0 + h, entry.x0 : entry.x0 + w] = entry.before
        self._redo.append(entry)
        return entry.layer

    def redo(self, stage1_canvas: np.ndarray, border_mask: np.ndarray) -> Optional[Literal["stage1", "borders"]]:
        if not self._redo:
            return None
        entry = self._redo.pop()
        arr = stage1_canvas if entry.layer == "stage1" else border_mask
        h, w = entry.after.shape
        arr[entry.y0 : entry.y0 + h, entry.x0 : entry.x0 + w] = entry.after
        self._undo.append(entry)
        return entry.layer
