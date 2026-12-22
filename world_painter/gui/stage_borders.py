"""Panel boczny Etapu 2: Rysowanie granic prowincji (tylko dwa kolory: czarny i biały)."""

from __future__ import annotations

from typing import Optional
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)


class StageBordersPanel(QWidget):
    """Narzędzia Etapu 2: wyłącznie czarny (granica) i biały (teren prowincji)."""

    colorChanged = Signal(int)       # 0=czarny, 1=biały
    toolChanged = Signal(str)        # brush | line | polyline | rect | bucket
    brushSizeChanged = Signal(int)
    brushShapeChanged = Signal(str)  # circle | square
    leakPreviewToggled = Signal(bool)
    extractionSettingsChanged = Signal(int, int)  # min_area, max_border
    extractAndNextRequested = Signal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(8)

        info = QLabel(
            "Rysuj granice prowincji wewnątrz obrysu. Dostępne są tylko dwa kolory: "
            "czarny (granica) i biały (teren prowincji). Prawy przycisk myszy maluje kolorem przeciwnym."
        )
        info.setWordWrap(True)
        info.setProperty("muted", "true")
        layout.addWidget(info)

        # Wybór wyłącznie 2 kolorów
        col_box = QGroupBox("Kolor rysowania (tylko 2 kolory)")
        col_layout = QHBoxLayout(col_box)
        self._color_group = QButtonGroup(self)

        self.black_btn = QPushButton("■ Czarny — Granica")
        self.black_btn.setCheckable(True)
        self.black_btn.setChecked(True)
        self.white_btn = QPushButton("□ Biały — Teren")
        self.white_btn.setCheckable(True)
        self._color_group.addButton(self.black_btn)
        self._color_group.addButton(self.white_btn)
        self.black_btn.clicked.connect(lambda: self.colorChanged.emit(0))
        self.white_btn.clicked.connect(lambda: self.colorChanged.emit(1))
        col_layout.addWidget(self.black_btn)
        col_layout.addWidget(self.white_btn)
        layout.addWidget(col_box)

        # Narzędzia rysowania
        tools_box = QGroupBox("Narzędzia rysowania")
        t_layout = QVBoxLayout(tools_box)
        self._tool_group = QButtonGroup(self)
        self._tool_buttons: dict[str, QPushButton] = {}
        tools = [
            ("brush", "Pędzel / Ołówek"),
            ("line", "Linia prosta"),
            ("polyline", "Łamana (PPM/Enter kończy)"),
            ("rect", "Prostokąt granicy"),
            ("bucket", "Kubełek (wypełnij teren/granicę)"),
        ]
        for tid, label in tools:
            btn = QPushButton(label)
            btn.setCheckable(True)
            if tid == "brush":
                btn.setChecked(True)
            self._tool_group.addButton(btn)
            self._tool_buttons[tid] = btn
            btn.clicked.connect(lambda checked=False, t=tid: self.toolChanged.emit(t))
            t_layout.addWidget(btn)
        layout.addWidget(tools_box)

        # Rozmiar i kształt pędzla
        brush_box = QGroupBox("Pędzel i kształt")
        b_layout = QVBoxLayout(brush_box)
        self.size_lbl = QLabel("Grubość: 3 px")
        self.size_slider = QSlider(Qt.Orientation.Horizontal)
        self.size_slider.setRange(1, 40)
        self.size_slider.setValue(3)
        self.size_slider.valueChanged.connect(self._on_size_changed)
        b_layout.addWidget(self.size_lbl)
        b_layout.addWidget(self.size_slider)

        shape_row = QHBoxLayout()
        self._shape_group = QButtonGroup(self)
        self.circle_btn = QPushButton("Okrągły")
        self.circle_btn.setCheckable(True)
        self.circle_btn.setChecked(True)
        self.square_btn = QPushButton("Kwadratowy")
        self.square_btn.setCheckable(True)
        self._shape_group.addButton(self.circle_btn)
        self._shape_group.addButton(self.square_btn)
        self.circle_btn.clicked.connect(lambda: self.brushShapeChanged.emit("circle"))
        self.square_btn.clicked.connect(lambda: self.brushShapeChanged.emit("square"))
        shape_row.addWidget(self.circle_btn)
        shape_row.addWidget(self.square_btn)
        b_layout.addLayout(shape_row)
        layout.addWidget(brush_box)

        # Parametry wydzielania prowincji i podgląd szczelności
        ext_box = QGroupBox("Parametry wydzielania prowincji")
        e_layout = QVBoxLayout(ext_box)
        form = QFormLayout()
        self.min_area_spin = QSpinBox()
        self.min_area_spin.setRange(1, 10000)
        self.min_area_spin.setValue(9)
        self.min_area_spin.setSuffix(" px")

        self.max_border_spin = QSpinBox()
        self.max_border_spin.setRange(2, 200)
        self.max_border_spin.setValue(48)
        self.max_border_spin.setSuffix(" px")

        self.min_area_spin.valueChanged.connect(self._emit_settings)
        self.max_border_spin.valueChanged.connect(self._emit_settings)

        form.addRow("Min. pole prowincji:", self.min_area_spin)
        form.addRow("Maks. grubość granicy:", self.max_border_spin)
        e_layout.addLayout(form)

        self.leak_preview_cb = QCheckBox("Podgląd szczelności prowincji (kolory)")
        self.leak_preview_cb.setToolTip(
            "Tymczasowo koloruje spójne białe obszary, aby łatwo zauważyć niedomknięte granice."
        )
        self.leak_preview_cb.toggled.connect(self.leakPreviewToggled.emit)
        e_layout.addWidget(self.leak_preview_cb)
        layout.addWidget(ext_box)

        layout.addStretch(1)

        self.extract_btn = QPushButton("Wydziel prowincje i przejdź do edytora →")
        self.extract_btn.setProperty("accent", "primary")
        self.extract_btn.setMinimumHeight(38)
        self.extract_btn.clicked.connect(self.extractAndNextRequested.emit)
        layout.addWidget(self.extract_btn)

    def _on_size_changed(self, val: int) -> None:
        self.size_lbl.setText(f"Grubość: {val} px")
        self.brushSizeChanged.emit(val)

    def _emit_settings(self) -> None:
        self.extractionSettingsChanged.emit(
            self.min_area_spin.value(),
            self.max_border_spin.value(),
        )

    def sync_from_project(self, min_area: int, max_border: int) -> None:
        self.min_area_spin.blockSignals(True)
        self.max_border_spin.blockSignals(True)
        self.min_area_spin.setValue(min_area)
        self.max_border_spin.setValue(max_border)
        self.min_area_spin.blockSignals(False)
        self.max_border_spin.blockSignals(False)

    def select_tool(self, tool_id: str) -> None:
        btn = self._tool_buttons.get(tool_id)
        if btn:
            btn.setChecked(True)
            self.toolChanged.emit(tool_id)
