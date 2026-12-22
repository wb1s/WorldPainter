"""Automatyczne wydzielanie prowincji, konturów, pozycji i grafu sąsiedztwa."""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Iterable, Optional
import numpy as np
from scipy import ndimage

from .models import BorderEdge, Province, WorldMapProject

_STRUCT4 = np.array([[0, 1, 0], [1, 1, 1], [0, 1, 0]], dtype=np.int32)


@dataclass
class ExtractionSummary:
    """Podsumowanie wyniku wydzielania prowincji i granic."""

    province_count: int
    edge_count: int
    filtered_noise_regions: int
    preserved_province_ids: int


def _signed_area(pts: list[tuple[float, float]]) -> float:
    """Pole ze znakiem w układzie y-w-dół (CW daje wartość dodatnią)."""
    if len(pts) < 3:
        return 0.0
    s = 0.0
    n = len(pts)
    for i in range(n):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % n]
        s += x1 * y2 - x2 * y1
    return 0.5 * s


def _perp_dist(pt: tuple[float, float], a: tuple[float, float], b: tuple[float, float]) -> float:
    ax, ay = a
    bx, by = b
    px, py = pt
    dx = bx - ax
    dy = by - ay
    denom = math.hypot(dx, dy)
    if denom == 0.0:
        return math.hypot(px - ax, py - ay)
    return abs(dy * px - dx * py + bx * ay - by * ax) / denom


def _rdp_open(pts: list[tuple[float, float]], epsilon: float) -> list[tuple[float, float]]:
    if len(pts) <= 2 or epsilon <= 0.0:
        return list(pts)
    # Iteracyjna implementacja RDP, aby uniknąć limitu rekurencji dla bardzo długich konturów
    keep = np.zeros(len(pts), dtype=bool)
    keep[0] = True
    keep[-1] = True
    stack = [(0, len(pts) - 1)]
    while stack:
        start, end = stack.pop()
        if end - start <= 1:
            continue
        a = pts[start]
        b = pts[end]
        max_d = -1.0
        max_i = -1
        for i in range(start + 1, end):
            d = _perp_dist(pts[i], a, b)
            if d > max_d:
                max_d = d
                max_i = i
        if max_d > epsilon and max_i != -1:
            keep[max_i] = True
            stack.append((start, max_i))
            stack.append((max_i, end))
    return [p for p, k in zip(pts, keep) if k]


def _rdp_closed(pts: list[tuple[float, float]], epsilon: float) -> list[tuple[float, float]]:
    if len(pts) <= 4 or epsilon <= 0.0:
        return list(pts)
    # Wybierz najbardziej oddalony punkt od punktu 0 jako punkt podziału pętli
    p0 = pts[0]
    split_idx = max(range(1, len(pts)), key=lambda i: (pts[i][0] - p0[0]) ** 2 + (pts[i][1] - p0[1]) ** 2)
    first_half = _rdp_open(pts[: split_idx + 1], epsilon)
    second_half = _rdp_open(pts[split_idx:] + [pts[0]], epsilon)
    merged = first_half[:-1] + second_half[:-1]
    if len(merged) < 4:
        return list(pts)
    return merged


def _merge_collinear_closed(pts: list[tuple[float, float]]) -> list[tuple[float, float]]:
    if len(pts) <= 3:
        return list(pts)
    res: list[tuple[float, float]] = []
    n = len(pts)
    for i in range(n):
        p_prev = pts[(i - 1) % n]
        p_curr = pts[i]
        p_next = pts[(i + 1) % n]
        dx1, dy1 = p_curr[0] - p_prev[0], p_curr[1] - p_prev[1]
        dx2, dy2 = p_next[0] - p_curr[0], p_next[1] - p_curr[1]
        if dx1 * dy2 - dy1 * dx2 != 0:
            res.append(p_curr)
    return res if len(res) >= 3 else list(pts)


def _merge_collinear_open(pts: list[tuple[float, float]]) -> list[tuple[float, float]]:
    if len(pts) <= 2:
        return list(pts)
    res = [pts[0]]
    for i in range(1, len(pts) - 1):
        p_prev = res[-1]
        p_curr = pts[i]
        p_next = pts[i + 1]
        dx1, dy1 = p_curr[0] - p_prev[0], p_curr[1] - p_prev[1]
        dx2, dy2 = p_next[0] - p_curr[0], p_next[1] - p_curr[1]
        if dx1 * dy2 - dy1 * dx2 != 0:
            res.append(p_curr)
    res.append(pts[-1])
    return res


