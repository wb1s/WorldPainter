"""Testy nawigacji WSAD/strzałkami oraz podświetlania prowincji według atrybutu."""

from __future__ import annotations

import os
import pytest
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication, QLineEdit

from world_painter.canvas_ops import stamp_line
from world_painter.extraction import extract_map_graph
from world_painter.gui.main_window import MainWindow
from world_painter.gui.theme import value_to_rgb
from world_painter.models import AttributeDef, WorldMapProject
from world_painter.storage import load_project_zip, save_project_zip


@pytest.fixture(scope="module")
def qapp():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def _send_key(win: MainWindow, target, key: int, modifiers=Qt.KeyboardModifier.NoModifier) -> None:
    app = QApplication.instance()
    press = QKeyEvent(QEvent.Type.KeyPress, key, modifiers)
    app.sendEvent(target, press)
    release = QKeyEvent(QEvent.Type.KeyRelease, key, modifiers)
    app.sendEvent(target, release)


def test_wsad_and_arrows_pan_canvas_and_respect_text_focus(qapp):
    win = MainWindow()
    win.show()
    qapp.processEvents()

    try:
        canvas = win.canvas
        canvas.setFocus()
        qapp.processEvents()

        # W / Góra -> pan_y rośnie
        x0, y0 = canvas.pan_x, canvas.pan_y
        _send_key(win, canvas, Qt.Key.Key_W)
        assert canvas.pan_y > y0
        assert canvas.pan_x == x0

        y1 = canvas.pan_y
        _send_key(win, canvas, Qt.Key.Key_Up)
        assert canvas.pan_y > y1

        # S / Dół -> pan_y maleje
        y2 = canvas.pan_y
        _send_key(win, canvas, Qt.Key.Key_S)
        assert canvas.pan_y < y2

        y3 = canvas.pan_y
        _send_key(win, canvas, Qt.Key.Key_Down)
        assert canvas.pan_y < y3

        # A / Lewo -> pan_x rośnie
        x1 = canvas.pan_x
        _send_key(win, canvas, Qt.Key.Key_A)
        assert canvas.pan_x > x1

        x2 = canvas.pan_x
        _send_key(win, canvas, Qt.Key.Key_Left)
        assert canvas.pan_x > x2

        # D / Prawo -> pan_x maleje
        x3 = canvas.pan_x
        _send_key(win, canvas, Qt.Key.Key_D)
        assert canvas.pan_x < x3

        x4 = canvas.pan_x
        _send_key(win, canvas, Qt.Key.Key_Right)
        assert canvas.pan_x < x4

        # Shift podwaja krok przesunięcia
        before_normal = canvas.pan_y
        _send_key(win, canvas, Qt.Key.Key_W)
        delta_normal = canvas.pan_y - before_normal

        before_shift = canvas.pan_y
        _send_key(win, canvas, Qt.Key.Key_W, Qt.KeyboardModifier.ShiftModifier)
        delta_shift = canvas.pan_y - before_shift
        assert delta_shift == pytest.approx(delta_normal * 2.0)

        # Działa także gdy fokus jest na przycisku narzędzia (np. w panelu bocznym)
        win.stage1_panel.next_btn.setFocus()
        qapp.processEvents()
        bx = canvas.pan_x
        _send_key(win, win.stage1_panel.next_btn, Qt.Key.Key_D)
        assert canvas.pan_x < bx

        # Gdy fokus jest w polu tekstowym QLineEdit, WSAD nie przesuwa mapy
        line_edit = QLineEdit(win)
        line_edit.show()
        line_edit.setFocus()
        qapp.processEvents()
        fx, fy = canvas.pan_x, canvas.pan_y
        _send_key(win, line_edit, Qt.Key.Key_W)
        _send_key(win, line_edit, Qt.Key.Key_A)
        _send_key(win, line_edit, Qt.Key.Key_S)
        _send_key(win, line_edit, Qt.Key.Key_D)
        assert canvas.pan_x == fx
        assert canvas.pan_y == fy
    finally:
        win.close()


