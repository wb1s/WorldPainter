"""Panel boczny Etapu 4: Edytor granic (krawędzi grafu)."""

from __future__ import annotations

from typing import Optional
from PySide6.QtCore import Signal
from PySide6.QtWidgets import QPushButton, QVBoxLayout, QWidget

from ..models import WorldMapProject
from .attribute_widgets import GraphAttributeEditorPanel


class StageEdgesPanel(QWidget):
    """Opakowuje edytor atrybutów granic z przyciskiem skalowania i zapisu paczki .zip."""

    upscaleRequested = Signal()
    saveRequested = Signal()

    def __init__(self, project: WorldMapProject, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        self.editor = GraphAttributeEditorPanel(project, target="edge", parent=self)
        layout.addWidget(self.editor, 1)

        self.upscale_btn = QPushButton("Skaluj / Powiększ rozdzielczość...")
        self.upscale_btn.setMinimumHeight(32)
        self.upscale_btn.clicked.connect(self.upscaleRequested.emit)
        layout.addWidget(self.upscale_btn)

        self.save_btn = QPushButton("Zapisz pełną mapę (.zip)...")
        self.save_btn.setProperty("accent", "primary")
        self.save_btn.setMinimumHeight(36)
        self.save_btn.clicked.connect(self.saveRequested.emit)
        layout.addWidget(self.save_btn)