def _extract_contours_from_submask(
    sub_mask: np.ndarray,
    offset_x: int,
    offset_y: int,
    simplify_epsilon: float,
) -> tuple[list[tuple[float, float]], list[list[tuple[float, float]]]]:
    """
    Wyznacza zewnętrzny kontur (CW w y-down) oraz ewentualne otwory (CCW)
    na podstawie odsłoniętych krawędzi jednostkowych siatki pikseli.
    """
    bh, bw = sub_mask.shape
    padded = np.pad(sub_mask, 1, mode="constant", constant_values=False)

    # Krawędzie skierowane: wnętrze prowincji zawsze po prawej stronie wektora
    # Kierunki: 0=E (+1,0), 1=S (0,+1), 2=W (-1,0), 3=N (0,-1)
    outgoing: dict[tuple[int, int], list[tuple[int, tuple[int, int]]]] = {}

    def add_edge(u: tuple[int, int], d: int, v: tuple[int, int]) -> None:
        lst = outgoing.get(u)
        if lst is None:
            outgoing[u] = [(d, v)]
        else:
            lst.append((d, v))

    # Górne krawędzie: piksel True, powyżej False -> (x, y) -> (x+1, y), dir=0
    top_ys, top_xs = np.nonzero(padded[1 : bh + 1, 1 : bw + 1] & ~padded[0:bh, 1 : bw + 1])
    for y, x in zip(top_ys.tolist(), top_xs.tolist()):
        add_edge((x, y), 0, (x + 1, y))

    # Prawe krawędzie: piksel True, z prawej False -> (x+1, y) -> (x+1, y+1), dir=1
    right_ys, right_xs = np.nonzero(padded[1 : bh + 1, 1 : bw + 1] & ~padded[1 : bh + 1, 2 : bw + 2])
    for y, x in zip(right_ys.tolist(), right_xs.tolist()):
        add_edge((x + 1, y), 1, (x + 1, y + 1))

    # Dolne krawędzie: piksel True, poniżej False -> (x+1, y+1) -> (x, y+1), dir=2
    bot_ys, bot_xs = np.nonzero(padded[1 : bh + 1, 1 : bw + 1] & ~padded[2 : bh + 2, 1 : bw + 1])
    for y, x in zip(bot_ys.tolist(), bot_xs.tolist()):
        add_edge((x + 1, y + 1), 2, (x, y + 1))

    # Lewe krawędzie: piksel True, z lewej False -> (x, y+1) -> (x, y), dir=3
    left_ys, left_xs = np.nonzero(padded[1 : bh + 1, 1 : bw + 1] & ~padded[1 : bh + 1, 0:bw])
    for y, x in zip(left_ys.tolist(), left_xs.tolist()):
        add_edge((x, y + 1), 3, (x, y))

    loops: list[list[tuple[float, float]]] = []
    while outgoing:
        start_v = next(iter(outgoing))
        first_d, next_v = outgoing[start_v].pop(0)
        if not outgoing[start_v]:
            del outgoing[start_v]

        loop: list[tuple[int, int]] = [start_v]
        curr_v = next_v
        curr_dir = first_d

        while curr_v != start_v:
            loop.append(curr_v)
            candidates = outgoing.get(curr_v)
            if not candidates:
                break
            if len(candidates) == 1:
                chosen_idx = 0
            else:
                # Styk narożnikowy: priorytet skrętu w prawo (dir+1), prosto (dir), w lewo (dir+3)
                pref = [(curr_dir + 1) % 4, curr_dir, (curr_dir + 3) % 4, (curr_dir + 2) % 4]
                chosen_idx = 0
                best_rank = 99
                for idx, (cd, _) in enumerate(candidates):
                    rank = pref.index(cd)
                    if rank < best_rank:
                        best_rank = rank
                        chosen_idx = idx
            next_d, nxt = candidates.pop(chosen_idx)
            if not candidates:
                del outgoing[curr_v]
            curr_dir = next_d
            curr_v = nxt

        f_loop = [(float(px + offset_x), float(py + offset_y)) for px, py in loop]
        f_loop = _merge_collinear_closed(f_loop)
        if simplify_epsilon > 0.0 and len(f_loop) > 6:
            f_loop = _rdp_closed(f_loop, simplify_epsilon)
        loops.append(f_loop)

    if not loops:
        return [], []

    areas = [_signed_area(lp) for lp in loops]
    # Zewnętrzny kontur ma największe dodatnie pole (orientacja CW w układzie ekranowym)
    outer_idx = max(range(len(loops)), key=lambda i: areas[i])
    outer = loops[outer_idx]
    holes = [lp for i, lp in enumerate(loops) if i != outer_idx and areas[i] < 0.0]
    return outer, holes


