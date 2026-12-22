"""Interaktywne płótno mapy zoptymalizowane pod duże rozdzielczości (4000×4000+)."""

from __future__ import annotations

import math
from typing import Any, Literal, Optional
import numpy as np
from PySide6.QtCore import QPointF, QRectF, QTimer, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QFont,
    QImage,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPen,
    QPolygonF,
    QWheelEvent,
)
from PySide6.QtWidgets import QWidget
from scipy import ndimage

from ..canvas_ops import (
    BrushShape,
    CanvasHistory,
    RectMode,
    fill_polygon,
    fill_rect,
    flood_fill,
    stamp_line,
    stamp_point,
    stroke_polyline,
    stroke_rect,
)
from ..models import BorderEdge, WorldMapProject
from .theme import make_province_id_lut, value_to_rgb

StageId = Literal[1, 2, 3, 4]
_TILE_SIZE = 256
_VOID_BASE = np.array([216, 221, 228], dtype=np.uint8)
_VOID_STRIPE = np.array([200, 207, 216], dtype=np.uint8)
_PAN_KEYS = {
    Qt.Key.Key_W,
    Qt.Key.Key_A,
    Qt.Key.Key_S,
    Qt.Key.Key_D,
    Qt.Key.Key_Up,
    Qt.Key.Key_Down,
    Qt.Key.Key_Left,
    Qt.Key.Key_Right,
}
_PAN_STEP_TAP = 36.0
_PAN_STEP_HOLD = 14.0


