"""Testy upscalingu / zmiany rozdzielczości mapy (tryby smooth i nearest)."""

from __future__ import annotations

import numpy as np
import pytest

from world_painter.canvas_ops import fill_polygon, fill_rect, stamp_line
from world_painter.extraction import extract_map_graph
from world_painter.models import AttributeDef, BorderEdge, WorldMapProject
from world_painter.storage import load_project_zip, save_project_zip
from world_painter.upscale import upscale_project


def _make_sample_project() -> tuple[WorldMapProject, list[int], str]:
    proj = WorldMapProject.create_blank(100, 100, fill_full_outline=True)
    stamp_line(proj.border_mask, 50, 0, 50, 99, value=0, size=2, shape="square")
    stamp_line(proj.border_mask, 0, 50, 99, 50, value=0, size=2, shape="square")
    extract_map_graph(proj)

    proj.add_attribute_def("province", AttributeDef(key="typ", kind="enum", options=["Ląd", "Morze"]))
    proj.add_attribute_def("province", AttributeDef(key="populacja", kind="number"))
    proj.add_attribute_def("edge", AttributeDef(key="typ", kind="enum", options=["lądowa", "rzeka"]))

    pids = sorted(proj.provinces.keys())
    proj.set_item_attribute("province", pids[0], "typ", "Ląd")
    proj.set_item_attribute("province", pids[0], "populacja", 125000)
    proj.set_item_attribute("province", pids[1], "typ", "Morze")

    eid = BorderEdge.make_id(pids[0], pids[1])
    proj.set_item_attribute("edge", eid, "typ", "rzeka")
    return proj, pids, eid


@pytest.mark.parametrize("mode", ["smooth", "nearest"])
def test_upscale_100_to_1000_preserves_graph_and_attributes(mode, tmp_path):
    proj, pids, eid = _make_sample_project()
    assert len(proj.provinces) == 4
    assert len(proj.edges) == 4

    scaled = upscale_project(proj, 1000, 1000, mode=mode, border_thickness_px=2)
    assert scaled.width == 1000
    assert scaled.height == 1000
    assert scaled.stage1_canvas.shape == (1000, 1000)
    assert scaled.border_mask.shape == (1000, 1000)
    assert sorted(scaled.provinces.keys()) == pids
    assert len(scaled.edges) == 4

    # Sprawdź zachowanie sąsiedztwa, pozycji wewnątrz prowincji i atrybutów
    for pid in pids:
        assert scaled.provinces[pid].neighbors == proj.provinces[pid].neighbors
        px, py = scaled.provinces[pid].position
        assert scaled.label_map is not None
        assert scaled.label_map[int(py), int(px)] == pid

    assert scaled.provinces[pids[0]].attributes == {"typ": "Ląd", "populacja": 125000}
    assert scaled.provinces[pids[1]].attributes == {"typ": "Morze"}
    assert scaled.edges[eid].attributes == {"typ": "rzeka"}

    # Ciągłe czarne granice wewnątrz obrysu
    assert np.any((scaled.stage1_canvas == 1) & (scaled.border_mask == 0))

    # Zapis i ponowne wczytanie przeskalowanej mapy
    out_zip = tmp_path / f"scaled_{mode}.zip"
    save_project_zip(scaled, out_zip)
    reloaded = load_project_zip(out_zip)
    assert reloaded.width == 1000
    assert reloaded.height == 1000
    assert reloaded.provinces[pids[0]].attributes == {"typ": "Ląd", "populacja": 125000}
    assert reloaded.edges[eid].attributes == {"typ": "rzeka"}


@pytest.mark.parametrize("mode", ["smooth", "nearest"])
def test_upscale_outline_only_stage1(mode):
    proj = WorldMapProject.create_blank(100, 100, fill_full_outline=False)
    fill_rect(proj.stage1_canvas, 20, 20, 79, 79, 1, mode="replace")
    proj.drawing_dirty = True

    scaled = upscale_project(proj, 500, 500, mode=mode)
    assert scaled.width == 500
    assert scaled.height == 500
    assert scaled.stage1_canvas[250, 250] == 1
    assert scaled.stage1_canvas[10, 10] == 0
    assert scaled.drawing_dirty is True


def test_upscale_irregular_island_preserves_void():
    proj = WorldMapProject.create_blank(120, 120, fill_full_outline=False)
    fill_polygon(proj.stage1_canvas, [(20, 60), (60, 20), (100, 60), (60, 100)], value=1)
    stamp_line(proj.border_mask, 60, 20, 60, 100, value=0, size=2, shape="square", clip_mask=proj.stage1_canvas)
    extract_map_graph(proj)
    assert len(proj.provinces) == 2

    scaled = upscale_project(proj, 600, 600, mode="smooth", border_thickness_px=3)
    assert scaled.width == 600
    assert scaled.height == 600
    assert len(scaled.provinces) == 2
    assert len(scaled.edges) == 1
    # Narożniki obrazu muszą pozostać pustką
    assert scaled.stage1_canvas[5, 5] == 0
    assert scaled.stage1_canvas[5, 594] == 0
    assert scaled.stage1_canvas[594, 5] == 0
    assert scaled.stage1_canvas[594, 594] == 0
    # Środek wyspy wewnątrz aktywnego obszaru
    assert scaled.stage1_canvas[300, 300] == 1