def propagate_territory_map(
    label_map: np.ndarray,
    outline_mask: np.ndarray,
    max_border_thickness_px: int,
) -> np.ndarray:
    """
    Propaguje etykiety prowincji (oraz pustkę VOID=-1 poza obrysem) na czarne piksele granic
    rzadkim (sparse-frontier) BFS-em o zasięgu zależnym od maksymalnej grubości granicy.
    """
    territory = label_map.astype(np.int32, copy=True)
    territory[~outline_mask] = -1  # VOID poza obrysem

    ys, xs = np.nonzero(territory == 0)
    if ys.size == 0:
        return territory

    max_steps = max(1, (int(max_border_thickness_px) + 1) // 2)
    h, w = territory.shape
    cardinal = ((-1, 0), (1, 0), (0, -1), (0, 1))
    all_dirs = ((-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (-1, 1), (1, -1), (1, 1))

    for step in range(max_steps):
        if ys.size == 0:
            break

        offsets = all_dirs if (step % 2 == 1 and h > 1 and w > 1) else cardinal
        claimed = np.zeros(ys.size, dtype=np.int32)

        for dy, dx in offsets:
            rem = claimed == 0
            if not np.any(rem):
                break
            ny = ys[rem] + dy
            nx = xs[rem] + dx
            inb = (ny >= 0) & (ny < h) & (nx >= 0) & (nx < w)
            if not np.any(inb):
                continue
            cand = territory[ny[inb], nx[inb]]
            hit_local = cand != 0
            if np.any(hit_local):
                rem_idx = np.flatnonzero(rem)[inb][hit_local]
                claimed[rem_idx] = cand[hit_local]

        hit = claimed != 0
        if not np.any(hit):
            break

        territory[ys[hit], xs[hit]] = claimed[hit]
        keep = ~hit
        ys = ys[keep]
        xs = xs[keep]

    return territory


def _chain_unit_segments(
    segments: list[tuple[tuple[int, int], tuple[int, int]]],
    simplify_epsilon: float = 0.5,
) -> list[list[tuple[float, float]]]:
    """Łączy jednostkowe odcinki siatki granicznej w ciągłe łamane."""
    if not segments:
        return []

    adj: dict[tuple[int, int], list[tuple[int, int]]] = {}
    remaining: set[tuple[tuple[int, int], tuple[int, int]]] = set()

    for a, b in segments:
        edge = (a, b) if a < b else (b, a)
        if edge in remaining:
            continue
        remaining.add(edge)
        adj.setdefault(a, []).append(b)
        adj.setdefault(b, []).append(a)

    polylines: list[list[tuple[float, float]]] = []

    def pop_unused_neighbor(node: tuple[int, int]) -> Optional[tuple[int, int]]:
        nbrs = adj.get(node)
        if not nbrs:
            return None
        while nbrs:
            cand = nbrs.pop()
            ek = (node, cand) if node < cand else (cand, node)
            if ek in remaining:
                remaining.remove(ek)
                return cand
        return None

    # Najpierw zaczynamy od końcówek (stopień != 2), żeby uzyskać jak najdłuższe otwarte łańcuchy
    odd_or_branch = [v for v, nbrs in adj.items() if len(nbrs) != 2]
    for start in odd_or_branch:
        while True:
            nxt = pop_unused_neighbor(start)
            if nxt is None:
                break
            chain = [start, nxt]
            curr = nxt
            while True:
                # Nie kontynuuj przez rozgałęzienie jeśli trafimy na węzeł stopnia != 2 (z wyjątkiem prostego przejścia)
                step_next = pop_unused_neighbor(curr)
                if step_next is None:
                    break
                chain.append(step_next)
                curr = step_next
            polylines.append(_finalize_polyline(chain, simplify_epsilon))

    # Pozostałe zamknięte pętle (wierzchołki wyłącznie stopnia 2)
    while remaining:
        a, b = next(iter(remaining))
        remaining.remove((a, b))
        chain = [a, b]
        curr = b
        while True:
            nxt = pop_unused_neighbor(curr)
            if nxt is None:
                break
            chain.append(nxt)
            curr = nxt
            if curr == a:
                break
        polylines.append(_finalize_polyline(chain, simplify_epsilon))

    return polylines


def _finalize_polyline(
    chain: list[tuple[int, int]],
    simplify_epsilon: float,
) -> list[tuple[float, float]]:
    f_pts = [(float(x), float(y)) for x, y in chain]
    f_pts = _merge_collinear_open(f_pts)
    if simplify_epsilon > 0.0 and len(f_pts) > 4:
        f_pts = _rdp_open(f_pts, simplify_epsilon)
    return f_pts


def _polyline_length(pts: list[tuple[float, float]]) -> float:
    total = 0.0
    for i in range(len(pts) - 1):
        total += math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1])
    return total