class MapCanvas(QWidget):
    """Widżet płótna z dirty-rect renderingiem, piramidą podglądu i leniwym Undo kafelkowym."""

    drawingCommitted = Signal()
    cursorMoved = Signal(int, int, str)  # x, y, kontekst (np. ID prowincji lub granicy)
    zoomChanged = Signal(float)          # aktualny współczynnik powiększenia
    provinceSelectionChanged = Signal(list)  # lista posortowanych int ID
    edgeSelectionChanged = Signal(list)      # lista posortowanych str ID
    paintItemRequested = Signal(object)      # int (prowincja) lub str (granica)

    def __init__(self, project: WorldMapProject, history: CanvasHistory, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        self.project = project
        self.history = history
        self.stage: StageId = 1

        # Widok i nawigacja
        self.zoom: float = 1.0
        self.pan_x: float = 24.0
        self.pan_y: float = 24.0
        self._panning: bool = False
        self._space_held: bool = False
        self._last_screen_pos = QPointF()
        self._pressed_pan_keys: set[int] = set()
        self._pan_shift_held: bool = False
        self._pan_timer = QTimer(self)
        self._pan_timer.setInterval(16)
        self._pan_timer.timeout.connect(self._on_pan_timer_tick)

        # Podkład PNG i nakładki wizualne
        self.show_background: bool = True
        self.white_opacity: float = 1.0
        self.leak_preview_enabled: bool = False
        self.show_graph_overlay: bool = False
        self.show_labels: bool = True
        self.province_color_attr: Optional[str] = None
        self.edge_color_attr: Optional[str] = None

        # Narzędzia Etapu 1
        self.stage1_tool: str = "rect"  # rect | outline_pen | bucket | brush | polygon | eraser
        self.stage1_rect_mode: RectMode = "replace"
        self.brush_size: int = 8
        self.brush_shape: BrushShape = "circle"

        # Narzędzia Etapu 2 (tylko dwa kolory: 0=czarny granica, 1=biały teren)
        self.stage2_tool: str = "brush"  # brush | line | polyline | rect | bucket
        self.stage2_color: int = 0       # 0=czarny, 1=biały

        # Tryb Etapów 3 i 4
        self.graph_cursor_mode: Literal["select", "paint"] = "select"
        self.selected_provinces: set[int] = set()
        self.selected_edges: set[str] = set()
        self.hovered_province: Optional[int] = None
        self.hovered_edge: Optional[str] = None

        # Stan bieżącej operacji myszą (leniwy Undo kafelkowy 256×256)
        self._active_stroke: bool = False
        self._stroke_layer: Optional[Literal["stage1", "borders"]] = None
        self._stroke_saved_tiles: dict[tuple[int, int], np.ndarray] = {}
        self._stroke_value: int = 0
        self._stroke_last_pt: Optional[tuple[int, int]] = None
        self._stroke_bbox: Optional[tuple[int, int, int, int]] = None

        self._drag_start_pt: Optional[tuple[int, int]] = None
        self._drag_curr_pt: Optional[tuple[int, int]] = None
        self._poly_points: list[tuple[int, int]] = []

        self._box_select_active: bool = False
        self._box_select_start = QPointF()
        self._box_select_curr = QPointF()
        self._painted_in_drag: set[Any] = set()

        # Bufor QImage i opcjonalna piramida niskiej rozdzielczości dla dużych map (> 1400 px)
        self._display_buf: Optional[np.ndarray] = None
        self._display_qimage: Optional[QImage] = None
        self._lowres_stride: int = 1
        self._lowres_buf: Optional[np.ndarray] = None
        self._lowres_qimage: Optional[QImage] = None

        # Cache dla podglądu szczelności, kolorowania prowincji i wyszukiwania granic
        self._leak_labels: Optional[np.ndarray] = None
        self._leak_lut: Optional[np.ndarray] = None
        self._prov_lut_cache: Optional[np.ndarray] = None
        self._prov_num_range: tuple[float, float] = (0.0, 1.0)
        self._unassigned_prov_ids: set[int] = set()
        self._unassigned_lut: Optional[np.ndarray] = None
        self._edge_bboxes: dict[str, tuple[float, float, float, float]] = {}

        self.rebuild_display_image()

    def set_project(self, project: WorldMapProject) -> None:
        self.project = project
        self.selected_provinces.clear()
        self.selected_edges.clear()
        self.hovered_province = None
        self.hovered_edge = None
        self._poly_points.clear()
        self._drag_start_pt = None
        self._drag_curr_pt = None
        self._stroke_saved_tiles.clear()
        self._leak_labels = None
        self._leak_lut = None
        self._prov_lut_cache = None
        self.rebuild_edge_bboxes()
        self.rebuild_display_image()
        self.fit_to_view()

    def set_stage(self, stage: StageId) -> None:
        self.stage = stage
        self._poly_points.clear()
        self._drag_start_pt = None
        self._drag_curr_pt = None
        self._active_stroke = False
        self._stroke_saved_tiles.clear()
        self._box_select_active = False
        if stage == 4:
            self.rebuild_edge_bboxes()
        self.rebuild_display_image()
        self.update()

    def rebuild_edge_bboxes(self) -> None:
        """Cache'uje prostokąty otaczające krawędzi do szybkiego trafiania kursorem i viewport cullingu."""
        bboxes: dict[str, tuple[float, float, float, float]] = {}
        for eid, edge in self.project.edges.items():
            mx, my = edge.midpoint
            min_x, max_x = mx, mx
            min_y, max_y = my, my
            for poly in edge.border_polylines:
                for x, y in poly:
                    if x < min_x:
                        min_x = x
                    elif x > max_x:
                        max_x = x
                    if y < min_y:
                        min_y = y
                    elif y > max_y:
                        max_y = y
            bboxes[eid] = (min_x, min_y, max_x, max_y)
        self._edge_bboxes = bboxes

    def fit_to_view(self) -> None:
        if self.project.width <= 0 or self.project.height <= 0:
            return
        vw = max(100, self.width() - 32)
        vh = max(100, self.height() - 32)
        zx = vw / self.project.width
        zy = vh / self.project.height
        self.zoom = max(0.05, min(8.0, min(zx, zy)))
        self.pan_x = (self.width() - self.project.width * self.zoom) * 0.5
        self.pan_y = (self.height() - self.project.height * self.zoom) * 0.5
        self.zoomChanged.emit(self.zoom)
        self.update()

    def _ensure_display_buffers(self) -> None:
        h, w = self.project.height, self.project.width
        if self._display_buf is None or self._display_buf.shape != (h, w, 4):
            self._display_buf = np.zeros((h, w, 4), dtype=np.uint8)
            self._display_buf[:, :, 3] = 255
            self._display_qimage = QImage(
                self._display_buf.data,
                w,
                h,
                w * 4,
                QImage.Format.Format_RGBA8888,
            )

        max_dim = max(h, w)
        if max_dim > 1400:
            stride = max(2, max_dim // 1000)
            lw = (w + stride - 1) // stride
            lh = (h + stride - 1) // stride
            if (
                self._lowres_buf is None
                or self._lowres_stride != stride
                or self._lowres_buf.shape != (lh, lw, 4)
            ):
                self._lowres_stride = stride
                self._lowres_buf = np.zeros((lh, lw, 4), dtype=np.uint8)
                self._lowres_buf[:, :, 3] = 255
                self._lowres_qimage = QImage(
                    self._lowres_buf.data,
                    lw,
                    lh,
                    lw * 4,
                    QImage.Format.Format_RGBA8888,
                )
        else:
            self._lowres_stride = 1
            self._lowres_buf = None
            self._lowres_qimage = None

    def _screen_to_map_float(self, pos: QPointF) -> tuple[float, float]:
        mx = (pos.x() - self.pan_x) / self.zoom
        my = (pos.y() - self.pan_y) / self.zoom
        return mx, my

    def _screen_to_map_int(self, pos: QPointF, clamp: bool = True) -> tuple[int, int]:
        mx, my = self._screen_to_map_float(pos)
        ix = int(math.floor(mx))
        iy = int(math.floor(my))
        if clamp:
            ix = max(0, min(self.project.width - 1, ix))
            iy = max(0, min(self.project.height - 1, iy))
        return ix, iy

    def _map_to_screen(self, mx: float, my: float) -> QPointF:
        return QPointF(self.pan_x + mx * self.zoom, self.pan_y + my * self.zoom)

    def _compute_province_color_lut(self) -> tuple[np.ndarray, tuple[int, int, int]]:
        """Zwraca tablicę LUT (max_id+1, 3) dla prowincji oraz kolor braku atrybutu."""
        max_id = max(self.project.provinces.keys()) if self.project.provinces else 0
        if self.project.label_map is not None:
            max_id = max(max_id, int(self.project.label_map.max()))
        unassigned_rgb = (216, 221, 228)

        if not self.province_color_attr:
            self._prov_num_range = (0.0, 1.0)
            self._unassigned_prov_ids = set()
            self._unassigned_lut = None
            lut = make_province_id_lut(max_id)
            self._prov_lut_cache = lut
            return lut, unassigned_rgb

        defn = self.project.get_attribute_def("province", self.province_color_attr)
        if defn is None:
            self._prov_num_range = (0.0, 1.0)
            self._unassigned_prov_ids = set()
            self._unassigned_lut = None
            lut = make_province_id_lut(max_id)
            self._prov_lut_cache = lut
            return lut, unassigned_rgb

        num_min, num_max = 0.0, 1.0
        if defn.kind == "number":
            vals = []
            for p in self.project.provinces.values():
                if defn.key in p.attributes:
                    try:
                        vals.append(float(p.attributes[defn.key]))
                    except (TypeError, ValueError):
                        pass
            if vals:
                num_min, num_max = min(vals), max(vals)
        self._prov_num_range = (num_min, num_max)

        lut = np.zeros((max(1, max_id) + 1, 3), dtype=np.uint8)
        unassigned_lut = np.zeros(max(1, max_id) + 1, dtype=bool)
        unassigned_ids: set[int] = set()
        for pid, prov in self.project.provinces.items():
            if defn.key in prov.attributes:
                lut[pid] = value_to_rgb(defn, prov.attributes[defn.key], num_min, num_max)
            else:
                lut[pid] = unassigned_rgb
                unassigned_lut[pid] = True
                unassigned_ids.add(pid)
        self._unassigned_prov_ids = unassigned_ids
        self._unassigned_lut = unassigned_lut if unassigned_ids else None
        self._prov_lut_cache = lut
        return lut, unassigned_rgb

    def _blend_u16(self, bg_rgb: np.ndarray, fg_rgb: np.ndarray | int, alpha: float) -> np.ndarray:
        a = int(round(max(0.0, min(1.0, alpha)) * 256))
        inv_a = 256 - a
        return ((bg_rgb.astype(np.uint16) * inv_a + np.asarray(fg_rgb, dtype=np.uint16) * a) >> 8).astype(np.uint8)

    def _update_lowres_region(self, x0: int, y0: int, x1: int, y1: int) -> None:
        if self._lowres_buf is None or self._display_buf is None or self._lowres_stride <= 1:
            return
        s = self._lowres_stride
        h, w = self.project.height, self.project.width
        lh, lw = self._lowres_buf.shape[0], self._lowres_buf.shape[1]

        lx0 = max(0, x0 // s)
        ly0 = max(0, y0 // s)
        lx1 = min(lw, (x1 + s - 1) // s)
        ly1 = min(lh, (y1 + s - 1) // s)
        if lx0 >= lx1 or ly0 >= ly1:
            return

        use_min = self.stage in (1, 2)
        if not use_min:
            # Szybkie próbkowanie dla kolorowych widoków Etapu 3 i 4
            src = self._display_buf[ly0 * s : ly1 * s : s, lx0 * s : lx1 * s : s]
            sh, sw = src.shape[0], src.shape[1]
            self._lowres_buf[ly0 : ly0 + sh, lx0 : lx0 + sw] = src
            return

        # Dla Etapu 1 i 2 stosujemy block-min, aby 1-pikselowe czarne granice nie znikały przy oddaleniu
        full_bh = (ly1 - ly0) * s
        full_bw = (lx1 - lx0) * s
        sy0, sx0 = ly0 * s, lx0 * s
        sy1, sx1 = min(h, sy0 + full_bh), min(w, sx0 + full_bw)
        src_slice = self._display_buf[sy0:sy1, sx0:sx1]

        if src_slice.shape[0] == full_bh and src_slice.shape[1] == full_bw:
            reshaped = src_slice.reshape(ly1 - ly0, s, lx1 - lx0, s, 4)
            self._lowres_buf[ly0:ly1, lx0:lx1] = reshaped.min(axis=(1, 3))
            self._lowres_buf[ly0:ly1, lx0:lx1, 3] = 255
        else:
            # Wypełnij część pełnych bloków i brzegowy pasek
            pad_h = full_bh - src_slice.shape[0]
            pad_w = full_bw - src_slice.shape[1]
            padded = np.pad(
                src_slice,
                ((0, pad_h), (0, pad_w), (0, 0)),
                mode="constant",
                constant_values=255,
            )
            reshaped = padded.reshape(ly1 - ly0, s, lx1 - lx0, s, 4)
            self._lowres_buf[ly0:ly1, lx0:lx1] = reshaped.min(axis=(1, 3))
            self._lowres_buf[ly0:ly1, lx0:lx1, 3] = 255

    def _compose_region(
        self,
        x0: int,
        y0: int,
        x1: int,
        y1: int,
        use_leak_cache: bool = True,
    ) -> None:
        h, w = self.project.height, self.project.width
        rx0 = max(0, int(x0))
        ry0 = max(0, int(y0))
        rx1 = min(w, int(x1))
        ry1 = min(h, int(y1))
        if rx0 >= rx1 or ry0 >= ry1:
            return

        self._ensure_display_buffers()
        assert self._display_buf is not None
        out = self._display_buf[ry0:ry1, rx0:rx1]
        out[:, :, 3] = 255

        has_bg = self.show_background and self.project.background_rgba is not None
        bg_rgb = self.project.background_rgba[ry0:ry1, rx0:rx1, :3] if has_bg else None

        # Lokalny wzór kreskowania pustki (bez globalnej tablicy 16 MB!)
        ys = np.arange(ry0, ry1, dtype=np.int32)[:, None]
        xs = np.arange(rx0, rx1, dtype=np.int32)[None, :]
        hatch = ((xs + ys) % 10) < 2

        if self.stage == 1:
            s1 = self.project.stage1_canvas[ry0:ry1, rx0:rx1]
            outside = s1 == 0
            inside = s1 == 1
            contour_line = s1 == 2

            if has_bg and bg_rgb is not None:
                dimmed = ((bg_rgb.astype(np.uint16) * 140 + 255 * 116) >> 8).astype(np.uint8)
                out[:, :, :3] = dimmed
                out[outside & hatch, :3] = (
                    out[outside & hatch, :3].astype(np.int16) - 18
                ).clip(0, 255).astype(np.uint8)
                if np.any(inside):
                    out[inside, :3] = self._blend_u16(bg_rgb[inside], 255, self.white_opacity)
            else:
                out[outside, :3] = _VOID_BASE
                out[outside & hatch, :3] = _VOID_STRIPE
                out[inside, :3] = 255

            out[contour_line, :3] = 0

        elif self.stage == 2:
            s1 = self.project.stage1_canvas[ry0:ry1, rx0:rx1]
            bm = self.project.border_mask[ry0:ry1, rx0:rx1]
            outside = s1 != 1
            white = (~outside) & (bm == 1)
            black = (~outside) & (bm == 0)

            out[outside, :3] = _VOID_BASE
            out[outside & hatch, :3] = _VOID_STRIPE

            if (
                use_leak_cache
                and self.leak_preview_enabled
                and self._leak_labels is not None
                and self._leak_lut is not None
            ):
                lbl_sub = self._leak_labels[ry0:ry1, rx0:rx1]
                area_rgb = self._leak_lut[lbl_sub]
                if has_bg and bg_rgb is not None:
                    alpha = max(0.35, float(self.white_opacity))
                    if np.any(white):
                        out[white, :3] = self._blend_u16(bg_rgb[white], area_rgb[white], alpha)
                else:
                    out[white, :3] = area_rgb[white]
            else:
                if has_bg and bg_rgb is not None:
                    if np.any(white):
                        out[white, :3] = self._blend_u16(bg_rgb[white], 255, self.white_opacity)
                else:
                    out[white, :3] = 255

            out[black, :3] = 0

        elif self.stage in (3, 4):
            s1 = self.project.stage1_canvas[ry0:ry1, rx0:rx1]
            outside = s1 != 1
            out[outside, :3] = _VOID_BASE
            out[outside & hatch, :3] = _VOID_STRIPE

            lmap = self.project.label_map
            if lmap is not None and lmap.shape == (h, w) and self.project.provinces:
                lut = self._prov_lut_cache
                if lut is None:
                    lut, _ = self._compute_province_color_lut()
                lsub = lmap[ry0:ry1, rx0:rx1]
                prov_mask = lsub > 0
                if np.any(prov_mask):
                    colors = lut[lsub[prov_mask]]
                    if self.stage == 4:
                        # Stonowane jasne wypełnienie prowincji w Etapie 4, by wyróżnić krawędzie
                        colors = ((colors.astype(np.uint16) * 165 + 245 * 91) >> 8).astype(np.uint8)
                    if has_bg and bg_rgb is not None:
                        alpha = max(0.45, float(self.white_opacity))
                        out[prov_mask, :3] = self._blend_u16(bg_rgb[prov_mask], colors, alpha)
                    else:
                        out[prov_mask, :3] = colors
                    if (
                        self.stage == 3
                        and self.province_color_attr
                        and self._unassigned_lut is not None
                        and self._unassigned_lut.shape[0] > int(lsub.max())
                    ):
                        un_mask = self._unassigned_lut[lsub]
                        if np.any(un_mask):
                            out[un_mask & hatch, :3] = _VOID_STRIPE
                black = (~outside) & (~prov_mask)
                out[black, :3] = 16
            else:
                bm = self.project.border_mask[ry0:ry1, rx0:rx1]
                white = (~outside) & (bm == 1)
                out[white, :3] = 240
                out[(~outside) & (~white), :3] = 0

        self._update_lowres_region(rx0, ry0, rx1, ry1)

    def update_display_region(self, x0: int, y0: int, x1: int, y1: int) -> None:
        """Odświeża wyłącznie zmieniony wycinek płótna (szybkie rysowanie na 4000×4000)."""
        self._compose_region(x0, y0, x1, y1, use_leak_cache=not self._active_stroke)
        self.update()

    def update_province_display(self, pid: int) -> None:
        """Aktualizuje kolor wyłącznie jednej prowincji w buforze ekranowym."""
        if self.stage not in (3, 4):
            self.rebuild_display_image()
            return
        prov = self.project.provinces.get(pid)
        if prov is None or self._prov_lut_cache is None or self._display_buf is None:
            self.rebuild_display_image()
            return

        if self.province_color_attr:
            defn = self.project.get_attribute_def("province", self.province_color_attr)
            if defn is None:
                self.rebuild_display_image()
                return
            if defn.kind == "number":
                # Zmiana wartości liczbowej może przesunąć min/max skali gradientu
                old_range = self._prov_num_range
                self._compute_province_color_lut()
                if self._prov_num_range != old_range:
                    self._compose_region(0, 0, self.project.width, self.project.height)
                    self.update()
                    return
            else:
                if defn.key in prov.attributes:
                    rgb = value_to_rgb(defn, prov.attributes[defn.key])
                    self._unassigned_prov_ids.discard(pid)
                    if self._unassigned_lut is not None and pid < len(self._unassigned_lut):
                        self._unassigned_lut[pid] = False
                else:
                    rgb = (216, 221, 228)
                    self._unassigned_prov_ids.add(pid)
                    if self._unassigned_lut is None and self._prov_lut_cache is not None:
                        self._unassigned_lut = np.zeros(len(self._prov_lut_cache), dtype=bool)
                    if self._unassigned_lut is not None and pid < len(self._unassigned_lut):
                        self._unassigned_lut[pid] = True
                if pid < len(self._prov_lut_cache):
                    self._prov_lut_cache[pid] = rgb

        bx0, by0, bx1, by1 = prov.bbox
        self._compose_region(bx0, by0, bx1 + 1, by1 + 1)
        self.update()

    def rebuild_display_image(self) -> None:
        """Przebudowuje cały bufor obrazu RGBA oraz piramidę podglądu."""
        self._ensure_display_buffers()

        if self.stage == 2 and self.leak_preview_enabled:
            white = (self.project.stage1_canvas == 1) & (self.project.border_mask == 1)
            if np.any(white):
                struct4 = np.array([[0, 1, 0], [1, 1, 1], [0, 1, 0]], dtype=np.int32)
                lbl, num = ndimage.label(white, structure=struct4)
                self._leak_labels = lbl
                self._leak_lut = make_province_id_lut(max(1, num))
            else:
                self._leak_labels = None
                self._leak_lut = None
        else:
            self._leak_labels = None
            self._leak_lut = None

        if self.stage in (3, 4) and self.project.provinces:
            self._compute_province_color_lut()
            if self.stage == 4 and len(self._edge_bboxes) != len(self.project.edges):
                self.rebuild_edge_bboxes()

        self._compose_region(0, 0, self.project.width, self.project.height, use_leak_cache=True)
        self.update()

    def _merge_bbox(
        self,
        a: Optional[tuple[int, int, int, int]],
        b: Optional[tuple[int, int, int, int]],
    ) -> Optional[tuple[int, int, int, int]]:
        if a is None:
            return b
        if b is None:
            return a
        return (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))

    def _backup_tiles_for_rect(self, arr: np.ndarray, x0: int, y0: int, x1: int, y1: int) -> None:
        h, w = arr.shape
        pad = max(2, int(self.brush_size) + 2)
        lx0 = max(0, min(x0, x1) - pad)
        ly0 = max(0, min(y0, y1) - pad)
        lx1 = min(w, max(x0, x1) + pad + 1)
        ly1 = min(h, max(y0, y1) + pad + 1)
        if lx0 >= lx1 or ly0 >= ly1:
            return

        tx0 = lx0 // _TILE_SIZE
        tx1 = (lx1 - 1) // _TILE_SIZE
        ty0 = ly0 // _TILE_SIZE
        ty1 = (ly1 - 1) // _TILE_SIZE

        for ty in range(ty0, ty1 + 1):
            ry0 = ty * _TILE_SIZE
            ry1 = min(h, ry0 + _TILE_SIZE)
            for tx in range(tx0, tx1 + 1):
                key = (ty, tx)
                if key in self._stroke_saved_tiles:
                    continue
                rx0 = tx * _TILE_SIZE
                rx1 = min(w, rx0 + _TILE_SIZE)
                self._stroke_saved_tiles[key] = arr[ry0:ry1, rx0:rx1].copy()

    def _begin_stroke(self, layer: Literal["stage1", "borders"], value: int) -> None:
        self._active_stroke = True
        self._stroke_layer = layer
        self._stroke_saved_tiles.clear()
        self._stroke_value = value
        self._stroke_bbox = None

    def _finish_stroke(self) -> None:
        if not self._active_stroke or self._stroke_layer is None:
            self._active_stroke = False
            self._stroke_saved_tiles.clear()
            return

        layer = self._stroke_layer
        arr = self.project.stage1_canvas if layer == "stage1" else self.project.border_mask
        changed = False
        bbox = self._stroke_bbox

        if bbox is not None and self._stroke_saved_tiles:
            bx0, by0, bx1, by1 = bbox
            h, w = arr.shape
            bx0 = max(0, bx0)
            by0 = max(0, by0)
            bx1 = min(w, bx1)
            by1 = min(h, by1)
            if bx0 < bx1 and by0 < by1:
                before_crop = arr[by0:by1, bx0:bx1].copy()
                tx0 = bx0 // _TILE_SIZE
                tx1 = (bx1 - 1) // _TILE_SIZE
                ty0 = by0 // _TILE_SIZE
                ty1 = (by1 - 1) // _TILE_SIZE
                for ty in range(ty0, ty1 + 1):
                    tile_y0 = ty * _TILE_SIZE
                    for tx in range(tx0, tx1 + 1):
                        tile = self._stroke_saved_tiles.get((ty, tx))
                        if tile is None:
                            continue
                        tile_x0 = tx * _TILE_SIZE
                        th, tw = tile.shape
                        oy0 = max(by0, tile_y0)
                        oy1 = min(by1, tile_y0 + th)
                        ox0 = max(bx0, tile_x0)
                        ox1 = min(bx1, tile_x0 + tw)
                        if oy0 < oy1 and ox0 < ox1:
                            before_crop[oy0 - by0 : oy1 - by0, ox0 - bx0 : ox1 - bx0] = tile[
                                oy0 - tile_y0 : oy1 - tile_y0, ox0 - tile_x0 : ox1 - tile_x0
                            ]
                after_crop = arr[by0:by1, bx0:bx1]
                changed = self.history.push_crop_diff(layer, bx0, by0, before_crop, after_crop)

        self._active_stroke = False
        self._stroke_saved_tiles.clear()
        self._stroke_last_pt = None
        self._stroke_bbox = None

        if changed:
            self.project.drawing_dirty = True
            if self.stage == 2 and self.leak_preview_enabled:
                self.rebuild_display_image()
            self.drawingCommitted.emit()

    def _commit_one_shot(
        self,
        layer: Literal["stage1", "borders"],
        fn,
    ) -> None:
        arr = self.project.stage1_canvas if layer == "stage1" else self.project.border_mask
        before = arr.copy()
        bbox = fn(arr)
        if self.history.push_diff(layer, before, arr, bbox=bbox):
            self.project.drawing_dirty = True
            if bbox is not None and not (self.stage == 2 and self.leak_preview_enabled):
                self.update_display_region(*bbox)
            else:
                self.rebuild_display_image()
            self.drawingCommitted.emit()

    def pick_province_at(self, mx: int, my: int) -> Optional[int]:
        lmap = self.project.label_map
        if lmap is None:
            return None
        if not (0 <= mx < self.project.width and 0 <= my < self.project.height):
            return None
        pid = int(lmap[my, mx])
        if pid > 0 and pid in self.project.provinces:
            return pid
        return None

    def pick_edge_at(self, mx: float, my: float) -> Optional[str]:
        if not self.project.edges:
            return None
        tol = max(8.0 / max(self.zoom, 0.05), 5.0)
        tol2 = tol * tol
        best_eid: Optional[str] = None
        best_d2 = tol2
        bboxes = self._edge_bboxes

        for eid, edge in self.project.edges.items():
            eb = bboxes.get(eid)
            if eb is not None:
                if mx < eb[0] - tol or mx > eb[2] + tol or my < eb[1] - tol or my > eb[3] + tol:
                    continue
            mx0, my0 = edge.midpoint
            md2 = (mx - mx0) ** 2 + (my - my0) ** 2
            if md2 < best_d2:
                best_d2 = md2
                best_eid = eid
            for poly in edge.border_polylines:
                for i in range(len(poly) - 1):
                    ax, ay = poly[i]
                    bx, by = poly[i + 1]
                    if mx < min(ax, bx) - tol or mx > max(ax, bx) + tol:
                        continue
                    if my < min(ay, by) - tol or my > max(ay, by) + tol:
                        continue
                    dx = bx - ax
                    dy = by - ay
                    denom = dx * dx + dy * dy
                    if denom == 0.0:
                        d2 = (mx - ax) ** 2 + (my - ay) ** 2
                    else:
                        t = max(0.0, min(1.0, ((mx - ax) * dx + (my - ay) * dy) / denom))
                        px = ax + t * dx
                        py = ay + t * dy
                        d2 = (mx - px) ** 2 + (my - py) ** 2
                    if d2 < best_d2:
                        best_d2 = d2
                        best_eid = eid
        return best_eid

    # --- Zdarzenia myszy i klawiatury ---

    def wheelEvent(self, event: QWheelEvent) -> None:
        delta = event.angleDelta().y()
        if delta == 0:
            return
        factor = 1.18 if delta > 0 else (1.0 / 1.18)
        new_zoom = max(0.05, min(32.0, self.zoom * factor))
        if abs(new_zoom - self.zoom) < 1e-6:
            return
        pos = event.position()
        mx, my = self._screen_to_map_float(pos)
        self.zoom = new_zoom
        self.pan_x = pos.x() - mx * self.zoom
        self.pan_y = pos.y() - my * self.zoom
        self.zoomChanged.emit(self.zoom)
        self.update()

    def pan_by(self, dx: float, dy: float) -> None:
        """Przesuwa widok mapy o zadane przesunięcie ekranowe (dx, dy)."""
        if dx == 0.0 and dy == 0.0:
            return
        self.pan_x += dx
        self.pan_y += dy
        self.update()

    def _compute_pan_vector(self, step: float) -> tuple[float, float]:
        vx = 0.0
        vy = 0.0
        keys = self._pressed_pan_keys
        if Qt.Key.Key_W in keys or Qt.Key.Key_Up in keys:
            vy += 1.0
        if Qt.Key.Key_S in keys or Qt.Key.Key_Down in keys:
            vy -= 1.0
        if Qt.Key.Key_A in keys or Qt.Key.Key_Left in keys:
            vx += 1.0
        if Qt.Key.Key_D in keys or Qt.Key.Key_Right in keys:
            vx -= 1.0
        if vx != 0.0 and vy != 0.0:
            inv = 0.70710678
            vx *= inv
            vy *= inv
        if self._pan_shift_held:
            step *= 2.0
        return vx * step, vy * step

    def _on_pan_timer_tick(self) -> None:
        if not self._pressed_pan_keys:
            self._pan_timer.stop()
            return
        dx, dy = self._compute_pan_vector(_PAN_STEP_HOLD)
        self.pan_by(dx, dy)

    def handle_pan_key_press(
        self,
        key: int,
        modifiers: Qt.KeyboardModifier,
        is_auto_repeat: bool = False,
    ) -> bool:
        """Obsługuje wciśnięcie klawiszy WSAD i strzałek. Zwraca True, jeśli zdarzenie zostało obsłużone."""
        if key not in _PAN_KEYS:
            return False
        if modifiers & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier):
            return False
        self._pan_shift_held = bool(modifiers & Qt.KeyboardModifier.ShiftModifier)
        if not is_auto_repeat:
            self._pressed_pan_keys.add(key)
            dx, dy = self._compute_pan_vector(_PAN_STEP_TAP)
            self.pan_by(dx, dy)
            if not self._pan_timer.isActive():
                self._pan_timer.start()
        return True

    def handle_pan_key_release(self, key: int, is_auto_repeat: bool = False) -> bool:
        """Obsługuje puszczenie klawiszy WSAD i strzałek. Zwraca True, jeśli zdarzenie zostało obsłużone."""
        if key not in _PAN_KEYS:
            return False
        if not is_auto_repeat:
            self._pressed_pan_keys.discard(key)
            if not self._pressed_pan_keys:
                self._pan_timer.stop()
        return True

    def stop_keyboard_pan(self) -> None:
        """Zatrzymuje aktywne przesuwanie widoku klawiaturą."""
        self._pressed_pan_keys.clear()
        self._pan_shift_held = False
        if self._pan_timer.isActive():
            self._pan_timer.stop()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if self.handle_pan_key_press(event.key(), event.modifiers(), event.isAutoRepeat()):
            event.accept()
            return
        if event.key() == Qt.Key.Key_Space:
            self._space_held = True
            self.setCursor(Qt.CursorShape.OpenHandCursor)
        elif event.key() == Qt.Key.Key_Escape and self._poly_points:
            self._poly_points.clear()
            self.update()
        elif event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self._poly_points:
            self._commit_polygon_or_polyline()
        else:
            super().keyPressEvent(event)

    def keyReleaseEvent(self, event: QKeyEvent) -> None:
        if self.handle_pan_key_release(event.key(), event.isAutoRepeat()):
            event.accept()
            return
        if event.key() == Qt.Key.Key_Space:
            self._space_held = False
            self.unsetCursor()
        else:
            super().keyReleaseEvent(event)

    def focusOutEvent(self, event) -> None:
        self.stop_keyboard_pan()
        super().focusOutEvent(event)

    def _commit_polygon_or_polyline(self) -> None:
        pts = list(self._poly_points)
        self._poly_points.clear()
        if len(pts) < 2:
            self.update()
            return
        if self.stage == 1 and self.stage1_tool == "polygon" and len(pts) >= 3:
            self._commit_one_shot("stage1", lambda arr: fill_polygon(arr, pts, 1))
        elif self.stage == 2 and self.stage2_tool == "polyline":
            clip = self.project.stage1_canvas
            col = self.stage2_color
            sz = self.brush_size
            shp = self.brush_shape
            self._commit_one_shot(
                "borders",
                lambda arr: stroke_polyline(arr, pts, col, size=sz, shape=shp, closed=False, clip_mask=clip),
            )
        self.update()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        self.setFocus()
        pos = event.position()

        # Panning środkowym przyciskiem lub Spacja+LPM
        if event.button() == Qt.MouseButton.MiddleButton or (
            self._space_held and event.button() == Qt.MouseButton.LeftButton
        ):
            self._panning = True
            self._last_screen_pos = pos
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            return

        ix, iy = self._screen_to_map_int(pos, clamp=True)
        fx, fy = self._screen_to_map_float(pos)

        if self.stage == 1:
            if event.button() == Qt.MouseButton.RightButton and self.stage1_tool == "polygon":
                self._commit_polygon_or_polyline()
                return
            if event.button() != Qt.MouseButton.LeftButton:
                return

            if self.stage1_tool == "rect":
                self._drag_start_pt = (ix, iy)
                self._drag_curr_pt = (ix, iy)
                self.update()
            elif self.stage1_tool == "bucket":
                self._commit_one_shot("stage1", lambda arr: flood_fill(arr, ix, iy, 1))
            elif self.stage1_tool == "polygon":
                self._poly_points.append((ix, iy))
                self.update()
            elif self.stage1_tool in ("outline_pen", "brush", "eraser"):
                val = 2 if self.stage1_tool == "outline_pen" else (1 if self.stage1_tool == "brush" else 0)
                sz = min(4, self.brush_size) if self.stage1_tool == "outline_pen" else self.brush_size
                self._begin_stroke("stage1", val)
                self._backup_tiles_for_rect(self.project.stage1_canvas, ix, iy, ix, iy)
                self._stroke_last_pt = (ix, iy)
                bb = stamp_point(self.project.stage1_canvas, ix, iy, val, size=sz, shape=self.brush_shape)
                if bb is not None:
                    self._stroke_bbox = self._merge_bbox(self._stroke_bbox, bb)
                    self.update_display_region(*bb)

        elif self.stage == 2:
            if event.button() == Qt.MouseButton.RightButton and self.stage2_tool == "polyline":
                self._commit_polygon_or_polyline()
                return
            if event.button() not in (Qt.MouseButton.LeftButton, Qt.MouseButton.RightButton):
                return

            paint_val = self.stage2_color if event.button() == Qt.MouseButton.LeftButton else (1 - self.stage2_color)
            clip = self.project.stage1_canvas

            if self.stage2_tool == "brush":
                self._begin_stroke("borders", paint_val)
                self._backup_tiles_for_rect(self.project.border_mask, ix, iy, ix, iy)
                self._stroke_last_pt = (ix, iy)
                bb = stamp_point(
                    self.project.border_mask,
                    ix,
                    iy,
                    paint_val,
                    size=self.brush_size,
                    shape=self.brush_shape,
                    clip_mask=clip,
                )
                if bb is not None:
                    self._stroke_bbox = self._merge_bbox(self._stroke_bbox, bb)
                    self.update_display_region(*bb)
            elif self.stage2_tool in ("line", "rect"):
                self._stroke_value = paint_val
                self._drag_start_pt = (ix, iy)
                self._drag_curr_pt = (ix, iy)
                self.update()
            elif self.stage2_tool == "polyline":
                self._poly_points.append((ix, iy))
                self.update()
            elif self.stage2_tool == "bucket":
                self._commit_one_shot(
                    "borders",
                    lambda arr: flood_fill(arr, ix, iy, paint_val, clip_mask=clip),
                )

        elif self.stage == 3:
            if event.button() != Qt.MouseButton.LeftButton:
                return
            if self.graph_cursor_mode == "paint":
                self._painted_in_drag.clear()
                pid = self.pick_province_at(ix, iy)
                if pid is not None:
                    self._painted_in_drag.add(pid)
                    self.paintItemRequested.emit(pid)
                self._active_stroke = True
                return

            if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                self._box_select_active = True
                self._box_select_start = pos
                self._box_select_curr = pos
                self.update()
                return

            pid = self.pick_province_at(ix, iy)
            if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
                if pid is not None:
                    if pid in self.selected_provinces:
                        self.selected_provinces.remove(pid)
                    else:
                        self.selected_provinces.add(pid)
            else:
                self.selected_provinces = {pid} if pid is not None else set()
            self.provinceSelectionChanged.emit(sorted(self.selected_provinces))
            self.update()

        elif self.stage == 4:
            if event.button() != Qt.MouseButton.LeftButton:
                return
            if self.graph_cursor_mode == "paint":
                self._painted_in_drag.clear()
                eid = self.pick_edge_at(fx, fy)
                if eid is not None:
                    self._painted_in_drag.add(eid)
                    self.paintItemRequested.emit(eid)
                self._active_stroke = True
                return

            if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                self._box_select_active = True
                self._box_select_start = pos
                self._box_select_curr = pos
                self.update()
                return

            eid = self.pick_edge_at(fx, fy)
            if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
                if eid is not None:
                    if eid in self.selected_edges:
                        self.selected_edges.remove(eid)
                    else:
                        self.selected_edges.add(eid)
            else:
                self.selected_edges = {eid} if eid is not None else set()
            self.edgeSelectionChanged.emit(sorted(self.selected_edges))
            self.update()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        pos = event.position()
        if self._panning:
            delta = pos - self._last_screen_pos
            self.pan_x += delta.x()
            self.pan_y += delta.y()
            self._last_screen_pos = pos
            self.update()
            return

        ix, iy = self._screen_to_map_int(pos, clamp=True)
        fx, fy = self._screen_to_map_float(pos)

        ctx = ""
        if self.stage == 3:
            pid = self.pick_province_at(ix, iy)
            if pid != self.hovered_province:
                self.hovered_province = pid
                self.update()
            if pid is not None:
                ctx = f"Prowincja #{pid}"
        elif self.stage == 4:
            eid = self.pick_edge_at(fx, fy)
            if eid != self.hovered_edge:
                self.hovered_edge = eid
                self.update()
            if eid is not None and eid in self.project.edges:
                e = self.project.edges[eid]
                ctx = f"Granica {e.source} ↔ {e.target}"
        elif self.stage == 2:
            ctx = "Wewnątrz obrysu" if self.project.is_inside_outline(ix, iy) else "Poza obrysem (zablokowane)"
        else:
            s1v = int(self.project.stage1_canvas[iy, ix])
            ctx = {0: "Poza mapą", 1: "Obszar mapy", 2: "Linia konturu"}.get(s1v, "")

        self.cursorMoved.emit(ix, iy, ctx)

        if self.stage == 1:
            if self._drag_start_pt is not None:
                self._drag_curr_pt = (ix, iy)
                self.update()
            elif self._active_stroke and self._stroke_last_pt is not None:
                lx, ly = self._stroke_last_pt
                sz = min(4, self.brush_size) if self.stage1_tool == "outline_pen" else self.brush_size
                self._backup_tiles_for_rect(self.project.stage1_canvas, lx, ly, ix, iy)
                bb = stamp_line(
                    self.project.stage1_canvas,
                    lx,
                    ly,
                    ix,
                    iy,
                    self._stroke_value,
                    size=sz,
                    shape=self.brush_shape,
                )
                self._stroke_last_pt = (ix, iy)
                if bb is not None:
                    self._stroke_bbox = self._merge_bbox(self._stroke_bbox, bb)
                    self.update_display_region(*bb)

        elif self.stage == 2:
            if self._drag_start_pt is not None:
                self._drag_curr_pt = (ix, iy)
                self.update()
            elif self._active_stroke and self._stroke_last_pt is not None:
                lx, ly = self._stroke_last_pt
                self._backup_tiles_for_rect(self.project.border_mask, lx, ly, ix, iy)
                bb = stamp_line(
                    self.project.border_mask,
                    lx,
                    ly,
                    ix,
                    iy,
                    self._stroke_value,
                    size=self.brush_size,
                    shape=self.brush_shape,
                    clip_mask=self.project.stage1_canvas,
                )
                self._stroke_last_pt = (ix, iy)
                if bb is not None:
                    self._stroke_bbox = self._merge_bbox(self._stroke_bbox, bb)
                    self.update_display_region(*bb)

        elif self.stage == 3:
            if self._active_stroke and self.graph_cursor_mode == "paint":
                pid = self.pick_province_at(ix, iy)
                if pid is not None and pid not in self._painted_in_drag:
                    self._painted_in_drag.add(pid)
                    self.paintItemRequested.emit(pid)
            elif self._box_select_active:
                self._box_select_curr = pos
                self.update()

        elif self.stage == 4:
            if self._active_stroke and self.graph_cursor_mode == "paint":
                eid = self.pick_edge_at(fx, fy)
                if eid is not None and eid not in self._painted_in_drag:
                    self._painted_in_drag.add(eid)
                    self.paintItemRequested.emit(eid)
            elif self._box_select_active:
                self._box_select_curr = pos
                self.update()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._panning:
            self._panning = False
            self.setCursor(Qt.CursorShape.OpenHandCursor if self._space_held else Qt.CursorShape.ArrowCursor)
            return

        if self.stage == 1:
            if self._drag_start_pt is not None and self._drag_curr_pt is not None:
                x0, y0 = self._drag_start_pt
                x1, y1 = self._drag_curr_pt
                self._drag_start_pt = None
                self._drag_curr_pt = None
                mode = self.stage1_rect_mode
                self._commit_one_shot("stage1", lambda arr: fill_rect(arr, x0, y0, x1, y1, 1, mode=mode))
            elif self._active_stroke:
                self._finish_stroke()

        elif self.stage == 2:
            if self._drag_start_pt is not None and self._drag_curr_pt is not None:
                x0, y0 = self._drag_start_pt
                x1, y1 = self._drag_curr_pt
                self._drag_start_pt = None
                self._drag_curr_pt = None
                val = self._stroke_value
                sz = self.brush_size
                shp = self.brush_shape
                clip = self.project.stage1_canvas
                if self.stage2_tool == "line":
                    self._commit_one_shot(
                        "borders",
                        lambda arr: stamp_line(arr, x0, y0, x1, y1, val, size=sz, shape=shp, clip_mask=clip),
                    )
                elif self.stage2_tool == "rect":
                    self._commit_one_shot(
                        "borders",
                        lambda arr: stroke_rect(arr, x0, y0, x1, y1, val, size=sz, shape=shp, clip_mask=clip),
                    )
            elif self._active_stroke:
                self._finish_stroke()

        elif self.stage in (3, 4):
            self._active_stroke = False
            if self._box_select_active:
                self._box_select_active = False
                mx0, my0 = self._screen_to_map_float(self._box_select_start)
                mx1, my1 = self._screen_to_map_float(self._box_select_curr)
                rx0, rx1 = min(mx0, mx1), max(mx0, mx1)
                ry0, ry1 = min(my0, my1), max(my0, my1)
                add_mode = bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)

                if self.stage == 3:
                    hits = {
                        pid
                        for pid, prov in self.project.provinces.items()
                        if rx0 <= prov.position[0] <= rx1 and ry0 <= prov.position[1] <= ry1
                    }
                    self.selected_provinces = (self.selected_provinces | hits) if add_mode else hits
                    self.provinceSelectionChanged.emit(sorted(self.selected_provinces))
                else:
                    hits_e = {
                        eid
                        for eid, edge in self.project.edges.items()
                        if rx0 <= edge.midpoint[0] <= rx1 and ry0 <= edge.midpoint[1] <= ry1
                    }
                    self.selected_edges = (self.selected_edges | hits_e) if add_mode else hits_e
                    self.edgeSelectionChanged.emit(sorted(self.selected_edges))
                self.update()

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if (self.stage == 1 and self.stage1_tool == "polygon") or (
            self.stage == 2 and self.stage2_tool == "polyline"
        ):
            self._commit_polygon_or_polyline()

    def _edge_display_color(self, edge: BorderEdge, num_min: float, num_max: float) -> QColor:
        if not self.edge_color_attr:
            return QColor(0, 120, 215)
        defn = self.project.get_attribute_def("edge", self.edge_color_attr)
        if defn is None or defn.key not in edge.attributes:
            return QColor(115, 126, 142)
        r, g, b = value_to_rgb(defn, edge.attributes[defn.key], num_min, num_max)
        return QColor(r, g, b)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        # Klasyczne jasne szaro-niebieskie tło obszaru roboczego jak w MS Paint
        painter.fillRect(self.rect(), QColor(207, 214, 224))

        w, h = self.project.width, self.project.height
        vw_px, vh_px = float(self.width()), float(self.height())
        vis_x0 = max(0.0, (-self.pan_x) / self.zoom)
        vis_y0 = max(0.0, (-self.pan_y) / self.zoom)
        vis_x1 = min(float(w), (vw_px - self.pan_x) / self.zoom)
        vis_y1 = min(float(h), (vh_px - self.pan_y) / self.zoom)

        if self._display_qimage is not None and vis_x0 < vis_x1 and vis_y0 < vis_y1:
            use_lowres = (
                self._lowres_qimage is not None
                and self._lowres_stride > 1
                and self.zoom <= (1.25 / self._lowres_stride)
            )
            if use_lowres and self._lowres_qimage is not None:
                s = self._lowres_stride
                lw = self._lowres_qimage.width()
                lh = self._lowres_qimage.height()
                sx0 = max(0, int(math.floor(vis_x0 / s)))
                sy0 = max(0, int(math.floor(vis_y0 / s)))
                sx1 = min(lw, int(math.ceil(vis_x1 / s)))
                sy1 = min(lh, int(math.ceil(vis_y1 / s)))
                if sx0 < sx1 and sy0 < sy1:
                    src_rect = QRectF(sx0, sy0, sx1 - sx0, sy1 - sy0)
                    dst_rect = QRectF(
                        self.pan_x + sx0 * s * self.zoom,
                        self.pan_y + sy0 * s * self.zoom,
                        (sx1 - sx0) * s * self.zoom,
                        (sy1 - sy0) * s * self.zoom,
                    )
                    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
                    painter.drawImage(dst_rect, self._lowres_qimage, src_rect)
            else:
                sx0 = max(0, int(math.floor(vis_x0)))
                sy0 = max(0, int(math.floor(vis_y0)))
                sx1 = min(w, int(math.ceil(vis_x1)))
                sy1 = min(h, int(math.ceil(vis_y1)))
                if sx0 < sx1 and sy0 < sy1:
                    src_rect = QRectF(sx0, sy0, sx1 - sx0, sy1 - sy0)
                    dst_rect = QRectF(
                        self.pan_x + sx0 * self.zoom,
                        self.pan_y + sy0 * self.zoom,
                        (sx1 - sx0) * self.zoom,
                        (sy1 - sy0) * self.zoom,
                    )
                    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, self.zoom < 1.0)
                    painter.drawImage(dst_rect, self._display_qimage, src_rect)

        # Ostra prostokątna ramka płótna w stylu MS Paint
        full_rect = QRectF(self.pan_x, self.pan_y, w * self.zoom, h * self.zoom)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        painter.setPen(QPen(QColor(122, 134, 154), 1.0))
        painter.drawRect(full_rect)

        # Podgląd przeciąganego prostokąta / linii / wielokąta
        if self._drag_start_pt is not None and self._drag_curr_pt is not None:
            x0, y0 = self._drag_start_pt
            x1, y1 = self._drag_curr_pt
            painter.setPen(QPen(QColor(0, 120, 215), 2.0, Qt.PenStyle.DashLine))
            if (self.stage == 1 and self.stage1_tool == "rect") or (self.stage == 2 and self.stage2_tool == "rect"):
                sx0, sy0 = min(x0, x1), min(y0, y1)
                sx1, sy1 = max(x0, x1) + 1, max(y0, y1) + 1
                p0 = self._map_to_screen(sx0, sy0)
                p1 = self._map_to_screen(sx1, sy1)
                painter.drawRect(QRectF(p0, p1))
            elif self.stage == 2 and self.stage2_tool == "line":
                p0 = self._map_to_screen(x0 + 0.5, y0 + 0.5)
                p1 = self._map_to_screen(x1 + 0.5, y1 + 0.5)
                painter.drawLine(p0, p1)

        if self._poly_points:
            painter.setPen(QPen(QColor(0, 120, 215), 2.0))
            qpoly = QPolygonF([self._map_to_screen(px + 0.5, py + 0.5) for px, py in self._poly_points])
            painter.drawPolyline(qpoly)
            for px, py in self._poly_points:
                sp = self._map_to_screen(px + 0.5, py + 0.5)
                painter.setBrush(QColor(0, 120, 215))
                painter.drawRect(QRectF(sp.x() - 3, sp.y() - 3, 6, 6))

        # Nakładki wektorowe Etapu 3 i Etapu 4 (przycinane do widocznego obszaru)
        if self.stage in (3, 4) and self.project.provinces:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            pad = 24.0 / max(self.zoom, 0.05)
            cvx0, cvy0 = vis_x0 - pad, vis_y0 - pad
            cvx1, cvy1 = vis_x1 + pad, vis_y1 + pad

            e_num_min, e_num_max = 0.0, 1.0
            if self.stage == 4 and self.edge_color_attr:
                edef = self.project.get_attribute_def("edge", self.edge_color_attr)
                if edef is not None and edef.kind == "number":
                    evals = []
                    for ed in self.project.edges.values():
                        if edef.key in ed.attributes:
                            try:
                                evals.append(float(ed.attributes[edef.key]))
                            except (TypeError, ValueError):
                                pass
                    if evals:
                        e_num_min, e_num_max = min(evals), max(evals)

            if self.stage == 4:
                bboxes = self._edge_bboxes
                for eid, edge in self.project.edges.items():
                    eb = bboxes.get(eid)
                    if eb is not None and (eb[2] < cvx0 or eb[0] > cvx1 or eb[3] < cvy0 or eb[1] > cvy1):
                        continue
                    is_sel = eid in self.selected_edges
                    is_hov = eid == self.hovered_edge
                    col = self._edge_display_color(edge, e_num_min, e_num_max)
                    width = 5.0 if is_sel else (4.0 if is_hov else 2.6)
                    pen = QPen(QColor(220, 40, 40) if is_sel else col, width)
                    pen.setCapStyle(Qt.PenCapStyle.FlatCap)
                    pen.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
                    painter.setPen(pen)
                    for poly in edge.border_polylines:
                        if len(poly) >= 2:
                            painter.drawPolyline(QPolygonF([self._map_to_screen(x, y) for x, y in poly]))
                    mp = self._map_to_screen(edge.midpoint[0], edge.midpoint[1])
                    painter.setBrush(QColor(255, 220, 40) if is_sel else col)
                    painter.setPen(QPen(QColor(20, 20, 20), 1.2))
                    r = 5.0 if (is_sel or is_hov) else 3.5
                    painter.drawRect(QRectF(mp.x() - r, mp.y() - r, r * 2, r * 2))

            if self.stage == 3:
                for pid in self.selected_provinces:
                    prov = self.project.provinces.get(pid)
                    if prov and prov.contour:
                        bx0, by0, bx1, by1 = prov.bbox
                        if bx1 < cvx0 or bx0 > cvx1 or by1 < cvy0 or by0 > cvy1:
                            continue
                        painter.setPen(QPen(QColor(0, 120, 215), 2.5))
                        painter.setBrush(QColor(0, 120, 215, 48))
                        painter.drawPolygon(QPolygonF([self._map_to_screen(x, y) for x, y in prov.contour]))
                if self.hovered_province and self.hovered_province not in self.selected_provinces:
                    prov = self.project.provinces.get(self.hovered_province)
                    if prov and prov.contour:
                        bx0, by0, bx1, by1 = prov.bbox
                        if not (bx1 < cvx0 or bx0 > cvx1 or by1 < cvy0 or by0 > cvy1):
                            painter.setPen(QPen(QColor(0, 90, 158), 1.8, Qt.PenStyle.DashLine))
                            painter.setBrush(Qt.BrushStyle.NoBrush)
                            painter.drawPolygon(QPolygonF([self._map_to_screen(x, y) for x, y in prov.contour]))

            if self.show_graph_overlay:
                painter.setPen(QPen(QColor(30, 30, 30, 160), 1.4))
                for edge in self.project.edges.values():
                    p1 = self.project.provinces.get(edge.source)
                    p2 = self.project.provinces.get(edge.target)
                    if p1 and p2:
                        painter.drawLine(
                            self._map_to_screen(p1.position[0], p1.position[1]),
                            self._map_to_screen(p2.position[0], p2.position[1]),
                        )
                for pid, prov in self.project.provinces.items():
                    px, py = prov.position
                    if px < cvx0 or px > cvx1 or py < cvy0 or py > cvy1:
                        continue
                    sp = self._map_to_screen(px, py)
                    is_sel = pid in self.selected_provinces
                    painter.setBrush(QColor(0, 120, 215) if is_sel else QColor(255, 255, 255))
                    painter.setPen(QPen(QColor(0, 0, 0), 1.5))
                    r = 4.5 if is_sel else 3.5
                    painter.drawRect(QRectF(sp.x() - r, sp.y() - r, r * 2, r * 2))

            if self.show_labels and self.zoom >= 0.25:
                font = QFont("Segoe UI", 8)
                font.setBold(True)
                painter.setFont(font)
                if self.stage == 3:
                    for pid, prov in self.project.provinces.items():
                        px, py = prov.position
                        if px < cvx0 or px > cvx1 or py < cvy0 or py > cvy1:
                            continue
                        sp = self._map_to_screen(px, py)
                        txt = f"{pid}"
                        if self.province_color_attr and self.province_color_attr in prov.attributes:
                            txt = f"{pid}: {prov.attributes[self.province_color_attr]}"
                        rect = QRectF(sp.x() - 60, sp.y() - 10, 120, 20)
                        dark_bg = False
                        if self._prov_lut_cache is not None and pid < len(self._prov_lut_cache):
                            cr, cg, cb = (int(v) for v in self._prov_lut_cache[pid])
                            dark_bg = (0.299 * cr + 0.587 * cg + 0.114 * cb) < 120.0
                        if dark_bg:
                            painter.setPen(QColor(0, 0, 0))
                            painter.drawText(rect.translated(1, 1), Qt.AlignmentFlag.AlignCenter, txt)
                            painter.setPen(QColor(255, 255, 255))
                            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, txt)
                        else:
                            painter.setPen(QColor(255, 255, 255))
                            painter.drawText(rect.translated(1, 1), Qt.AlignmentFlag.AlignCenter, txt)
                            painter.setPen(QColor(15, 15, 15))
                            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, txt)
                elif self.stage == 4 and self.edge_color_attr:
                    for edge in self.project.edges.values():
                        if self.edge_color_attr not in edge.attributes:
                            continue
                        mx, my = edge.midpoint
                        if mx < cvx0 or mx > cvx1 or my < cvy0 or my > cvy1:
                            continue
                        sp = self._map_to_screen(mx, my)
                        txt = str(edge.attributes[self.edge_color_attr])
                        rect = QRectF(sp.x() - 60, sp.y() - 18, 120, 20)
                        painter.setPen(QColor(255, 255, 255))
                        painter.drawText(rect.translated(1, 1), Qt.AlignmentFlag.AlignCenter, txt)
                        painter.setPen(QColor(15, 15, 15))
                        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, txt)

        # Prostokąt zaznaczania wielu elementów (Shift+przeciągnięcie)
        if self._box_select_active:
            painter.setPen(QPen(QColor(0, 120, 215), 1.5, Qt.PenStyle.DashLine))
            painter.setBrush(QColor(0, 120, 215, 45))
            painter.drawRect(QRectF(self._box_select_start, self._box_select_curr).normalized())

        painter.end()
