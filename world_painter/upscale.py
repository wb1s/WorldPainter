"""Upscaling i zmiana rozdzielczości mapy z zachowaniem ID prowincji, sąsiedztwa i atrybutów."""

from __future__ import annotations

import math
from typing import Literal, Optional
import numpy as np
from PIL import Image
from scipy import ndimage

from .extraction import extract_map_graph
from .models import (
    AttributeDef,
    BorderEdge,
    ExtractionSettings,
    Province,
    WorldMapProject,
)

UpscaleMode = Literal["smooth", "nearest"]


def _make_disk_structure(radius: int) -> np.ndarray:
    r = max(1, int(radius))
    ys, xs = np.mgrid[-r : r + 1, -r : r + 1]
    return (xs * xs + ys * ys) <= (r * r + 0.25)


def _clone_project(project: WorldMapProject) -> WorldMapProject:
    return WorldMapProject(
        width=project.width,
        height=project.height,
        stage1_canvas=project.stage1_canvas.copy(),
        border_mask=project.border_mask.copy(),
        background_rgba=project.background_rgba.copy() if project.background_rgba is not None else None,
        extraction_settings=ExtractionSettings.from_dict(project.extraction_settings.to_dict()),
        province_attribute_defs=[AttributeDef.from_dict(d.to_dict()) for d in project.province_attribute_defs],
        edge_attribute_defs=[AttributeDef.from_dict(d.to_dict()) for d in project.edge_attribute_defs],
        provinces={pid: Province.from_dict(p.to_dict()) for pid, p in project.provinces.items()},
        edges={eid: BorderEdge.from_dict(e.to_dict()) for eid, e in project.edges.items()},
        label_map=project.label_map.copy() if project.label_map is not None else None,
        territory_map=project.territory_map.copy() if project.territory_map is not None else None,
        drawing_dirty=project.drawing_dirty,
    )


def _nearest_index_map(old_h: int, old_w: int, new_h: int, new_w: int) -> tuple[np.ndarray, np.ndarray]:
    y_idx = (np.arange(new_h, dtype=np.int64) * old_h) // new_h
    x_idx = (np.arange(new_w, dtype=np.int64) * old_w) // new_w
    return y_idx, x_idx


def _scale_background(
    background_rgba: Optional[np.ndarray],
    target_width: int,
    target_height: int,
) -> Optional[np.ndarray]:
    if background_rgba is None:
        return None
    img = Image.fromarray(background_rgba, mode="RGBA").resize(
        (target_width, target_height),
        Image.Resampling.BILINEAR,
    )
    return np.ascontiguousarray(np.asarray(img, dtype=np.uint8))