def test_attribute_highlight_enum_number_boolean_and_zip_roundtrip(qapp, tmp_path):
    proj = WorldMapProject.create_blank(120, 80, fill_full_outline=True)
    stamp_line(proj.border_mask, 40, 0, 40, 79, value=0, size=2, shape="square")
    stamp_line(proj.border_mask, 80, 0, 80, 79, value=0, size=2, shape="square")
    extract_map_graph(proj)
    p1, p2, p3 = sorted(proj.provinces.keys())

    # Enum
    enum_def = AttributeDef(
        key="typ",
        kind="enum",
        options=["Ląd", "Morze", "Góry"],
        option_colors={"Ląd": "#22aa44", "Morze": "#1155cc", "Góry": "#886644"},
    )
    proj.add_attribute_def("province", enum_def)
    proj.set_item_attribute("province", p1, "typ", "Ląd")
    proj.set_item_attribute("province", p2, "typ", "Morze")

    # Number (domyślny kolor czarny #000000 -> jasność)
    num_def = AttributeDef(key="populacja", kind="number")
    proj.add_attribute_def("province", num_def)
    assert num_def.option_colors["base"] == "#000000"
    proj.set_item_attribute("province", p1, "populacja", 0)
    proj.set_item_attribute("province", p2, "populacja", 50)
    proj.set_item_attribute("province", p3, "populacja", 100)

    # Boolean (dwa kolory Tak / Nie)
    bool_def = AttributeDef(
        key="stolica",
        kind="boolean",
        option_colors={"true": "#00cc66", "false": "#dd2233"},
    )
    proj.add_attribute_def("province", bool_def)
    proj.set_item_attribute("province", p1, "stolica", True)
    proj.set_item_attribute("province", p2, "stolica", False)

    # Bezpośrednie sprawdzenie value_to_rgb
    assert value_to_rgb(num_def, 100, 0, 100) == (0, 0, 0)
    assert value_to_rgb(num_def, 0, 0, 100) == (235, 235, 235)
    mid_rgb = value_to_rgb(num_def, 50, 0, 100)
    assert 0 < mid_rgb[0] < 235 and mid_rgb[0] == mid_rgb[1] == mid_rgb[2]

    # Własny kolor bazowy (czerwony #ff0000)
    custom_num = AttributeDef(key="cieplo", kind="number", option_colors={"base": "#ff0000"})
    assert value_to_rgb(custom_num, 100, 0, 100) == (255, 0, 0)
    assert value_to_rgb(custom_num, 0, 0, 100) == (255, 235, 235)

    # Sprawdzenie rzeczywistego bufora renderowania MapCanvas
    win = MainWindow()
    try:
        win.project = proj
        win._bind_project_to_ui()
        win.switch_stage(3)

        def sample_prov(pid: int) -> tuple[int, int, int]:
            px, py = proj.provinces[pid].position
            r, g, b, _ = win.canvas._display_buf[int(py), int(px)]
            return int(r), int(g), int(b)

        # Podświetlenie ENUM
        win.canvas.province_color_attr = "typ"
        win.canvas.rebuild_display_image()
        assert sample_prov(p1) == (0x22, 0xAA, 0x44)
        assert sample_prov(p2) == (0x11, 0x55, 0xCC)

        # Podświetlenie NUMBER (czarna skala jasności)
        win.canvas.province_color_attr = "populacja"
        win.canvas.rebuild_display_image()
        assert sample_prov(p3) == (0, 0, 0)
        assert sample_prov(p1) == (235, 235, 235)
        assert sample_prov(p2) == mid_rgb

        # Podświetlenie BOOLEAN
        win.canvas.province_color_attr = "stolica"
        win.canvas.rebuild_display_image()
        assert sample_prov(p1) == (0x00, 0xCC, 0x66)
        assert sample_prov(p2) == (0xDD, 0x22, 0x33)

        # Zapis i odczyt .zip zachowuje kolory atrybutów
        num_def.option_colors["base"] = "#123456"
        zip_path = tmp_path / "colors.zip"
        save_project_zip(proj, zip_path)
        reloaded = load_project_zip(zip_path)
        assert reloaded.get_attribute_def("province", "populacja").option_colors["base"] == "#123456"
        assert reloaded.get_attribute_def("province", "stolica").option_colors == {
            "true": "#00cc66",
            "false": "#dd2233",
        }
        assert reloaded.get_attribute_def("province", "typ").option_colors["Morze"] == "#1155cc"
    finally:
        win.close()
