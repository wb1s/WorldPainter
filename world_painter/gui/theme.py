"""Motyw graficzny w prostym, prostokątnym stylu MS Paint oraz palety kolorów."""

from __future__ import annotations

import hashlib
import numpy as np

from ..models import AttributeDef

PAINT_STYLESHEET = """
QMainWindow, QDialog {
    background-color: #f0f0f0;
    color: #1a1a1a;
}
QWidget {
    color: #1a1a1a;
    font-family: 'Segoe UI', Tahoma, sans-serif;
    font-size: 12px;
}
QFrame#TopBar {
    background-color: #f5f6f7;
    border-bottom: 1px solid #b8bec6;
    border-radius: 0px;
}
QFrame#StageBar {
    background-color: #eef1f5;
    border-bottom: 1px solid #b8bec6;
    border-radius: 0px;
}
QFrame#SidePanel {
    background-color: #f5f6f7;
    border-left: 1px solid #b8bec6;
    border-radius: 0px;
}
QGroupBox {
    background-color: #ffffff;
    border: 1px solid #c3c8cf;
    border-radius: 0px;
    margin-top: 10px;
    padding: 10px 6px 6px 6px;
    font-weight: 600;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 8px;
    padding: 0 3px;
    background-color: #ffffff;
    color: #1a1a1a;
}
QPushButton {
    background-color: #f5f6f7;
    border: 1px solid #ababab;
    border-radius: 0px;
    padding: 4px 10px;
    color: #1a1a1a;
}
QPushButton:hover:enabled {
    background-color: #e5f1fb;
    border: 1px solid #0078d7;
}
QPushButton:pressed:enabled {
    background-color: #cce4f7;
    border: 1px solid #005499;
}
QPushButton:disabled {
    color: #888888;
    background-color: #eaeaea;
    border: 1px solid #cccccc;
}
QPushButton:checked {
    background-color: #cce4f7;
    border: 1px solid #0078d7;
    color: #000000;
    font-weight: 600;
}
QPushButton[accent="primary"] {
    background-color: #0078d7;
    border: 1px solid #005a9e;
    color: #ffffff;
    font-weight: 600;
}
QPushButton[accent="primary"]:hover:enabled {
    background-color: #1084e3;
    border: 1px solid #004e8c;
}
QPushButton[accent="danger"] {
    background-color: #fdf2f2;
    border: 1px solid #c42b1c;
    color: #a4262c;
}
QPushButton[accent="danger"]:hover:enabled {
    background-color: #fae1e1;
    border: 1px solid #a4262c;
}
QPushButton[stage="active"] {
    background-color: #ffffff;
    border: 1px solid #0078d7;
    border-bottom: 2px solid #0078d7;
    color: #000000;
    font-weight: 700;
}
QPushButton[stage="inactive"] {
    background-color: #e8ecf1;
    border: 1px solid #b8bec6;
    color: #333333;
}
QPushButton[stage="inactive"]:hover:enabled {
    background-color: #e5f1fb;
    border: 1px solid #0078d7;
}
QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QTextEdit, QListWidget, QTableWidget {
    background-color: #ffffff;
    border: 1px solid #ababab;
    border-radius: 0px;
    padding: 3px 5px;
    color: #1a1a1a;
    selection-background-color: #0078d7;
    selection-color: #ffffff;
}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {
    border: 1px solid #0078d7;
}
QComboBox::drop-down {
    border-left: 1px solid #ababab;
    border-radius: 0px;
    width: 18px;
    background-color: #f0f0f0;
}
QSlider::groove:horizontal {
    height: 4px;
    background: #dcdcdc;
    border: 1px solid #ababab;
    border-radius: 0px;
}
QSlider::handle:horizontal {
    background: #0078d7;
    border: 1px solid #005a9e;
    width: 10px;
    margin: -5px 0;
    border-radius: 0px;
}
QCheckBox {
    spacing: 5px;
    color: #1a1a1a;
}
QCheckBox::indicator {
    width: 14px;
    height: 14px;
    border: 1px solid #666666;
    border-radius: 0px;
    background-color: #ffffff;
}
QCheckBox::indicator:checked {
    background-color: #0078d7;
    border: 1px solid #005a9e;
}
QScrollArea {
    border: none;
    background-color: transparent;
}
QSplitter::handle {
    background-color: #b8bec6;
    width: 2px;
}
QStatusBar {
    background-color: #f0f0f0;
    border-top: 1px solid #b8bec6;
    color: #1a1a1a;
}
QStatusBar::item {
    border: none;
}
QStatusBar QLabel {
    padding: 0px 6px;
    border-left: 1px solid #c8cdd3;
    color: #1a1a1a;
}
QLabel[muted="true"] {
    color: #555555;
    font-size: 11px;
}
"""

DARK_STYLESHEET = PAINT_STYLESHEET


def hex_to_rgb(hex_color: str) -> tuple[int, int, int]:
    """Konwertuje kolor #RRGGBB na trójkę (R, G, B)."""
    s = hex_color.strip().lstrip("#")
    if len(s) != 6:
        return (140, 150, 165)
    try:
        return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))
    except ValueError:
        return (140, 150, 165)


def hash_text_to_rgb(text: str) -> tuple[int, int, int]:
    """Deterministyczny kolor RGB dla dowolnego napisu."""
    digest = hashlib.md5(text.encode("utf-8")).digest()
    r = 70 + (digest[0] % 160)
    g = 70 + (digest[1] % 160)
    b = 70 + (digest[2] % 160)
    return (int(r), int(g), int(b))


def value_to_rgb(defn: AttributeDef, value: object, num_min: float = 0.0, num_max: float = 1.0) -> tuple[int, int, int]:
    """Mapuje wartość atrybutu na kolor RGB do wizualizacji na mapie i w legendzie."""
    if defn.kind == "enum":
        hx = defn.option_colors.get(str(value))
        if hx:
            return hex_to_rgb(hx)
        return hash_text_to_rgb(str(value))

    if defn.kind == "boolean":
        key = "true" if bool(value) else "false"
        hx = defn.option_colors.get(key, "#2e9c5a" if bool(value) else "#c94040")
        return hex_to_rgb(hx)

    if defn.kind == "text":
        return hash_text_to_rgb(str(value))

    if defn.kind == "number":
        try:
            v = float(value)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            return (150, 156, 165)
        br, bg, bb = hex_to_rgb(defn.option_colors.get("base", "#000000"))
        span = num_max - num_min
        if span <= 1e-12:
            alpha = 0.15 if abs(v) <= 1e-12 else 1.0
        else:
            t = max(0.0, min(1.0, (v - num_min) / span))
            alpha = 0.08 + 0.92 * t
        r = int(round(255.0 * (1.0 - alpha) + br * alpha))
        g = int(round(255.0 * (1.0 - alpha) + bg * alpha))
        b = int(round(255.0 * (1.0 - alpha) + bb * alpha))
        return (r, g, b)

    return (150, 156, 165)


def make_province_id_lut(max_id: int) -> np.ndarray:
    """Tworzy deterministyczną tablicę LUT kolorów RGB (max_id+1, 3) dla prowincji."""
    lut = np.zeros((max(1, max_id) + 1, 3), dtype=np.uint8)
    for pid in range(1, max_id + 1):
        hue = (pid * 137.508) % 360.0
        sat = 0.48 if (pid % 2 == 0) else 0.62
        val = 0.90 if (pid % 3 != 0) else 0.78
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
