"""Testy wydajności dla rozdzielczości 4000×4000."""

from __future__ import annotations

import os
import time
import pytest
from PySide6.QtWidgets import QApplication

from world_painter.canvas_ops import CanvasHistory, stamp_line
from world_painter.extraction import extract_map_graph
from world_painter.gui.map_canvas import MapCanvas
from world_painter.models import WorldMapProject


@pytest.fixture(scope="module")
def qapp():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def test_extract_4000x4000_performance():
    proj = WorldMapProject.create_blank(4000, 4000, fill_full_outline=True)
    proj.border_mask[:, 1998:2002] = 0
    proj.border_mask[1998:2002, :] = 0

    t0 = time.perf_counter()
    summary = extract_map_graph(proj)
    elapsed = time.perf_counter() - t0

    assert summary.province_count == 4
    assert summary.edge_count == 4
    assert elapsed < 3.0, f"Ekstrakcja 4000×4000 trwała za długo: {elapsed:.3f}s"


def test_canvas_dirty_rect_and_lazy_undo_4000x4000(qapp):
    proj = WorldMapProject.create_blank(4000, 4000, fill_full_outline=True)
    history = CanvasHistory(max_steps=20)
    canvas = MapCanvas(proj, history)
    canvas.set_stage(2)
    canvas.stage2_color = 0
    canvas.brush_size = 4

    t0 = time.perf_counter()
    canvas._begin_stroke("borders", 0)
    lx, ly = 1000, 1000
    for i in range(1, 21):
        nx = 1000 + i * 25
        ny = 1000 + i * 10
        canvas._backup_tiles_for_rect(proj.border_mask, lx, ly, nx, ny)
        bb = stamp_line(
            proj.border_mask,
            lx,
            ly,
            nx,
            ny,
            0,
            size=canvas.brush_size,
            shape=canvas.brush_shape,
            clip_mask=proj.stage1_canvas,
        )
        lx, ly = nx, ny
        if bb is not None:
            canvas._stroke_bbox = canvas._merge_bbox(canvas._stroke_bbox, bb)
            canvas.update_display_region(*bb)
    canvas._finish_stroke()
    elapsed = time.perf_counter() - t0

    assert elapsed < 0.5, f"20 kroków rysowania na 4000×4000 trwało za długo: {elapsed:.3f}s"
    assert proj.border_mask[1000, 1000] == 0
    assert proj.border_mask[1200, 1500] == 0

    # Undo i Redo muszą poprawnie przywrócić stan kafelkowy
    assert history.can_undo
    history.undo(proj.stage1_canvas, proj.border_mask)
    assert proj.border_mask[1000, 1000] == 1
    assert proj.border_mask[1200, 1500] == 1

    assert history.can_redo
    history.redo(proj.stage1_canvas, proj.border_mask)
    assert proj.border_mask[1000, 1000] == 0
    assert proj.border_mask[1200, 1500] == 0

    canvas.close()
