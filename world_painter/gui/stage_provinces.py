"""Panel boczny Etapu 3: Edytor prowincji (wierzchołków grafu)."""

from __future__ import annotations

from typing import Optional
from PySide6.QtCore import Signal
from PySide6.QtWidgets import QPushButton, QVBoxLayout, QWidget

from ..models import WorldMapProject
from .attribute_widgets import GraphAttributeEditorPanel


class StageProvincesPanel(QWidget):
    """Opakowuje edytor atrybutów prowincji z przejściem do edytora granic."""

    nextStageRequested = Signal()

    def __init__(self, project: WorldMapProject, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        self.editor = GraphAttributeEditorPanel(project, target="province", parent=self)
        layout.addWidget(self.editor, 1)

        self.next_btn = QPushButton("Dalej: Edytor granic (Krawędzie) →")
        self.next_btn.setProperty("accent", "primary")
        self.next_btn.setMinimumHeight(38)
        self.next_btn.clicked.connect(self.nextStageRequested.emit)
        layout.addWidget(self.next_btn)
