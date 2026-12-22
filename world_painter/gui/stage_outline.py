"""Panel boczny Etapu 1: Rysowanie obrysu mapy (obszar aktywny vs pustka)."""

from __future__ import annotations

from typing import Optional
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from ..canvas_ops import RectMode


class StageOutlinePanel(QWidget):
    """Narzędzia Etapu 1: prostokąt, pełne płótno oraz rysowanie swobodnego obrysu a'la Paint."""

    toolChanged = Signal(str)
    rectModeChanged = Signal(str)
    brushSizeChanged = Signal(int)
    fillFullCanvasRequested = Signal()
    clearOutlineRequested = Signal()
    nextStageRequested = Signal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(8)

        info = QLabel(
            "Wyznacz obszar aktywny mapy. Obszar poza obrysem jest pustką wyłączoną z gry "
            "i nie utworzy prowincji. Jeśli narysujesz tylko zamknięty czarny kontur, "
            "program automatycznie wypełni wnętrze po przejściu dalej."
        )
        info.setWordWrap(True)
        info.setProperty("muted", "true")
        layout.addWidget(info)

        # Narzędzia wyboru obszaru / rysowania
        tools_box = QGroupBox("Narzędzia obrysu mapy")
        t_layout = QVBoxLayout(tools_box)

        self._tool_group = QButtonGroup(self)
        self._tool_buttons: dict[str, QPushButton] = {}
        tools = [
            ("rect", "Prostokąt obrysu (przeciągnij)"),
            ("outline_pen", "Ołówek konturu (czarna linia)"),
            ("bucket", "Kubełek (wypełnij wnętrze obrysu)"),
            ("brush", "Pędzel obszaru mapy (biały)"),
            ("polygon", "Wielokąt obszaru (PPM/Enter zamyka)"),
            ("eraser", "Gumka pustki (poza mapą)"),
        ]
        for tid, label in tools:
            btn = QPushButton(label)
            btn.setCheckable(True)
            if tid == "rect":
                btn.setChecked(True)
            self._tool_group.addButton(btn)
            self._tool_buttons[tid] = btn
            btn.clicked.connect(lambda checked=False, t=tid: self.toolChanged.emit(t))
            t_layout.addWidget(btn)

        # Tryb narzędzia Prostokąt
        rect_row = QHBoxLayout()
        rect_row.addWidget(QLabel("Tryb prostokąta:"))
        self.rect_mode_combo = QComboBox()
        self.rect_mode_combo.addItem("Zastąp całość", "replace")
        self.rect_mode_combo.addItem("Dodaj do obrysu", "add")
        self.rect_mode_combo.addItem("Wytnij pustkę", "subtract")
        self.rect_mode_combo.currentIndexChanged.connect(
            lambda: self.rectModeChanged.emit(self.rect_mode_combo.currentData())
        )
        rect_row.addWidget(self.rect_mode_combo, 1)
        t_layout.addLayout(rect_row)

        self.full_canvas_btn = QPushButton("Całe płótno (pełny prostokąt)")
        self.full_canvas_btn.clicked.connect(self.fillFullCanvasRequested.emit)
        t_layout.addWidget(self.full_canvas_btn)

        self.clear_btn = QPushButton("Wyczyść cały obrys")
        self.clear_btn.setProperty("accent", "danger")
        self.clear_btn.clicked.connect(self.clearOutlineRequested.emit)
        t_layout.addWidget(self.clear_btn)
        layout.addWidget(tools_box)

        # Rozmiar pędzla
        brush_box = QGroupBox("Rozmiar pędzla / gumki")
        b_layout = QVBoxLayout(brush_box)
        self.size_lbl = QLabel("Rozmiar: 8 px")
        self.size_slider = QSlider(Qt.Orientation.Horizontal)
        self.size_slider.setRange(1, 64)
        self.size_slider.setValue(8)
        self.size_slider.valueChanged.connect(self._on_size_changed)
        b_layout.addWidget(self.size_lbl)
        b_layout.addWidget(self.size_slider)
        layout.addWidget(brush_box)

        layout.addStretch(1)

        self.next_btn = QPushButton("Dalej: Rysuj granice prowincji →")
        self.next_btn.setProperty("accent", "primary")
        self.next_btn.setMinimumHeight(38)
        self.next_btn.clicked.connect(self.nextStageRequested.emit)
        layout.addWidget(self.next_btn)

    def _on_size_changed(self, val: int) -> None:
        self.size_lbl.setText(f"Rozmiar: {val} px")
        self.brushSizeChanged.emit(val)

    def select_tool(self, tool_id: str) -> None:
        btn = self._tool_buttons.get(tool_id)
        if btn:
            btn.setChecked(True)
            self.toolChanged.emit(tool_id)

    def current_rect_mode(self) -> RectMode:
        return self.rect_mode_combo.currentData()
