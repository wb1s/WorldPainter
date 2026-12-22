"""Testy operacji rysunkowych bez antyaliasingu oraz historii Undo/Redo."""

from __future__ import annotations

import numpy as np

from world_painter.canvas_ops import (
    CanvasHistory,
    auto_fill_enclosed_outline_if_needed,
    fill_full_canvas_rect,
    fill_polygon,
    fill_rect,
    flood_fill,
    stamp_line,
    stroke_rect,
)


def test_rect_and_full_canvas_outline():
    arr = np.zeros((100, 120), dtype=np.uint8)
    fill_rect(arr, 10, 20, 50, 60, 1, mode="replace")
    assert arr[20, 10] == 1
    assert arr[60, 50] == 1
    assert arr[19, 10] == 0
    assert arr[61, 50] == 0

    # Tryb add i subtract
    fill_rect(arr, 40, 40, 80, 70, 1, mode="add")
    assert arr[65, 75] == 1
    fill_rect(arr, 15, 25, 25, 35, 1, mode="subtract")
    assert arr[30, 20] == 0

    # Pełne płótno
    fill_full_canvas_rect(arr, 1)
    assert np.all(arr == 1)


def test_enclosed_contour_autofill_and_bucket():
    s1 = np.zeros((80, 80), dtype=np.uint8)
    stroke_rect(s1, 10, 10, 60, 60, value=2, size=2, shape="square")
    assert not np.any(s1 == 1)

    changed = auto_fill_enclosed_outline_if_needed(s1)
    assert changed is True
    assert s1[35, 35] == 1
    assert s1[10, 10] == 1
    assert s1[2, 2] == 0

    # Kubełek na zamkniętym wielokącie
    s2 = np.zeros((80, 80), dtype=np.uint8)
    fill_polygon(s2, [(20, 20), (60, 20), (40, 60)], value=1)
    assert s2[30, 40] == 1
    assert s2[5, 5] == 0

    # Kubełek wewnątrz obramowania
    s3 = np.ones((50, 50), dtype=np.uint8)
    stroke_rect(s3, 10, 10, 30, 30, value=0, size=1, shape="square")
    flood_fill(s3, 20, 20, 0)
    assert s3[20, 20] == 0
    assert s3[5, 5] == 1


def test_border_drawing_clipped_to_outline_and_undo_redo():
    outline = np.zeros((60, 60), dtype=np.uint8)
    fill_rect(outline, 10, 10, 49, 49, 1, mode="replace")
    clip = outline == 1

    borders = np.ones((60, 60), dtype=np.uint8)
    history = CanvasHistory(max_steps=10)

    before = borders.copy()
    bb = stamp_line(borders, 0, 30, 59, 30, value=0, size=3, shape="square", clip_mask=clip)
    assert bb is not None
    assert history.push_diff("borders", before, borders, bbox=bb)

    # Piksele poza obrysem pozostały nienaruszone (1), wewnątrz są 0
    assert borders[30, 5] == 1
    assert borders[30, 25] == 0
    assert set(np.unique(borders).tolist()).issubset({0, 1})

    # Undo i Redo
    assert history.can_undo
    history.undo(outline, borders)
    assert borders[30, 25] == 1
    assert history.can_redo
    history.redo(outline, borders)
    assert borders[30, 25] == 0