def _polyline_midpoint(pts: list[tuple[float, float]]) -> tuple[float, float]:
    if not pts:
        return (0.0, 0.0)
    if len(pts) == 1:
        return pts[0]
    total = _polyline_length(pts)
    if total == 0.0:
        return pts[0]
    half = total * 0.5
    acc = 0.0
    for i in range(len(pts) - 1):
        x0, y0 = pts[i]
        x1, y1 = pts[i + 1]
        seg = math.hypot(x1 - x0, y1 - y0)
        if acc + seg >= half and seg > 0.0:
            t = (half - acc) / seg
            return (x0 + t * (x1 - x0), y0 + t * (y1 - y0))
        acc += seg
    return pts[-1]


def extract_map_graph(
    project: WorldMapProject,
    preserve_existing: bool = True,
) -> ExtractionSummary:
    """
    Wydziela wszystkie prowincje (białe spójne 4-sąsiednio obszary wewnątrz obrysu),
    ich pozycje, kontury, sąsiadów oraz krawędzie granic z zachowaniem istniejących atrybutów.
    """
    outline = project.outline_mask
    white = outline & (project.border_mask == 1)
    h, w = project.height, project.width

    if not np.any(white):
        project.provinces = {}
        project.edges = {}
        project.label_map = np.zeros((h, w), dtype=np.int32)
        project.territory_map = np.where(outline, 0, -1).astype(np.int32)
        project.drawing_dirty = False
        return ExtractionSummary(0, 0, 0, 0)

    raw_labels, num_raw = ndimage.label(white, structure=_STRUCT4)
    counts = np.bincount(raw_labels.ravel())
    min_area = max(1, int(project.extraction_settings.min_province_area_px))

    # Przemapuj na tymczasowe ID 1..M odfiltrowując drobny szum
    remap = np.zeros(num_raw + 1, dtype=np.int32)
    next_tmp = 1
    filtered_noise = 0
    for raw_id in range(1, num_raw + 1):
        if counts[raw_id] >= min_area:
            remap[raw_id] = next_tmp
            next_tmp += 1
        else:
            filtered_noise += 1
    tmp_count = next_tmp - 1
    tmp_labels = remap[raw_labels]

    if tmp_count == 0:
        project.provinces = {}
        project.edges = {}
        project.label_map = np.zeros((h, w), dtype=np.int32)
        project.territory_map = np.where(outline, 0, -1).astype(np.int32)
        project.drawing_dirty = False
        return ExtractionSummary(0, 0, filtered_noise, 0)

    # Dopasowanie do poprzednich prowincji w celu zachowania ID i atrybutów
    old_provinces = project.provinces if preserve_existing else {}
    old_edges = project.edges if preserve_existing else {}
    old_label_map = project.label_map if preserve_existing else None

    tmp_to_final = np.zeros(tmp_count + 1, dtype=np.int32)
    preserved_attrs: dict[int, dict] = {}
    preserved_count = 0

    if (
        preserve_existing
        and old_label_map is not None
        and old_label_map.shape == (h, w)
        and len(old_provinces) > 0
    ):
        both_pos = (old_label_map > 0) & (tmp_labels > 0)
        if np.any(both_pos):
            old_vals = old_label_map[both_pos].astype(np.int64)
            new_vals = tmp_labels[both_pos].astype(np.int64)
            stride = np.int64(tmp_count + 1)
            encoded = old_vals * stride + new_vals
            uniq, ov_counts = np.unique(encoded, return_counts=True)

            old_areas = np.bincount(old_label_map.ravel())
            new_areas = np.bincount(tmp_labels.ravel())

            candidates: list[tuple[int, int, int]] = []
            for code, ov in zip(uniq.tolist(), ov_counts.tolist()):
                oid = int(code // stride)
                nid = int(code % stride)
                if oid not in old_provinces:
                    continue
                denom = min(int(old_areas[oid]), int(new_areas[nid]))
                if denom > 0 and (ov / denom) >= 0.35:
                    candidates.append((ov, oid, nid))

            candidates.sort(key=lambda t: t[0], reverse=True)
            used_old: set[int] = set()
            used_new: set[int] = set()
            for _, oid, nid in candidates:
                if oid in used_old or nid in used_new:
                    continue
                used_old.add(oid)
                used_new.add(nid)
                tmp_to_final[nid] = oid
                preserved_attrs[oid] = dict(old_provinces[oid].attributes)
                preserved_count += 1

    next_free_id = (max(preserved_attrs.keys()) + 1) if preserved_attrs else 1
    for nid in range(1, tmp_count + 1):
        if tmp_to_final[nid] == 0:
            tmp_to_final[nid] = next_free_id
            next_free_id += 1

    label_map = tmp_to_final[tmp_labels]

    # Domyślne atrybuty dla nowych prowincji
    default_prov_attrs = {
        d.key: d.default_value
        for d in project.province_attribute_defs
        if d.has_default and d.default_value is not None
    }

    # Geometria prowincji przez find_objects
    slices = ndimage.find_objects(label_map)
    new_provinces: dict[int, Province] = {}
    simplify_eps = float(project.extraction_settings.contour_simplify_epsilon)

    for pid, sl in enumerate(slices, start=1):
        if sl is None:
            continue
        sy, sx = sl
        y0, y1 = sy.start, sy.stop
        x0, x1 = sx.start, sx.stop
        sub_mask = label_map[sy, sx] == pid
        area_px = int(np.count_nonzero(sub_mask))
        if area_px == 0:
            continue

        bh, bw = sub_mask.shape
        row_counts = sub_mask.sum(axis=1)
        col_counts = sub_mask.sum(axis=0)
        cent_x = float(x0 + float(np.dot(col_counts, np.arange(bw, dtype=np.float64))) / area_px + 0.5)
        cent_y = float(y0 + float(np.dot(row_counts, np.arange(bh, dtype=np.float64))) / area_px + 0.5)

        # Biegun niedostępności (gwarantowany punkt wewnątrz prowincji)
        # Dla bardzo dużych prowincji (> 512 px) używamy podpróbkowanego EDT z weryfikacją przynależności
        pos_found = False
        bx = 0
        by = 0
        if max(bh, bw) > 512:
            step = max(2, max(bh, bw) // 512)
            sub_small = sub_mask[::step, ::step]
            if np.any(sub_small):
                padded_s = np.pad(sub_small, 1, mode="constant", constant_values=False)
                dist_s = ndimage.distance_transform_edt(padded_s)[1:-1, 1:-1]
                max_dist_s = float(dist_s.max())
                s_ys, s_xs = np.nonzero(dist_s >= max_dist_s - 1e-6)
                if len(s_xs) == 1:
                    sbx, sby = int(s_xs[0]), int(s_ys[0])
                else:
                    lcx = (cent_x - x0 - 0.5) / step
                    lcy = (cent_y - y0 - 0.5) / step
                    d2 = (s_xs - lcx) ** 2 + (s_ys - lcy) ** 2
                    k = int(np.argmin(d2))
                    sbx, sby = int(s_xs[k]), int(s_ys[k])
                cand_x = min(bw - 1, sbx * step)
                cand_y = min(bh - 1, sby * step)
                if bool(sub_mask[cand_y, cand_x]):
                    bx, by = cand_x, cand_y
                    pos_found = True

        if not pos_found:
            padded = np.pad(sub_mask, 1, mode="constant", constant_values=False)
            dist = ndimage.distance_transform_edt(padded)[1:-1, 1:-1]
            max_dist = float(dist.max())
            best_ys, best_xs = np.nonzero(dist >= max_dist - 1e-6)
            if len(best_xs) == 1:
                bx, by = int(best_xs[0]), int(best_ys[0])
            else:
                local_cx = cent_x - x0 - 0.5
                local_cy = cent_y - y0 - 0.5
                d2 = (best_xs - local_cx) ** 2 + (best_ys - local_cy) ** 2
                k = int(np.argmin(d2))
                bx, by = int(best_xs[k]), int(best_ys[k])

        pos_x = float(x0 + bx + 0.5)
        pos_y = float(y0 + by + 0.5)

        contour, holes = _extract_contours_from_submask(sub_mask, x0, y0, simplify_eps)

        attrs = preserved_attrs.get(pid)
        if attrs is None:
            attrs = dict(default_prov_attrs)

        new_provinces[pid] = Province(
            id=pid,
            position=(pos_x, pos_y),
            centroid=(cent_x, cent_y),
            bbox=(int(x0), int(y0), int(x1 - 1), int(y1 - 1)),
            area_px=area_px,
            neighbors=[],
            contour=contour,
            holes=holes,
            attributes=attrs,
        )

    # Wyznaczanie terytoriów i sąsiadów z uwzględnieniem pustki poza obrysem
    territory = propagate_territory_map(
        label_map,
        outline,
        project.extraction_settings.max_border_thickness_px,
    )

    pair_segments: dict[tuple[int, int], list[tuple[tuple[int, int], tuple[int, int]]]] = {}

    # Styki pionowe między sąsiednimi kolumnami (x, x+1) -> odcinek (x+1, y) -- (x+1, y+1)
    if w > 1:
        left = territory[:, :-1]
        right = territory[:, 1:]
        diff_h = (left > 0) & (right > 0) & (left != right)
        hys, hxs = np.nonzero(diff_h)
        la = left[hys, hxs].tolist()
        rb = right[hys, hxs].tolist()
        for y, x, a, b in zip(hys.tolist(), hxs.tolist(), la, rb):
            key = (a, b) if a < b else (b, a)
            pair_segments.setdefault(key, []).append(((x + 1, y), (x + 1, y + 1)))

    # Styki poziome między sąsiednimi wierszami (y, y+1) -> odcinek (x, y+1) -- (x+1, y+1)
    if h > 1:
        top = territory[:-1, :]
        bot = territory[1:, :]
        diff_v = (top > 0) & (bot > 0) & (top != bot)
        vys, vxs = np.nonzero(diff_v)
        ta = top[vys, vxs].tolist()
        bb = bot[vys, vxs].tolist()
        for y, x, a, b in zip(vys.tolist(), vxs.tolist(), ta, bb):
            key = (a, b) if a < b else (b, a)
            pair_segments.setdefault(key, []).append(((x, y + 1), (x + 1, y + 1)))

    min_shared = max(1, int(project.extraction_settings.min_shared_border_px))
    default_edge_attrs = {
        d.key: d.default_value
        for d in project.edge_attribute_defs
        if d.has_default and d.default_value is not None
    }

    neighbor_sets: dict[int, set[int]] = {pid: set() for pid in new_provinces}
    new_edges: dict[str, BorderEdge] = {}

    for (u, v), segs in sorted(pair_segments.items()):
        if u not in new_provinces or v not in new_provinces:
            continue
        min_prov_area = min(new_provinces[u].area_px, new_provinces[v].area_px)
        threshold = 1 if min_prov_area < 25 else min_shared
        if len(segs) < threshold:
            continue

        neighbor_sets[u].add(v)
        neighbor_sets[v].add(u)

        polylines = _chain_unit_segments(segs, simplify_epsilon=0.5)
        if not polylines:
            continue
        lengths = [_polyline_length(p) for p in polylines]
        total_len = float(sum(lengths))
        longest_idx = max(range(len(polylines)), key=lambda i: lengths[i])
        midpoint = _polyline_midpoint(polylines[longest_idx])

        eid = BorderEdge.make_id(u, v)
        if eid in old_edges:
            edge_attrs = dict(old_edges[eid].attributes)
        else:
            edge_attrs = dict(default_edge_attrs)

        new_edges[eid] = BorderEdge(
            id=eid,
            source=u,
            target=v,
            midpoint=midpoint,
            length_px=total_len,
            border_polylines=polylines,
            attributes=edge_attrs,
        )

    for pid, nset in neighbor_sets.items():
        new_provinces[pid].neighbors = sorted(nset)

    project.provinces = new_provinces
    project.edges = new_edges
    project.label_map = label_map
    project.territory_map = territory
    project.drawing_dirty = False

    return ExtractionSummary(
        province_count=len(new_provinces),
        edge_count=len(new_edges),
        filtered_noise_regions=filtered_noise,
        preserved_province_ids=preserved_count,
    )