def upscale_project(
    project: WorldMapProject,
    target_width: int,
    target_height: int,
    mode: UpscaleMode = "smooth",
    border_thickness_px: int = 2,
) -> WorldMapProject:
    """
    Zmienia rozdzielczość projektu mapy do (target_width, target_height).

    Tryby:
      - "smooth": Per-Label Bicubic Argmax Upscaling — wygładza krawędzie prowincji i obrysu
        bez schodków, generuje czyste binarne granice o zadanej grubości i zachowuje wszystkie
        ID, sąsiadów oraz atrybuty prowincji i krawędzi.
      - "nearest": dokładne pikselowe powielenie pikseli (bez wygładzania).
    """
    tw = int(target_width)
    th = int(target_height)
    thickness = int(border_thickness_px)

    if tw < 16 or th < 16:
        raise ValueError("Docelowa rozdzielczość musi wynosić co najmniej 16×16 px.")
    if thickness < 1:
        raise ValueError("Grubość granic musi wynosić co najmniej 1 px.")
    if mode not in ("smooth", "nearest"):
        raise ValueError(f"Nieznany tryb skalowania: {mode}")

    if tw == project.width and th == project.height:
        return _clone_project(project)

    old_h, old_w = project.height, project.width
    src = _clone_project(project) if project.drawing_dirty else project

    has_white_in_outline = bool(np.any((src.stage1_canvas == 1) & (src.border_mask == 1)))
    if src.provinces and src.drawing_dirty and has_white_in_outline:
        extract_map_graph(src, preserve_existing=True)

    new_bg = _scale_background(src.background_rgba, tw, th)
    new_prov_defs = [AttributeDef.from_dict(d.to_dict()) for d in src.province_attribute_defs]
    new_edge_defs = [AttributeDef.from_dict(d.to_dict()) for d in src.edge_attribute_defs]
    new_settings = ExtractionSettings.from_dict(src.extraction_settings.to_dict())
    sx = tw / old_w
    sy = th / old_h

    if mode == "nearest":
        y_idx, x_idx = _nearest_index_map(old_h, old_w, th, tw)
        new_stage1 = np.ascontiguousarray(src.stage1_canvas[y_idx[:, None], x_idx[None, :]], dtype=np.uint8)
        new_border = np.ascontiguousarray(src.border_mask[y_idx[:, None], x_idx[None, :]], dtype=np.uint8)

        if src.provinces and src.label_map is not None:
            new_label_map = np.ascontiguousarray(
                src.label_map[y_idx[:, None], x_idx[None, :]], dtype=np.int32
            )
            new_settings.max_border_thickness_px = max(
                new_settings.max_border_thickness_px,
                int(math.ceil(new_settings.max_border_thickness_px * max(sx, sy))),
            )
            new_settings.min_province_area_px = max(1, new_settings.min_province_area_px)

            new_proj = WorldMapProject(
                width=tw,
                height=th,
                stage1_canvas=new_stage1,
                border_mask=new_border,
                background_rgba=new_bg,
                extraction_settings=new_settings,
                province_attribute_defs=new_prov_defs,
                edge_attribute_defs=new_edge_defs,
                provinces={pid: Province.from_dict(p.to_dict()) for pid, p in src.provinces.items()},
                edges={eid: BorderEdge.from_dict(e.to_dict()) for eid, e in src.edges.items()},
                label_map=new_label_map,
                territory_map=None,
                drawing_dirty=True,
            )
            extract_map_graph(new_proj, preserve_existing=True)
            return new_proj

        return WorldMapProject(
            width=tw,
            height=th,
            stage1_canvas=new_stage1,
            border_mask=new_border,
            background_rgba=new_bg,
            extraction_settings=new_settings,
            province_attribute_defs=new_prov_defs,
            edge_attribute_defs=new_edge_defs,
            drawing_dirty=True,
        )

    # Tryb "smooth"
    if src.provinces and src.territory_map is not None:
        terr = src.territory_map
        new_territory = np.full((th, tw), -1, dtype=np.int32)
        best_score = np.zeros((th, tw), dtype=np.uint8)

        if np.any(terr == -1):
            void_u8 = np.where(terr == -1, 255, 0).astype(np.uint8)
            void_img = Image.fromarray(void_u8, mode="L").resize((tw, th), Image.Resampling.BICUBIC)
            best_score[:, :] = np.asarray(void_img, dtype=np.uint8)

        pos_terr = np.where(terr > 0, terr, 0)
        slices = ndimage.find_objects(pos_terr)

        for pid, sl in enumerate(slices, start=1):
            if sl is None:
                continue
            sy0 = max(0, sl[0].start - 2)
            sy1 = min(old_h, sl[0].stop + 2)
            sx0 = max(0, sl[1].start - 2)
            sx1 = min(old_w, sl[1].stop + 2)

            ny0 = int(math.floor(sy0 * th / old_h))
            ny1 = min(th, int(math.ceil(sy1 * th / old_h)))
            nx0 = int(math.floor(sx0 * tw / old_w))
            nx1 = min(tw, int(math.ceil(sx1 * tw / old_w)))
            if ny1 <= ny0 or nx1 <= nx0:
                continue

            sub = np.where(terr[sy0:sy1, sx0:sx1] == pid, 255, 0).astype(np.uint8)
            score_img = Image.fromarray(sub, mode="L").resize(
                (nx1 - nx0, ny1 - ny0),
                Image.Resampling.BICUBIC,
            )
            score = np.asarray(score_img, dtype=np.uint8)

            dst_score = best_score[ny0:ny1, nx0:nx1]
            win = score > dst_score
            if np.any(win):
                dst_score[win] = score[win]
                new_territory[ny0:ny1, nx0:nx1][win] = pid

        new_outline = new_territory > 0
        new_stage1 = new_outline.astype(np.uint8)

        seam = np.zeros((th, tw), dtype=bool)
        if tw > 1:
            hs = (
                (new_territory[:, :-1] > 0)
                & (new_territory[:, 1:] > 0)
                & (new_territory[:, :-1] != new_territory[:, 1:])
            )
            seam[:, :-1] |= hs
            if thickness >= 2:
                seam[:, 1:] |= hs
        if th > 1:
            vs = (
                (new_territory[:-1, :] > 0)
                & (new_territory[1:, :] > 0)
                & (new_territory[:-1, :] != new_territory[1:, :])
            )
            seam[:-1, :] |= vs
            if thickness >= 2:
                seam[1:, :] |= vs

        if thickness > 2:
            struct = _make_disk_structure((thickness - 1) // 2)
            seam = ndimage.binary_dilation(seam, structure=struct) & new_outline

        # Zabezpieczenie mikroprowincji: żadna prowincja obecna w new_territory nie może zniknąć pod granicą
        pos_new = np.where(new_outline, new_territory, 0)
        new_slices = ndimage.find_objects(pos_new)
        for pid, sl in enumerate(new_slices, start=1):
            if sl is None:
                continue
            sub_t = new_territory[sl] == pid
            sub_s = seam[sl]
            if np.any(sub_t) and not np.any(sub_t & (~sub_s)):
                pys, pxs = np.nonzero(sub_t)
                mid = pys.size // 2
                sub_s[pys[mid], pxs[mid]] = False

        new_border = np.where(new_outline & seam, 0, 1).astype(np.uint8)
        new_label_map = np.where(new_outline & (new_border == 1), new_territory, 0).astype(np.int32)
        new_settings.max_border_thickness_px = max(
            new_settings.max_border_thickness_px,
            thickness * 2 + 12,
        )

        new_proj = WorldMapProject(
            width=tw,
            height=th,
            stage1_canvas=new_stage1,
            border_mask=new_border,
            background_rgba=new_bg,
            extraction_settings=new_settings,
            province_attribute_defs=new_prov_defs,
            edge_attribute_defs=new_edge_defs,
            provinces={pid: Province.from_dict(p.to_dict()) for pid, p in src.provinces.items()},
            edges={eid: BorderEdge.from_dict(e.to_dict()) for eid, e in src.edges.items()},
            label_map=new_label_map,
            territory_map=None,
            drawing_dirty=True,
        )
        extract_map_graph(new_proj, preserve_existing=True)
        return new_proj

    # Brak prowincji (np. sam obrys w Etapie 1)
    y_idx, x_idx = _nearest_index_map(old_h, old_w, th, tw)
    if np.any(src.stage1_canvas == 1):
        out_u8 = np.where(src.stage1_canvas == 1, 255, 0).astype(np.uint8)
        out_img = Image.fromarray(out_u8, mode="L").resize((tw, th), Image.Resampling.BICUBIC)
        new_stage1 = (np.asarray(out_img, dtype=np.uint8) >= 128).astype(np.uint8)
    elif np.any(src.stage1_canvas == 2):
        new_stage1 = np.ascontiguousarray(src.stage1_canvas[y_idx[:, None], x_idx[None, :]], dtype=np.uint8)
    else:
        new_stage1 = np.zeros((th, tw), dtype=np.uint8)

    new_border = np.ascontiguousarray(src.border_mask[y_idx[:, None], x_idx[None, :]], dtype=np.uint8)

    return WorldMapProject(
        width=tw,
        height=th,
        stage1_canvas=new_stage1,
        border_mask=new_border,
        background_rgba=new_bg,
        extraction_settings=new_settings,
        province_attribute_defs=new_prov_defs,
        edge_attribute_defs=new_edge_defs,
        drawing_dirty=True,
    )
