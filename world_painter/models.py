"""Modele danych projektu mapy, prowincji, granic i definicji atrybutów."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Optional
import numpy as np

AttributeKind = Literal["enum", "number", "text", "boolean"]
AttributeTarget = Literal["province", "edge"]


DEFAULT_OPTION_PALETTE: list[str] = [
    "#4caf7d",  # zieleń lądowa
    "#3a7bd5",  # błękit morski
    "#e0b458",  # brzeg / piasek
    "#c95d63",  # czerwień
    "#9b6bd6",  # fiolet
    "#47b8c9",  # cyjan
    "#e07a3e",  # pomarańcz
    "#8da35b",  # oliwkowy
    "#d472a7",  # róż
    "#7f8fa6",  # stalowy
]


def pick_default_option_color(index: int) -> str:
    """Zwraca deterministyczny kolor HEX z palety dla opcji o zadanym indeksie."""
    return DEFAULT_OPTION_PALETTE[index % len(DEFAULT_OPTION_PALETTE)]


@dataclass
class AttributeDef:
    """Definicja atrybutu tworzona przez użytkownika dla prowincji lub granic."""

    key: str
    kind: AttributeKind
    options: list[str] = field(default_factory=list)
    has_default: bool = False
    default_value: Any = None
    option_colors: dict[str, str] = field(default_factory=dict)

    def ensure_option_colors(self) -> None:
        """Uzupełnia brakujące kolory dla opcji typu enum, boolean lub number."""
        if self.kind == "enum":
            for idx, opt in enumerate(self.options):
                if opt not in self.option_colors:
                    self.option_colors[opt] = pick_default_option_color(idx)
            # Usuń kolory dla nieistniejących już opcji
            valid = set(self.options)
            self.option_colors = {
                k: v for k, v in self.option_colors.items() if k in valid
            }
        elif self.kind == "boolean":
            self.option_colors.setdefault("true", "#2e9c5a")
            self.option_colors.setdefault("false", "#c94040")
        elif self.kind == "number":
            self.option_colors.setdefault("base", "#000000")

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "kind": self.kind,
            "options": list(self.options),
            "has_default": bool(self.has_default),
            "default_value": self.default_value,
            "option_colors": dict(self.option_colors),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "AttributeDef":
        kind: AttributeKind = data["kind"]
        defn = cls(
            key=str(data["key"]),
            kind=kind,
            options=[str(o) for o in data.get("options", [])],
            has_default=bool(data.get("has_default", False)),
            default_value=data.get("default_value", None),
            option_colors={
                str(k): str(v) for k, v in data.get("option_colors", {}).items()
            },
        )
        if defn.has_default and defn.default_value is not None:
            defn.default_value = coerce_attribute_value(defn, defn.default_value)
        defn.ensure_option_colors()
        return defn


def coerce_attribute_value(defn: AttributeDef, raw: Any) -> Any:
    """Waliduje i konwertuje wartość zgodnie z definicją atrybutu."""
    if defn.kind == "number":
        if isinstance(raw, bool):
            raise ValueError(f"Atrybut '{defn.key}' wymaga liczby, a otrzymano bool.")
        if isinstance(raw, int):
            return int(raw)
        if isinstance(raw, float):
            if not np.isfinite(raw):
                raise ValueError(f"Atrybut '{defn.key}' nie może mieć wartości NaN/Inf.")
            return int(raw) if raw.is_integer() else float(raw)
        if isinstance(raw, str):
            txt = raw.strip().replace(",", ".")
            if not txt:
                raise ValueError(f"Atrybut '{defn.key}' wymaga podania liczby.")
            val = float(txt)
            if not np.isfinite(val):
                raise ValueError(f"Atrybut '{defn.key}' ma niepoprawną wartość liczbową.")
            return int(val) if val.is_integer() and "." not in txt and "e" not in txt.lower() else (
                int(val) if val.is_integer() else float(val)
            )
        raise ValueError(f"Atrybut '{defn.key}' wymaga liczby.")

    if defn.kind == "boolean":
        if isinstance(raw, bool):
            return raw
        if isinstance(raw, (int, float)) and raw in (0, 1):
            return bool(raw)
        if isinstance(raw, str):
            low = raw.strip().lower()
            if low in ("true", "tak", "1", "yes", "t", "y"):
                return True
            if low in ("false", "nie", "0", "no", "f", "n"):
                return False
        raise ValueError(f"Atrybut '{defn.key}' wymaga wartości Tak/Nie.")

    if defn.kind == "text":
        return "" if raw is None else str(raw)

    if defn.kind == "enum":
        val = "" if raw is None else str(raw)
        if val not in defn.options:
            raise ValueError(
                f"Wartość '{val}' nie znajduje się na liście opcji atrybutu '{defn.key}'."
            )
        return val

    raise ValueError(f"Nieznany typ atrybutu: {defn.kind}")


@dataclass
class ExtractionSettings:
    """Parametry automatycznego wydzielania prowincji i sąsiedztwa."""

    min_province_area_px: int = 9
    max_border_thickness_px: int = 48
    contour_simplify_epsilon: float = 0.75
    min_shared_border_px: int = 3

    def to_dict(self) -> dict[str, Any]:
        return {
            "min_province_area_px": int(self.min_province_area_px),
            "max_border_thickness_px": int(self.max_border_thickness_px),
            "contour_simplify_epsilon": float(self.contour_simplify_epsilon),
            "min_shared_border_px": int(self.min_shared_border_px),
        }

    @classmethod
    def from_dict(cls, data: Optional[dict[str, Any]]) -> "ExtractionSettings":
        if not data:
            return cls()
        return cls(
            min_province_area_px=max(1, int(data.get("min_province_area_px", 9))),
            max_border_thickness_px=max(2, int(data.get("max_border_thickness_px", 48))),
            contour_simplify_epsilon=max(0.0, float(data.get("contour_simplify_epsilon", 0.75))),
            min_shared_border_px=max(1, int(data.get("min_shared_border_px", 3))),
        )


@dataclass
class Province:
    """Wierzchołek grafu mapy reprezentujący pojedynczą prowincję."""

    id: int
    position: tuple[float, float]
    centroid: tuple[float, float]
    bbox: tuple[int, int, int, int]  # (min_x, min_y, max_x, max_y) włącznie
    area_px: int
    neighbors: list[int] = field(default_factory=list)
    contour: list[tuple[float, float]] = field(default_factory=list)
    holes: list[list[tuple[float, float]]] = field(default_factory=list)
    attributes: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": int(self.id),
            "rgb_id": [(self.id >> 16) & 255, (self.id >> 8) & 255, self.id & 255],
            "position": {"x": round(float(self.position[0]), 3), "y": round(float(self.position[1]), 3)},
            "centroid": {"x": round(float(self.centroid[0]), 3), "y": round(float(self.centroid[1]), 3)},
            "bbox": [int(v) for v in self.bbox],
            "area_px": int(self.area_px),
            "neighbors": [int(n) for n in self.neighbors],
            "contour": [[round(float(x), 3), round(float(y), 3)] for x, y in self.contour],
            "holes": [
                [[round(float(x), 3), round(float(y), 3)] for x, y in hole]
                for hole in self.holes
            ],
            "attributes": dict(self.attributes),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Province":
        pos = data["position"]
        cent = data.get("centroid", pos)
        bb = data["bbox"]
        return cls(
            id=int(data["id"]),
            position=(float(pos["x"]), float(pos["y"])),
            centroid=(float(cent["x"]), float(cent["y"])),
            bbox=(int(bb[0]), int(bb[1]), int(bb[2]), int(bb[3])),
            area_px=int(data["area_px"]),
            neighbors=[int(n) for n in data.get("neighbors", [])],
            contour=[(float(p[0]), float(p[1])) for p in data.get("contour", [])],
            holes=[
                [(float(p[0]), float(p[1])) for p in hole]
                for hole in data.get("holes", [])
            ],
            attributes=dict(data.get("attributes", {})),
        )


@dataclass
class BorderEdge:
    """Krawędź grafu mapy reprezentująca wspólną granicę między dwiema prowincjami."""

    id: str
    source: int
    target: int
    midpoint: tuple[float, float]
    length_px: float
    border_polylines: list[list[tuple[float, float]]] = field(default_factory=list)
    attributes: dict[str, Any] = field(default_factory=dict)

    @staticmethod
    def make_id(u: int, v: int) -> str:
        a, b = (u, v) if u < v else (v, u)
        return f"{a}-{b}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "source": int(self.source),
            "target": int(self.target),
            "midpoint": {"x": round(float(self.midpoint[0]), 3), "y": round(float(self.midpoint[1]), 3)},
            "length_px": round(float(self.length_px), 3),
            "border_polylines": [
                [[round(float(x), 3), round(float(y), 3)] for x, y in poly]
                for poly in self.border_polylines
            ],
            "attributes": dict(self.attributes),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "BorderEdge":
        mid = data["midpoint"]
        src = int(data["source"])
        tgt = int(data["target"])
        return cls(
            id=str(data.get("id", cls.make_id(src, tgt))),
            source=min(src, tgt),
            target=max(src, tgt),
            midpoint=(float(mid["x"]), float(mid["y"])),
            length_px=float(data.get("length_px", 0.0)),
            border_polylines=[
                [(float(p[0]), float(p[1])) for p in poly]
                for poly in data.get("border_polylines", [])
            ],
            attributes=dict(data.get("attributes", {})),
        )


@dataclass
class WorldMapProject:
    """Pełny stan projektu mapy w WorldPainterze."""

    width: int
    height: int
    stage1_canvas: np.ndarray  # (H, W) uint8: 0=pustka, 1=aktywne wnętrze, 2=linia konturu Etapu 1
    border_mask: np.ndarray    # (H, W) uint8: 1=biały teren prowincji, 0=czarna granica
    background_rgba: Optional[np.ndarray] = None  # (H, W, 4) uint8
    extraction_settings: ExtractionSettings = field(default_factory=ExtractionSettings)
    province_attribute_defs: list[AttributeDef] = field(default_factory=list)
    edge_attribute_defs: list[AttributeDef] = field(default_factory=list)
    provinces: dict[int, Province] = field(default_factory=dict)
    edges: dict[str, BorderEdge] = field(default_factory=dict)
    label_map: Optional[np.ndarray] = None      # (H, W) int32
    territory_map: Optional[np.ndarray] = None  # (H, W) int32
    drawing_dirty: bool = True

    @classmethod
    def create_blank(
        cls,
        width: int = 1024,
        height: int = 768,
        fill_full_outline: bool = False,
    ) -> "WorldMapProject":
        """Tworzy nową pustą mapę bez żadnych predefiniowanych atrybutów."""
        stage1 = np.ones((height, width), dtype=np.uint8) if fill_full_outline else np.zeros((height, width), dtype=np.uint8)
        border_mask = np.ones((height, width), dtype=np.uint8)
        return cls(
            width=width,
            height=height,
            stage1_canvas=stage1,
            border_mask=border_mask,
            drawing_dirty=True,
        )

    @property
    def outline_mask(self) -> np.ndarray:
        """Maska logiczna aktywnego obszaru mapy (wnętrza obrysu)."""
        return self.stage1_canvas == 1

    def is_inside_outline(self, x: int, y: int) -> bool:
        """Sprawdza w czasie O(1) bez alokacji tablicy, czy piksel leży wewnątrz obrysu."""
        return bool(self.stage1_canvas[y, x] == 1)

    def get_attribute_defs(self, target: AttributeTarget) -> list[AttributeDef]:
        return self.province_attribute_defs if target == "province" else self.edge_attribute_defs

    def get_attribute_def(self, target: AttributeTarget, key: str) -> Optional[AttributeDef]:
        for d in self.get_attribute_defs(target):
            if d.key == key:
                return d
        return None

    def get_target_items(self, target: AttributeTarget) -> dict[Any, Province] | dict[Any, BorderEdge]:
        return self.provinces if target == "province" else self.edges

    def add_attribute_def(
        self,
        target: AttributeTarget,
        defn: AttributeDef,
        apply_default_to_existing: bool = False,
    ) -> None:
        """Dodaje nową definicję atrybutu utworzoną przez użytkownika."""
        key = defn.key.strip()
        if not key:
            raise ValueError("Nazwa atrybutu nie może być pusta.")
        defn.key = key
        defs = self.get_attribute_defs(target)
        if any(d.key == key for d in defs):
            raise ValueError(f"Atrybut o nazwie '{key}' już istnieje.")
        if defn.kind == "enum" and not defn.options:
            raise ValueError("Atrybut typu 'Lista opcji' wymaga co najmniej jednej opcji.")
        if defn.has_default and defn.default_value is not None:
            defn.default_value = coerce_attribute_value(defn, defn.default_value)
        defn.ensure_option_colors()
        defs.append(defn)

        if apply_default_to_existing and defn.has_default and defn.default_value is not None:
            items = self.get_target_items(target)
            for item in items.values():
                item.attributes[defn.key] = defn.default_value

    def apply_default_to_missing(self, target: AttributeTarget, key: str) -> int:
        """Przypisuje wartość domyślną tym elementom, które nie mają jeszcze tego atrybutu."""
        defn = self.get_attribute_def(target, key)
        if defn is None:
            raise KeyError(f"Nie znaleziono atrybutu '{key}'.")
        if not defn.has_default or defn.default_value is None:
            return 0
        count = 0
        for item in self.get_target_items(target).values():
            if key not in item.attributes:
                item.attributes[key] = defn.default_value
                count += 1
        return count

    def rename_attribute_def(self, target: AttributeTarget, old_key: str, new_key: str) -> None:
        """Zmienia nazwę atrybutu i przenosi istniejące wartości we wszystkich elementach."""
        new_key = new_key.strip()
        if not new_key:
            raise ValueError("Nowa nazwa atrybutu nie może być pusta.")
        defs = self.get_attribute_defs(target)
        defn = self.get_attribute_def(target, old_key)
        if defn is None:
            raise KeyError(f"Nie znaleziono atrybutu '{old_key}'.")
        if old_key == new_key:
            return
        if any(d.key == new_key for d in defs):
            raise ValueError(f"Atrybut o nazwie '{new_key}' już istnieje.")
        defn.key = new_key
        for item in self.get_target_items(target).values():
            if old_key in item.attributes:
                item.attributes[new_key] = item.attributes.pop(old_key)

    def update_attribute_def(self, target: AttributeTarget, updated: AttributeDef) -> None:
        """Aktualizuje definicję atrybutu (np. opcje listy, kolory, wartość domyślną)."""
        defs = self.get_attribute_defs(target)
        idx = next((i for i, d in enumerate(defs) if d.key == updated.key), None)
        if idx is None:
            raise KeyError(f"Nie znaleziono atrybutu '{updated.key}'.")
        if updated.kind == "enum" and not updated.options:
            raise ValueError("Atrybut typu 'Lista opcji' wymaga co najmniej jednej opcji.")
        if updated.has_default and updated.default_value is not None:
            updated.default_value = coerce_attribute_value(updated, updated.default_value)
        updated.ensure_option_colors()
        defs[idx] = updated

        # Jeśli zmieniono typ lub usunięto opcję z enum, oczyść niezgodne wartości
        valid_options = set(updated.options)
        for item in self.get_target_items(target).values():
            if updated.key in item.attributes:
                val = item.attributes[updated.key]
                if updated.kind == "enum" and val not in valid_options:
                    del item.attributes[updated.key]
                else:
                    try:
                        item.attributes[updated.key] = coerce_attribute_value(updated, val)
                    except ValueError:
                        del item.attributes[updated.key]

    def delete_attribute_def(self, target: AttributeTarget, key: str) -> None:
        """Usuwa definicję atrybutu oraz wszystkie jego przypisania w elementach."""
        defs = self.get_attribute_defs(target)
        idx = next((i for i, d in enumerate(defs) if d.key == key), None)
        if idx is None:
            return
        defs.pop(idx)
        for item in self.get_target_items(target).values():
            item.attributes.pop(key, None)

    def set_item_attribute(
        self,
        target: AttributeTarget,
        item_id: Any,
        key: str,
        value: Any,
    ) -> Any:
        """Ustawia zwalidowaną wartość atrybutu dla prowincji lub granicy."""
        defn = self.get_attribute_def(target, key)
        if defn is None:
            raise KeyError(f"Atrybut '{key}' nie istnieje.")
        coerced = coerce_attribute_value(defn, value)
        item = self.get_target_items(target)[item_id]
        item.attributes[key] = coerced
        return coerced

    def unset_item_attribute(
        self,
        target: AttributeTarget,
        item_id: Any,
        key: str,
    ) -> None:
        """Usuwa przypisanie atrybutu z pojedynczego elementu."""
        items = self.get_target_items(target)
        if item_id in items:
            items[item_id].attributes.pop(key, None)
