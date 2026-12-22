"""Testy automatycznego wydzielania prowincji, konturów, pozycji i sąsiadów."""

from __future__ import annotations

import numpy as np

from world_painter.canvas_ops import fill_rect, stamp_line, stroke_rect
from world_painter.extraction import extract_map_graph
from world_painter.models import AttributeDef, WorldMapProject


def _point_in_polygon(pt: tuple[float, float], poly: list[tuple[float, float]]) -> bool:
    x, y = pt
    inside = False
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        if ((y1 > y) != (y2 > y)) and (x < (x2 - x1) * (y - y1) / (y2 - y1 + 1e-18) + x1):
            inside = not inside
    return inside


def test_four_provinces_thin_and_thick_borders():
    for thickness in (1, 10):
        proj = WorldMapProject.create_blank(120, 100, fill_full_outline=True)
        stamp_line(proj.border_mask, 60, 0, 60, 99, value=0, size=thickness, shape="square")
        stamp_line(proj.border_mask, 0, 50, 119, 50, value=0, size=thickness, shape="square")

        summary = extract_map_graph(proj)
        assert summary.province_count == 4
        assert summary.edge_count == 4
        assert len(proj.provinces) == 4
        assert len(proj.edges) == 4

        for pid, prov in proj.provinces.items():
            assert len(prov.neighbors) == 2
            assert len(prov.contour) >= 4
            assert _point_in_polygon(prov.position, prov.contour)
            ix, iy = int(prov.position[0]), int(prov.position[1])
            assert proj.label_map is not None
            assert proj.label_map[iy, ix] == pid

        for edge in proj.edges.values():
            assert edge.length_px > 20.0
            assert len(edge.border_polylines) >= 1


def test_diagonal_one_pixel_border_separates_provinces():
    proj = WorldMapProject.create_blank(60, 60, fill_full_outline=True)
    stamp_line(proj.border_mask, 0, 0, 59, 59, value=0, size=1, shape="square")

    summary = extract_map_graph(proj)
    assert summary.province_count == 2
    assert summary.edge_count == 1
    p1, p2 = proj.provinces[1], proj.provinces[2]
    assert p1.neighbors == [2]
    assert p2.neighbors == [1]


def test_void_outside_outline_blocks_false_coast_neighbors():
    proj = WorldMapProject.create_blank(160, 120, fill_full_outline=False)
    # Wyspa pośrodku z dwiema nieprzylegającymi prowincjami rozdzielonymi środkową prowincją
    fill_rect(proj.stage1_canvas, 20, 20, 139, 99, 1, mode="replace")
    # Gruba czarna linia wybrzeża na obwodzie obrysu + dwa podziały pionowe tworzące 3 pasy (lewy, środek, prawy)
    stroke_rect(proj.border_mask, 20, 20, 139, 99, value=0, size=3, shape="square")
    stamp_line(proj.border_mask, 60, 20, 60, 99, value=0, size=3, shape="square")
    stamp_line(proj.border_mask, 100, 20, 100, 99, value=0, size=3, shape="square")

    summary = extract_map_graph(proj)
    assert summary.province_count == 3
    # Prowincje skrajne nie mogą stykać się przez zewnętrzny czarny kontur nadmorski (bo tam jest VOID=-1)
    assert summary.edge_count == 2
    degrees = sorted(len(p.neighbors) for p in proj.provinces.values())
    assert degrees == [1, 1, 2]


def test_enclave_hole_and_noise_filter_and_id_preservation():
    proj = WorldMapProject.create_blank(140, 140, fill_full_outline=True)
    # Enklawa w środku
    stroke_rect(proj.border_mask, 40, 40, 99, 99, value=0, size=2, shape="square")
    # Szum: biała kropka 2x2 wewnątrz czarnego bloku przy krawędzi mapy
    fill_rect(proj.border_mask, 0, 0, 11, 11, 0, mode="add")
    fill_rect(proj.border_mask, 4, 4, 5, 5, 1, mode="add")

    summary = extract_map_graph(proj)
    assert summary.province_count == 2
    assert summary.filtered_noise_regions == 1

    outer = max(proj.provinces.values(), key=lambda p: p.area_px)
    inner = min(proj.provinces.values(), key=lambda p: p.area_px)
    assert len(outer.holes) == 1
    assert inner.id in outer.neighbors
    assert outer.id in inner.neighbors

    # Nadaj własny atrybut, a następnie podziel zewnętrzną prowincję i przelicz z zachowaniem ID
    proj.add_attribute_def("province", AttributeDef(key="typ", kind="enum", options=["Ląd", "Morze"]))
    proj.set_item_attribute("province", inner.id, "typ", "Morze")

    stamp_line(proj.border_mask, 0, 70, 39, 70, value=0, size=2, shape="square")
    stamp_line(proj.border_mask, 100, 70, 139, 70, value=0, size=2, shape="square")

    summary2 = extract_map_graph(proj, preserve_existing=True)
    assert summary2.province_count == 3
    assert summary2.preserved_province_ids >= 1
    assert proj.provinces[inner.id].attributes.get("typ") == "Morze"
