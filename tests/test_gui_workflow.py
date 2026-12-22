"""Testy przepływu GUI (PySide6 offscreen): 4 etapy, brak zahardkodowanych atrybutów, zapis/odczyt."""

from __future__ import annotations

import os
import re
import pytest
import numpy as np
from PIL import Image
from PySide6.QtWidgets import QApplication

from world_painter.canvas_ops import fill_rect, stamp_line
from world_painter.gui.main_window import MainWindow
from world_painter.gui.theme import PAINT_STYLESHEET
from world_painter.models import AttributeDef


def test_paint_stylesheet_has_only_rectangular_borders():
    radii = re.findall(r"border-radius\s*:\s*([^;]+);", PAINT_STYLESHEET)
    assert len(radii) > 0
    for r in radii:
        assert r.strip() == "0px", f"Znaleziono zaokrąglone obramowanie: border-radius: {r}"


@pytest.fixture(scope="module")
def qapp():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def test_full_gui_workflow(qapp, tmp_path):
    win = MainWindow()
    win.create_new_map(120, 100, fill_full_outline=False)

    # Brak zahardkodowanych atrybutów
    assert win.project.province_attribute_defs == []
    assert win.project.edge_attribute_defs == []
    assert win.stage3_panel.editor.schema_list.count() == 0
    assert win.stage4_panel.editor.schema_list.count() == 0

    # Import tła PNG o tych samych wymiarach
    bg_path = tmp_path / "ref.png"
    Image.fromarray(np.full((100, 120, 4), 180, dtype=np.uint8), mode="RGBA").save(bg_path)
    assert win.import_background(bg_path, resize_canvas=False)
    assert win.project.background_rgba is not None

    # Etap 1: wybór prostokąta obrysu
    fill_rect(win.project.stage1_canvas, 10, 10, 109, 89, 1, mode="replace")
    win.project.drawing_dirty = True

    # Przejście do Etapu 2 i rysowanie granic (wyłącznie 0 / 1)
    win.switch_stage(2)
    assert win.current_stage == 2
    stamp_line(
        win.project.border_mask,
        60,
        10,
        60,
        89,
        value=0,
        size=2,
        shape="square",
        clip_mask=win.project.outline_mask,
    )
    win.project.drawing_dirty = True

    # Przejście do Etapu 3 (automatyczna ekstrakcja prowincji)
    summary = win.switch_stage(3)
    assert summary is not None
    assert summary.province_count == 2
    assert summary.edge_count == 1

    # Użytkownik definiuje atrybuty prowincji i maluje atrybut
    win.project.add_attribute_def(
        "province",
        AttributeDef(key="typ", kind="enum", options=["Ląd", "Morze", "Brzeg"]),
    )
    win.project.add_attribute_def("province", AttributeDef(key="populacja", kind="number"))
    win.stage3_panel.editor.refresh_all()

    p1, p2 = sorted(win.project.provinces.keys())
    win.stage3_panel.editor.mode_paint_btn.setChecked(True)
    win.stage3_panel.editor.apply_paint_to_item(p1)
    assert win.project.provinces[p1].attributes["typ"] == "Ląd"
    assert "typ" not in win.project.provinces[p2].attributes

    # Edycja grupowa z poziomu inspektora
    win.stage3_panel.editor.set_selection([p1, p2])
    win.project.set_item_attribute("province", p1, "populacja", 100000)

    # Przejście do Etapu 4 i zdefiniowanie atrybutu krawędzi
    win.switch_stage(4)
    win.project.add_attribute_def(
        "edge",
        AttributeDef(key="typ", kind="enum", options=["zwykła", "rzeka"]),
    )
    win.stage4_panel.editor.refresh_all()
    eid = next(iter(win.project.edges.keys()))
    win.project.set_item_attribute("edge", eid, "typ", "rzeka")

    # Zapis do .zip i wczytanie w nowym oknie
    out_zip = tmp_path / "projekt.zip"
    assert win.save_project(out_zip)

    win2 = MainWindow()
    assert win2.load_project(out_zip)
    assert len(win2.project.provinces) == 2
    assert len(win2.project.edges) == 1
    assert win2.project.provinces[p1].attributes == {"typ": "Ląd", "populacja": 100000}
    assert win2.project.edges[eid].attributes == {"typ": "rzeka"}

    # Dalsza edycja, upscaling w GUI i ponowny zapis
    win2.project.set_item_attribute("province", p2, "typ", "Morze")
    assert win2.upscale_map(360, 300, mode="smooth", border_thickness_px=2)
    assert win2.project.width == 360
    assert win2.project.height == 300
    assert win2.project.provinces[p1].attributes == {"typ": "Ląd", "populacja": 100000}
    assert win2.project.provinces[p2].attributes == {"typ": "Morze"}
    assert win2.project.edges[eid].attributes == {"typ": "rzeka"}

    out_zip2 = tmp_path / "projekt_v2.zip"
    assert win2.save_project(out_zip2)

    win3 = MainWindow(initial_zip=out_zip2)
    assert win3.project.width == 360
    assert win3.project.height == 300
    assert win3.project.provinces[p2].attributes["typ"] == "Morze"
    assert win3.project.edges[eid].attributes["typ"] == "rzeka"
    win.close()
    win2.close()
    win3.close()
