"""Zapis i odczyt paczki mapy (.zip) oraz import obrazu tła PNG."""

from __future__ import annotations

import io
import json
from pathlib import Path
import zipfile
import numpy as np
from PIL import Image

from .extraction import extract_map_graph, propagate_territory_map
from .models import (
    AttributeDef,
    BorderEdge,
    ExtractionSettings,
    Province,
    WorldMapProject,
)

FORMAT_NAME = "worldpainter-map"
FORMAT_VERSION = 1


def import_background_png(path: str | Path) -> np.ndarray:
    """Wczytuje plik PNG (lub obraz rastrowy) jako tablicę RGBA uint8 (H, W, 4)."""
    with Image.open(path) as img:
        rgba = img.convert("RGBA")
        return np.ascontiguousarray(np.asarray(rgba, dtype=np.uint8))


def _encode_png_bytes(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _deterministic_province_palette(max_id: int) -> np.ndarray:
    """Generuje deterministyczną paletę RGB dla ID 0..max_id do podglądu PNG."""
    lut = np.zeros((max_id + 1, 3), dtype=np.uint8)
    for pid in range(1, max_id + 1):
        # Złoty kąt w przestrzeni HSV-podobnej dla dobrego kontrastu sąsiadów
        hue = (pid * 137.508) % 360.0
        sat = 0.62 if (pid % 2 == 0) else 0.78
        val = 0.86 if (pid % 3 != 0) else 0.72
        c = val * sat
        x = c * (1.0 - abs((hue / 60.0) % 2.0 - 1.0))
        m = val - c
        if hue < 60:
            r, g, b = c, x, 0.0
        elif hue < 120:
            r, g, b = x, c, 0.0
        elif hue < 180:
            r, g, b = 0.0, c, x
        elif hue < 240:
            r, g, b = 0.0, x, c
        elif hue < 300:
            r, g, b = x, 0.0, c
        else:
            r, g, b = c, 0.0, x
        lut[pid] = [
            int(round((r + m) * 255)),
            int(round((g + m) * 255)),
            int(round((b + m) * 255)),
        ]
    return lut


def build_preview_colored_image(project: WorldMapProject) -> Image.Image:
    """Tworzy kolorowy podgląd prowincji z czarnymi granicami i przyciemnioną pustką."""
    h, w = project.height, project.width
    rgb = np.zeros((h, w, 3), dtype=np.uint8)
    outline = project.outline_mask
    rgb[~outline] = np.array([18, 24, 34], dtype=np.uint8)

    if project.label_map is not None and project.provinces:
        max_id = max(int(project.label_map.max()), max(project.provinces.keys()))
        lut = _deterministic_province_palette(max_id)
        prov_mask = project.label_map > 0
        rgb[prov_mask] = lut[project.label_map[prov_mask]]
    else:
        white = outline & (project.border_mask == 1)
        rgb[white] = np.array([235, 235, 235], dtype=np.uint8)

    return Image.fromarray(rgb, mode="RGB")


def save_project_zip(project: WorldMapProject, zip_path: str | Path) -> None:
    """Zapisuje pełny projekt mapy do paczki .zip (map.json + obrazy PNG)."""
    if project.drawing_dirty and np.any(project.outline_mask & (project.border_mask == 1)):
        extract_map_graph(project, preserve_existing=True)

    path = Path(zip_path)
    path.parent.mkdir(parents=True, exist_ok=True)

    # 1. outline_mask.png: 0=poza mapą, 255=aktywne wnętrze, 128=linia konturu
    outline_gray = np.zeros((project.height, project.width), dtype=np.uint8)
    outline_gray[project.stage1_canvas == 1] = 255
    outline_gray[project.stage1_canvas == 2] = 128
    outline_png = _encode_png_bytes(Image.fromarray(outline_gray, mode="L"))

    # 2. borders_bw.png (czarno-biały rysunek wewnątrz obrysu) oraz border_layer_raw.png
    bw_gray = np.where(project.outline_mask & (project.border_mask == 1), 255, 0).astype(np.uint8)
    borders_bw_png = _encode_png_bytes(Image.fromarray(bw_gray, mode="L"))

    raw_gray = np.where(project.border_mask == 1, 255, 0).astype(np.uint8)
    border_raw_png = _encode_png_bytes(Image.fromarray(raw_gray, mode="L"))

    # 3. province_ids.png (24-bit RGB)
    id_rgb = np.zeros((project.height, project.width, 3), dtype=np.uint8)
    if project.label_map is not None:
        lmap = project.label_map
        id_rgb[:, :, 0] = ((lmap >> 16) & 255).astype(np.uint8)
        id_rgb[:, :, 1] = ((lmap >> 8) & 255).astype(np.uint8)
        id_rgb[:, :, 2] = (lmap & 255).astype(np.uint8)
    province_ids_png = _encode_png_bytes(Image.fromarray(id_rgb, mode="RGB"))

    # 4. preview_colored.png
    preview_png = _encode_png_bytes(build_preview_colored_image(project))

    # 5. map.json
    sorted_provinces = [project.provinces[k].to_dict() for k in sorted(project.provinces.keys())]
    sorted_edges = [
        project.edges[k].to_dict()
        for k in sorted(project.edges.keys(), key=lambda ek: (project.edges[ek].source, project.edges[ek].target))
    ]
    payload = {
        "format": FORMAT_NAME,
        "version": FORMAT_VERSION,
        "canvas": {
            "width": int(project.width),
            "height": int(project.height),
            "has_background": project.background_rgba is not None,
        },
        "extraction_settings": project.extraction_settings.to_dict(),
        "attribute_definitions": {
            "provinces": [d.to_dict() for d in project.province_attribute_defs],
            "edges": [d.to_dict() for d in project.edge_attribute_defs],
        },
        "provinces": sorted_provinces,
        "edges": sorted_edges,
    }
    json_bytes = json.dumps(payload, indent=2, ensure_ascii=False).encode("utf-8")

    with zipfile.ZipFile(path, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("map.json", json_bytes)
        zf.writestr("outline_mask.png", outline_png)
        zf.writestr("borders_bw.png", borders_bw_png)
        zf.writestr("border_layer_raw.png", border_raw_png)
        zf.writestr("province_ids.png", province_ids_png)
        zf.writestr("preview_colored.png", preview_png)
        if project.background_rgba is not None:
            bg_img = Image.fromarray(project.background_rgba, mode="RGBA")
            zf.writestr("background.png", _encode_png_bytes(bg_img))


def load_project_zip(zip_path: str | Path) -> WorldMapProject:
    """Wczytuje paczkę mapy (.zip) do pełnej dalszej edycji."""
    path = Path(zip_path)
    with zipfile.ZipFile(path, mode="r") as zf:
        names = set(zf.namelist())
        if "map.json" not in names:
            raise ValueError("Wybrany plik .zip nie zawiera pliku map.json.")

        data = json.loads(zf.read("map.json").decode("utf-8"))
        if data.get("format") != FORMAT_NAME:
            raise ValueError("Nieobsługiwany format pliku map.json.")

        canvas_info = data["canvas"]
        width = int(canvas_info["width"])
        height = int(canvas_info["height"])

        # Odczyt outline_mask.png
        if "outline_mask.png" in names:
            with Image.open(io.BytesIO(zf.read("outline_mask.png"))) as im:
                om_arr = np.asarray(im.convert("L"), dtype=np.uint8)
            stage1 = np.zeros((height, width), dtype=np.uint8)
            stage1[om_arr >= 200] = 1
            stage1[(om_arr >= 64) & (om_arr < 200)] = 2
        else:
            stage1 = np.ones((height, width), dtype=np.uint8)

        # Odczyt warstwy granic
        if "border_layer_raw.png" in names:
            with Image.open(io.BytesIO(zf.read("border_layer_raw.png"))) as im:
                bm_arr = np.asarray(im.convert("L"), dtype=np.uint8)
            border_mask = (bm_arr >= 128).astype(np.uint8)
        elif "borders_bw.png" in names:
            with Image.open(io.BytesIO(zf.read("borders_bw.png"))) as im:
                bm_arr = np.asarray(im.convert("L"), dtype=np.uint8)
            border_mask = np.where(stage1 == 1, (bm_arr >= 128).astype(np.uint8), 1).astype(np.uint8)
        else:
            border_mask = np.ones((height, width), dtype=np.uint8)

        # Odczyt province_ids.png
        if "province_ids.png" in names:
            with Image.open(io.BytesIO(zf.read("province_ids.png"))) as im:
                id_rgb = np.asarray(im.convert("RGB"), dtype=np.int32)
            label_map = (id_rgb[:, :, 0] << 16) | (id_rgb[:, :, 1] << 8) | id_rgb[:, :, 2]
        else:
            label_map = np.zeros((height, width), dtype=np.int32)

        # Opcjonalne tło PNG
        background_rgba = None
        if "background.png" in names:
            with Image.open(io.BytesIO(zf.read("background.png"))) as im:
                background_rgba = np.ascontiguousarray(np.asarray(im.convert("RGBA"), dtype=np.uint8))

        settings = ExtractionSettings.from_dict(data.get("extraction_settings"))
        attr_defs = data.get("attribute_definitions", {})
        prov_defs = [AttributeDef.from_dict(d) for d in attr_defs.get("provinces", [])]
        edge_defs = [AttributeDef.from_dict(d) for d in attr_defs.get("edges", [])]

        provinces = {
            int(p["id"]): Province.from_dict(p)
            for p in data.get("provinces", [])
        }
        edges = {
            str(e["id"]): BorderEdge.from_dict(e)
            for e in data.get("edges", [])
        }

        territory_map = propagate_territory_map(
            label_map,
            stage1 == 1,
            settings.max_border_thickness_px,
        )

        return WorldMapProject(
            width=width,
            height=height,
            stage1_canvas=stage1,
            border_mask=border_mask,
            background_rgba=background_rgba,
            extraction_settings=settings,
            province_attribute_defs=prov_defs,
            edge_attribute_defs=edge_defs,
            provinces=provinces,
            edges=edges,
            label_map=label_map,
            territory_map=territory_map,
            drawing_dirty=False,
        )
