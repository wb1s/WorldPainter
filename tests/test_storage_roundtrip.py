"""Testy pełnego cyklu zapisu do .zip, wczytania, edycji i ponownego zapisu."""

from __future__ import annotations

import json
import zipfile
import numpy as np
from PIL import Image

from world_painter.canvas_ops import fill_rect, stamp_line
from world_painter.extraction import extract_map_graph
from world_painter.models import AttributeDef, BorderEdge, WorldMapProject
from world_painter.storage import load_project_zip, save_project_zip


def test_zip_roundtrip_and_reedit(tmp_path):
    proj = WorldMapProject.create_blank(100, 80, fill_full_outline=False)
    fill_rect(proj.stage1_canvas, 5, 5, 94, 74, 1, mode="replace")
    stamp_line(proj.border_mask, 50, 5, 50, 74, value=0, size=2, shape="square")

    # Tło PNG
    bg = np.zeros((80, 100, 4), dtype=np.uint8)
    bg[:, :, 0] = 40
    bg[:, :, 1] = 120
    bg[:, :, 2] = 180
    bg[:, :, 3] = 255
    proj.background_rgba = bg

    extract_map_graph(proj)
    assert len(proj.provinces) == 2
    assert len(proj.edges) == 1

    # Zero zahardkodowanych atrybutów na starcie
    p_fresh = WorldMapProject.create_blank(32, 32)
    assert p_fresh.province_attribute_defs == []
    assert p_fresh.edge_attribute_defs == []

    # Dodaj atrybuty użytkownika (nie wszystkie prowincje mają te same atrybuty)
    proj.add_attribute_def(
        "province",
        AttributeDef(key="typ", kind="enum", options=["Ląd", "Morze", "Brzeg"]),
    )
    proj.add_attribute_def(
        "province",
        AttributeDef(key="populacja", kind="number"),
    )
    proj.add_attribute_def(
        "edge",
        AttributeDef(key="typ", kind="enum", options=["lądowa", "rzeka"]),
    )

    p1_id, p2_id = sorted(proj.provinces.keys())
    proj.set_item_attribute("province", p1_id, "typ", "Ląd")
    proj.set_item_attribute("province", p1_id, "populacja", 100000)
    proj.set_item_attribute("province", p2_id, "typ", "Morze")
    # Prowincja p2 (Morze) celowo nie ma atrybutu "populacja"

    eid = BorderEdge.make_id(p1_id, p2_id)
    proj.set_item_attribute("edge", eid, "typ", "rzeka")

    zip1 = tmp_path / "mapa_v1.zip"
    save_project_zip(proj, zip1)
    assert zip1.exists()

    with zipfile.ZipFile(zip1, "r") as zf:
        names = set(zf.namelist())
        assert {
            "map.json",
            "outline_mask.png",
            "borders_bw.png",
            "border_layer_raw.png",
            "province_ids.png",
            "preview_colored.png",
            "background.png",
        }.issubset(names)

        doc = json.loads(zf.read("map.json").decode("utf-8"))
        assert len(doc["provinces"]) == 2
        assert len(doc["edges"]) == 1
        assert doc["provinces"][0]["attributes"]["populacja"] == 100000
        assert "populacja" not in doc["provinces"][1]["attributes"]

        # Weryfikacja province_ids.png
        with Image.open(zf.open("province_ids.png")) as im:
            arr = np.asarray(im.convert("RGB"), dtype=np.int32)
            decoded = (arr[:, :, 0] << 16) | (arr[:, :, 1] << 8) | arr[:, :, 2]
            assert set(np.unique(decoded).tolist()) == {0, p1_id, p2_id}

    # Wczytanie, edycja rysunku i atrybutów, ponowny zapis
    loaded = load_project_zip(zip1)
    assert loaded.width == 100
    assert loaded.height == 80
    assert loaded.background_rgba is not None
    assert loaded.provinces[p1_id].attributes == {"typ": "Ląd", "populacja": 100000}
    assert loaded.provinces[p2_id].attributes == {"typ": "Morze"}
    assert loaded.edges[eid].attributes == {"typ": "rzeka"}

    # Dorysuj nową granicę dzielącą jedną z prowincji i zmień atrybut
    stamp_line(loaded.border_mask, 5, 40, 49, 40, value=0, size=2, shape="square")
    loaded.drawing_dirty = True
    extract_map_graph(loaded, preserve_existing=True)
    assert len(loaded.provinces) == 3
    assert loaded.provinces[p2_id].attributes == {"typ": "Morze"}

    zip2 = tmp_path / "mapa_v2.zip"
    save_project_zip(loaded, zip2)
    loaded2 = load_project_zip(zip2)
    assert len(loaded2.provinces) == 3
    assert loaded2.provinces[p2_id].attributes == {"typ": "Morze"}
