"""Główne okno aplikacji WorldPainter łączące wszystkie 4 etapy pracy."""

from __future__ import annotations

from pathlib import Path
from typing import Optional
import numpy as np
from PIL import Image
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QAction, QKeyEvent, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QAbstractSpinBox,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSlider,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from ..canvas_ops import (
    CanvasHistory,
    auto_fill_enclosed_outline_if_needed,
    fill_full_canvas_rect,
)
from ..extraction import ExtractionSummary, extract_map_graph
from ..models import WorldMapProject
from ..storage import import_background_png, load_project_zip, save_project_zip
from ..upscale import UpscaleMode, upscale_project
from .map_canvas import MapCanvas, StageId
from .stage_borders import StageBordersPanel
from .stage_edges import StageEdgesPanel
from .stage_outline import StageOutlinePanel
from .stage_provinces import StageProvincesPanel


class UpscaleMapDialog(QDialog):
    """Dialog zmiany rozdzielczości / upscalingu mapy."""

    def __init__(self, current_w: int, current_h: int, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Skaluj / Powiększ mapę")
        self.setMinimumWidth(380)
        self._orig_w = max(1, current_w)
        self._orig_h = max(1, current_h)
        self._syncing = False

        layout = QVBoxLayout(self)
        layout.setSpacing(8)

        cur_lbl = QLabel(f"Obecna rozdzielczość: {current_w} × {current_h} px")
        cur_lbl.setStyleSheet("font-weight: 600;")
        layout.addWidget(cur_lbl)

        mult_row = QHBoxLayout()
        mult_row.addWidget(QLabel("Szybki mnożnik:"))
        for factor in (2, 4, 5, 10):
            btn = QPushButton(f"×{factor}")
            btn.clicked.connect(lambda checked=False, f=factor: self._apply_multiplier(f))
            mult_row.addWidget(btn)
        layout.addLayout(mult_row)

        form = QFormLayout()
        self.width_spin = QSpinBox()
        self.width_spin.setRange(64, 8192)
        self.width_spin.setValue(min(8192, max(64, current_w * 2)))
        self.width_spin.setSuffix(" px")

        self.height_spin = QSpinBox()
        self.height_spin.setRange(64, 8192)
        self.height_spin.setValue(min(8192, max(64, current_h * 2)))
        self.height_spin.setSuffix(" px")

        self.keep_ratio_cb = QCheckBox("Zachowaj proporcje")
        self.keep_ratio_cb.setChecked(True)

        self.mode_combo = QComboBox()
        self.mode_combo.addItem("Gładkie krawędzie — bez schodków (zalecane)", "smooth")
        self.mode_combo.addItem("Pikselowy — dokładne powielenie pikseli (Nearest)", "nearest")

        self.thickness_spin = QSpinBox()
        self.thickness_spin.setRange(1, 20)
        self.thickness_spin.setValue(2)
        self.thickness_spin.setSuffix(" px")

        form.addRow("Nowa szerokość:", self.width_spin)
        form.addRow("Nowa wysokość:", self.height_spin)
        form.addRow("", self.keep_ratio_cb)
        form.addRow("Metoda skalowania:", self.mode_combo)
        form.addRow("Grubość granic po powiększeniu:", self.thickness_spin)
        layout.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Zastosuj")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Anuluj")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self.width_spin.valueChanged.connect(self._on_width_changed)
        self.height_spin.valueChanged.connect(self._on_height_changed)
        self.mode_combo.currentIndexChanged.connect(self._sync_thickness_enabled)
        self._sync_thickness_enabled()

    def _apply_multiplier(self, factor: int) -> None:
        self._syncing = True
        self.width_spin.setValue(min(8192, max(64, self._orig_w * factor)))
        self.height_spin.setValue(min(8192, max(64, self._orig_h * factor)))
        self._syncing = False

    def _on_width_changed(self, new_w: int) -> None:
        if self._syncing or not self.keep_ratio_cb.isChecked():
            return
        self._syncing = True
        new_h = int(round(new_w * self._orig_h / self._orig_w))
        self.height_spin.setValue(min(8192, max(64, new_h)))
        self._syncing = False

    def _on_height_changed(self, new_h: int) -> None:
        if self._syncing or not self.keep_ratio_cb.isChecked():
            return
        self._syncing = True
        new_w = int(round(new_h * self._orig_w / self._orig_h))
        self.width_spin.setValue(min(8192, max(64, new_w)))
        self._syncing = False

    def _sync_thickness_enabled(self) -> None:
        self.thickness_spin.setEnabled(self.mode_combo.currentData() == "smooth")

    def selected_mode(self) -> UpscaleMode:
        return self.mode_combo.currentData()


class NewMapDialog(QDialog):
    """Dialog tworzenia nowej mapy (wymiary płótna oraz opcjonalny prostokąt początkowy)."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Nowa mapa")
        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.width_spin = QSpinBox()
        self.width_spin.setRange(64, 8192)
        self.width_spin.setValue(1024)
        self.width_spin.setSuffix(" px")

        self.height_spin = QSpinBox()
        self.height_spin.setRange(64, 8192)
        self.height_spin.setValue(768)
        self.height_spin.setSuffix(" px")

        self.fill_rect_cb = QCheckBox("Wypełnij całe płótno jako aktywny obszar mapy")
        self.fill_rect_cb.setChecked(False)

        form.addRow("Szerokość:", self.width_spin)
        form.addRow("Wysokość:", self.height_spin)
        layout.addLayout(form)
        layout.addWidget(self.fill_rect_cb)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Utwórz")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Anuluj")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)


class MainWindow(QMainWindow):
    """Główne okno WorldPainter."""

    def __init__(self, initial_zip: Optional[str | Path] = None) -> None:
        super().__init__()
        self.setWindowTitle("WorldPainter — Edytor map i prowincji")
        self.resize(1380, 860)

        self.project = WorldMapProject.create_blank(1024, 768, fill_full_outline=False)
        self.history = CanvasHistory(max_steps=60)
        self.current_zip_path: Optional[Path] = None
        self.current_stage: StageId = 1
        self._painting_single_province: Optional[int] = None

        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # --- Górny pasek akcji pliku i podkładu ---
        top_bar = QFrame()
        top_bar.setObjectName("TopBar")
        top_layout = QHBoxLayout(top_bar)
        top_layout.setContentsMargins(6, 4, 6, 4)
        top_layout.setSpacing(4)

        self.new_btn = QPushButton("Nowa mapa")
        self.load_btn = QPushButton("Wczytaj (.zip)")
        self.save_btn = QPushButton("Zapisz (.zip)")
        self.save_btn.setProperty("accent", "primary")
        self.upscale_btn = QPushButton("Skaluj / Powiększ...")
        self.import_bg_btn = QPushButton("Importuj tło PNG")

        self.bg_visible_cb = QCheckBox("Tło PNG")
        self.bg_visible_cb.setChecked(True)
        self.bg_visible_cb.setEnabled(False)

        self.white_opacity_lbl = QLabel("Krycie terenu: 100%")
        self.white_opacity_slider = QSlider(Qt.Orientation.Horizontal)
        self.white_opacity_slider.setRange(10, 100)
        self.white_opacity_slider.setValue(100)
        self.white_opacity_slider.setFixedWidth(100)

        self.undo_btn = QPushButton("Cofnij")
        self.redo_btn = QPushButton("Ponów")
        self.fit_btn = QPushButton("Dopasuj widok")

        top_layout.addWidget(self.new_btn)
        top_layout.addWidget(self.load_btn)
        top_layout.addWidget(self.save_btn)
        top_layout.addWidget(self.upscale_btn)
        top_layout.addSpacing(8)
        top_layout.addWidget(self.import_bg_btn)
        top_layout.addWidget(self.bg_visible_cb)
        top_layout.addWidget(self.white_opacity_lbl)
        top_layout.addWidget(self.white_opacity_slider)
        top_layout.addStretch(1)
        top_layout.addWidget(self.undo_btn)
        top_layout.addWidget(self.redo_btn)
        top_layout.addWidget(self.fit_btn)
        root.addWidget(top_bar)

        # --- Pasek 4 etapów ---
        stage_bar = QFrame()
        stage_bar.setObjectName("StageBar")
        stage_layout = QHBoxLayout(stage_bar)
        stage_layout.setContentsMargins(6, 4, 6, 4)
        stage_layout.setSpacing(4)

        self.stage_buttons: dict[StageId, QPushButton] = {}
        stage_titles: list[tuple[StageId, str]] = [
            (1, "1. Obrys mapy"),
            (2, "2. Granice prowincji"),
            (3, "3. Edytor prowincji (Wierzchołki)"),
            (4, "4. Edytor granic (Krawędzie)"),
        ]
        for sid, title in stage_titles:
            btn = QPushButton(title)
            btn.setMinimumHeight(28)
            btn.clicked.connect(lambda checked=False, s=sid: self.switch_stage(s))
            self.stage_buttons[sid] = btn
            stage_layout.addWidget(btn, 1)
        root.addWidget(stage_bar)

        # --- Obszar roboczy: Płótno + Panel boczny ---
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setHandleWidth(2)
        self.canvas = MapCanvas(self.project, self.history, self)
        splitter.addWidget(self.canvas)

        side_frame = QFrame()
        side_frame.setObjectName("SidePanel")
        side_frame.setMinimumWidth(330)
        side_frame.setMaximumWidth(450)
        side_layout = QVBoxLayout(side_frame)
        side_layout.setContentsMargins(4, 4, 4, 4)

        self.side_stack = QStackedWidget()
        self.stage1_panel = StageOutlinePanel(self)
        self.stage2_panel = StageBordersPanel(self)
        self.stage3_panel = StageProvincesPanel(self.project, self)
        self.stage4_panel = StageEdgesPanel(self.project, self)

        self.side_stack.addWidget(self.stage1_panel)
        self.side_stack.addWidget(self.stage2_panel)
        self.side_stack.addWidget(self.stage3_panel)
        self.side_stack.addWidget(self.stage4_panel)
        side_layout.addWidget(self.side_stack)
        splitter.addWidget(side_frame)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 0)
        root.addWidget(splitter, 1)

        # --- Pasek statusu w stylu MS Paint ---
        self.coords_lbl = QLabel("0, 0 px")
        self.dims_lbl = QLabel(f"{self.project.width} × {self.project.height} px")
        self.zoom_lbl = QLabel(f"{int(round(self.canvas.zoom * 100))}%")
        self.summary_lbl = QLabel("Gotowy. Etap 1: narysuj obrys mapy lub wybierz prostokąt.")
        self.statusBar().addWidget(self.summary_lbl, 1)
        self.statusBar().addPermanentWidget(self.coords_lbl)
        self.statusBar().addPermanentWidget(self.dims_lbl)
        self.statusBar().addPermanentWidget(self.zoom_lbl)

        self._connect_signals()
        self._setup_shortcuts()
        self._refresh_stage_buttons()
        self._sync_history_buttons()

        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)

        if initial_zip is not None:
            self.load_project(initial_zip)

    def _is_text_input_focused(self) -> bool:
        fw = QApplication.focusWidget()
        if fw is None:
            return False
        return isinstance(
            fw,
            (QLineEdit, QTextEdit, QPlainTextEdit, QAbstractSpinBox, QComboBox, QAbstractItemView),
        )

    def eventFilter(self, obj, event) -> bool:
        etype = event.type()
        if etype == QEvent.Type.WindowDeactivate and obj is self:
            self.canvas.stop_keyboard_pan()
            return False
        if etype in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
            if isinstance(obj, QWidget) and obj.window() is self:
                if self._is_text_input_focused():
                    return False
                if isinstance(event, QKeyEvent):
                    if etype == QEvent.Type.KeyPress:
                        if self.canvas.handle_pan_key_press(
                            event.key(), event.modifiers(), event.isAutoRepeat()
                        ):
                            return True
                    else:
                        if self.canvas.handle_pan_key_release(
                            event.key(), event.isAutoRepeat()
                        ):
                            return True
        return super().eventFilter(obj, event)

    def closeEvent(self, event) -> None:
        self.canvas.stop_keyboard_pan()
        app = QApplication.instance()
        if app is not None:
            app.removeEventFilter(self)
        super().closeEvent(event)

    def _connect_signals(self) -> None:
        self.new_btn.clicked.connect(self._on_new_map_dialog)
        self.load_btn.clicked.connect(lambda: self.load_project(None))
        self.save_btn.clicked.connect(lambda: self.save_project(None))
        self.upscale_btn.clicked.connect(self._on_upscale_dialog)
        self.import_bg_btn.clicked.connect(lambda: self.import_background(None))
        self.bg_visible_cb.toggled.connect(self._on_bg_visible_toggled)
        self.white_opacity_slider.valueChanged.connect(self._on_white_opacity_changed)
        self.undo_btn.clicked.connect(self.undo)
        self.redo_btn.clicked.connect(self.redo)
        self.fit_btn.clicked.connect(self.canvas.fit_to_view)

        self.canvas.drawingCommitted.connect(self._on_drawing_committed)
        self.canvas.cursorMoved.connect(self._on_cursor_moved)
        self.canvas.zoomChanged.connect(self._on_zoom_changed)

        # Etap 1
        self.stage1_panel.toolChanged.connect(self._on_stage1_tool_changed)
        self.stage1_panel.rectModeChanged.connect(self._on_stage1_rect_mode_changed)
        self.stage1_panel.brushSizeChanged.connect(self._on_brush_size_changed)
        self.stage1_panel.fillFullCanvasRequested.connect(self.fill_full_outline)
        self.stage1_panel.clearOutlineRequested.connect(self.clear_outline)
        self.stage1_panel.nextStageRequested.connect(lambda: self.switch_stage(2))

        # Etap 2
        self.stage2_panel.colorChanged.connect(self._on_stage2_color_changed)
        self.stage2_panel.toolChanged.connect(self._on_stage2_tool_changed)
        self.stage2_panel.brushSizeChanged.connect(self._on_brush_size_changed)
        self.stage2_panel.brushShapeChanged.connect(self._on_brush_shape_changed)
        self.stage2_panel.leakPreviewToggled.connect(self._on_leak_preview_toggled)
        self.stage2_panel.extractionSettingsChanged.connect(self._on_extraction_settings_changed)
        self.stage2_panel.extractAndNextRequested.connect(lambda: self.switch_stage(3))

        # Etap 3 (Prowincje)
        p_ed = self.stage3_panel.editor
        self.canvas.provinceSelectionChanged.connect(p_ed.set_selection)
        self.canvas.paintItemRequested.connect(self._on_canvas_paint_item)
        p_ed.selectionRequested.connect(self._on_province_selection_requested)
        p_ed.cursorModeChanged.connect(self._on_graph_cursor_mode_changed)
        p_ed.colorAttributeChanged.connect(self._on_province_color_attr_changed)
        p_ed.graphOverlayToggled.connect(self._on_graph_overlay_toggled)
        p_ed.labelsToggled.connect(self._on_labels_toggled)
        p_ed.attributesChanged.connect(self._on_attributes_changed)
        self.stage3_panel.nextStageRequested.connect(lambda: self.switch_stage(4))

        # Etap 4 (Granice)
        e_ed = self.stage4_panel.editor
        self.canvas.edgeSelectionChanged.connect(e_ed.set_selection)
        e_ed.selectionRequested.connect(self._on_edge_selection_requested)
        e_ed.cursorModeChanged.connect(self._on_graph_cursor_mode_changed)
        e_ed.colorAttributeChanged.connect(self._on_edge_color_attr_changed)
        e_ed.graphOverlayToggled.connect(self._on_graph_overlay_toggled)
        e_ed.labelsToggled.connect(self._on_labels_toggled)
        e_ed.attributesChanged.connect(self._on_attributes_changed)
        self.stage4_panel.upscaleRequested.connect(self._on_upscale_dialog)
        self.stage4_panel.saveRequested.connect(lambda: self.save_project(None))

    def _setup_shortcuts(self) -> None:
        QShortcut(QKeySequence.StandardKey.Undo, self, activated=self.undo)
        QShortcut(QKeySequence.StandardKey.Redo, self, activated=self.redo)
        QShortcut(QKeySequence("Ctrl+Y"), self, activated=self.redo)
        QShortcut(QKeySequence.StandardKey.Save, self, activated=lambda: self.save_project(None))
        QShortcut(QKeySequence.StandardKey.Open, self, activated=lambda: self.load_project(None))
        bg_act = QAction(self)
        bg_act.setShortcut(QKeySequence("B"))
        bg_act.triggered.connect(self._toggle_bg_shortcut)
        self.addAction(bg_act)

    def _toggle_bg_shortcut(self) -> None:
        if self.bg_visible_cb.isEnabled():
            self.bg_visible_cb.toggle()

    def _refresh_stage_buttons(self) -> None:
        for sid, btn in self.stage_buttons.items():
            btn.setProperty("stage", "active" if sid == self.current_stage else "inactive")
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        self.side_stack.setCurrentIndex(self.current_stage - 1)

    def _sync_history_buttons(self) -> None:
        self.undo_btn.setEnabled(self.history.can_undo)
        self.redo_btn.setEnabled(self.history.can_redo)

    def _on_drawing_committed(self) -> None:
        self._sync_history_buttons()
        self.summary_lbl.setText("Zmodyfikowano rysunek (oczekuje na ponowne wydzielenie prowincji).")

    def _on_cursor_moved(self, x: int, y: int, ctx: str) -> None:
        self.coords_lbl.setText(f"{x}, {y} px | {ctx}" if ctx else f"{x}, {y} px")

    def _on_zoom_changed(self, zoom: float) -> None:
        self.zoom_lbl.setText(f"{int(round(zoom * 100))}%")

    def _on_stage1_tool_changed(self, tool: str) -> None:
        self.canvas.stage1_tool = tool
        self.canvas._poly_points.clear()
        self.canvas.update()

    def _on_stage1_rect_mode_changed(self, mode: str) -> None:
        self.canvas.stage1_rect_mode = mode  # type: ignore[assignment]

    def _on_stage2_color_changed(self, col: int) -> None:
        self.canvas.stage2_color = col

    def _on_stage2_tool_changed(self, tool: str) -> None:
        self.canvas.stage2_tool = tool
        self.canvas._poly_points.clear()
        self.canvas.update()

    def _on_brush_size_changed(self, sz: int) -> None:
        self.canvas.brush_size = sz

    def _on_brush_shape_changed(self, shp: str) -> None:
        self.canvas.brush_shape = shp  # type: ignore[assignment]

    def _on_leak_preview_toggled(self, enabled: bool) -> None:
        self.canvas.leak_preview_enabled = enabled
        self.canvas.rebuild_display_image()

    def _on_extraction_settings_changed(self, min_area: int, max_border: int) -> None:
        self.project.extraction_settings.min_province_area_px = min_area
        self.project.extraction_settings.max_border_thickness_px = max_border
        self.project.drawing_dirty = True

    def _on_bg_visible_toggled(self, visible: bool) -> None:
        self.canvas.show_background = visible
        self.canvas.rebuild_display_image()

    def _on_white_opacity_changed(self, value: int) -> None:
        self.white_opacity_lbl.setText(f"Krycie terenu: {value}%")
        self.canvas.white_opacity = value / 100.0
        self.canvas.rebuild_display_image()

    def _on_canvas_paint_item(self, item_id: object) -> None:
        if self.current_stage == 3:
            self._painting_single_province = int(item_id)  # type: ignore[arg-type]
            try:
                self.stage3_panel.editor.apply_paint_to_item(item_id)
            finally:
                self._painting_single_province = None
        elif self.current_stage == 4:
            self.stage4_panel.editor.apply_paint_to_item(item_id)

    def _on_province_selection_requested(self, ids: list) -> None:
        self.canvas.selected_provinces = set(ids)
        self.stage3_panel.editor.set_selection(ids)
        self.canvas.update()

    def _on_edge_selection_requested(self, ids: list) -> None:
        self.canvas.selected_edges = set(ids)
        self.stage4_panel.editor.set_selection(ids)
        self.canvas.update()

    def _on_graph_cursor_mode_changed(self, mode: str) -> None:
        self.canvas.graph_cursor_mode = mode  # type: ignore[assignment]

    def _on_province_color_attr_changed(self, key: object) -> None:
        self.canvas.province_color_attr = key  # type: ignore[assignment]
        self.canvas.rebuild_display_image()

    def _on_edge_color_attr_changed(self, key: object) -> None:
        self.canvas.edge_color_attr = key  # type: ignore[assignment]
        self.canvas.update()

    def _on_graph_overlay_toggled(self, checked: bool) -> None:
        # Synchronizuj oba panele Etapu 3 i 4
        self.stage3_panel.editor.show_graph_cb.blockSignals(True)
        self.stage4_panel.editor.show_graph_cb.blockSignals(True)
        self.stage3_panel.editor.show_graph_cb.setChecked(checked)
        self.stage4_panel.editor.show_graph_cb.setChecked(checked)
        self.stage3_panel.editor.show_graph_cb.blockSignals(False)
        self.stage4_panel.editor.show_graph_cb.blockSignals(False)
        self.canvas.show_graph_overlay = checked
        self.canvas.update()

    def _on_labels_toggled(self, checked: bool) -> None:
        self.stage3_panel.editor.show_labels_cb.blockSignals(True)
        self.stage4_panel.editor.show_labels_cb.blockSignals(True)
        self.stage3_panel.editor.show_labels_cb.setChecked(checked)
        self.stage4_panel.editor.show_labels_cb.setChecked(checked)
        self.stage3_panel.editor.show_labels_cb.blockSignals(False)
        self.stage4_panel.editor.show_labels_cb.blockSignals(False)
        self.canvas.show_labels = checked
        self.canvas.update()

    def _on_attributes_changed(self) -> None:
        if self._painting_single_province is not None:
            self.canvas.update_province_display(self._painting_single_province)
        else:
            self.canvas.rebuild_display_image()

    # --- Akcje wysokopoziomowe (testowalne także bez modali) ---

    def fill_full_outline(self) -> None:
        before = self.project.stage1_canvas.copy()
        bbox = fill_full_canvas_rect(self.project.stage1_canvas, 1)
        if self.history.push_diff("stage1", before, self.project.stage1_canvas, bbox=bbox):
            self.project.drawing_dirty = True
            self.canvas.rebuild_display_image()
            self._sync_history_buttons()
            self.summary_lbl.setText("Ustawiono obrys mapy na całe płótno.")

    def clear_outline(self) -> None:
        before = self.project.stage1_canvas.copy()
        self.project.stage1_canvas[:] = 0
        if self.history.push_diff("stage1", before, self.project.stage1_canvas):
            self.project.drawing_dirty = True
            self.canvas.rebuild_display_image()
            self._sync_history_buttons()
            self.summary_lbl.setText("Wyczyszczono obrys mapy.")

    def undo(self) -> None:
        if self.current_stage not in (1, 2):
            return
        layer = self.history.undo(self.project.stage1_canvas, self.project.border_mask)
        if layer is not None:
            self.project.drawing_dirty = True
            self.canvas.rebuild_display_image()
            self._sync_history_buttons()
            self.summary_lbl.setText("Cofnięto ostatnią operację rysunkową.")

    def redo(self) -> None:
        if self.current_stage not in (1, 2):
            return
        layer = self.history.redo(self.project.stage1_canvas, self.project.border_mask)
        if layer is not None:
            self.project.drawing_dirty = True
            self.canvas.rebuild_display_image()
            self._sync_history_buttons()
            self.summary_lbl.setText("Ponowiono operację rysunkową.")

    def switch_stage(self, target_stage: StageId) -> Optional[ExtractionSummary]:
        summary: Optional[ExtractionSummary] = None
        if target_stage >= 2 and self.current_stage == 1:
            before = self.project.stage1_canvas.copy()
            filled = auto_fill_enclosed_outline_if_needed(self.project.stage1_canvas)
            if filled:
                self.history.push_diff("stage1", before, self.project.stage1_canvas)
                self.project.drawing_dirty = True
                self._sync_history_buttons()

        if target_stage in (3, 4):
            if self.project.drawing_dirty or (
                not self.project.provinces
                and np.any(self.project.outline_mask & (self.project.border_mask == 1))
            ):
                summary = extract_map_graph(self.project, preserve_existing=True)
                self.summary_lbl.setText(
                    f"Wydzielono prowincje: {summary.province_count} | "
                    f"Granice (krawędzie): {summary.edge_count} | "
                    f"Zachowane ID: {summary.preserved_province_ids}"
                )
            self.stage3_panel.editor.refresh_all()
            self.stage4_panel.editor.refresh_all()

        self.current_stage = target_stage
        self.canvas.set_stage(target_stage)
        if target_stage == 3:
            self.canvas.graph_cursor_mode = (
                "paint" if self.stage3_panel.editor.mode_paint_btn.isChecked() else "select"
            )
            self.stage3_panel.editor.set_selection(sorted(self.canvas.selected_provinces))
        elif target_stage == 4:
            self.canvas.graph_cursor_mode = (
                "paint" if self.stage4_panel.editor.mode_paint_btn.isChecked() else "select"
            )
            self.stage4_panel.editor.set_selection(sorted(self.canvas.selected_edges))

        self._refresh_stage_buttons()
        return summary

    def create_new_map(self, width: int, height: int, fill_full_outline: bool = False) -> None:
        self.project = WorldMapProject.create_blank(
            width=width,
            height=height,
            fill_full_outline=fill_full_outline,
        )
        self.history.clear()
        self.current_zip_path = None
        self.bg_visible_cb.setEnabled(False)
        self.white_opacity_slider.setValue(100)
        self._bind_project_to_ui()
        self.switch_stage(1)
        self.summary_lbl.setText(f"Utworzono nową mapę {width}×{height} px.")

    def _on_new_map_dialog(self) -> None:
        dlg = NewMapDialog(self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.create_new_map(
                dlg.width_spin.value(),
                dlg.height_spin.value(),
                fill_full_outline=dlg.fill_rect_cb.isChecked(),
            )

    def _bind_project_to_ui(self) -> None:
        self.canvas.set_project(self.project)
        self.stage2_panel.sync_from_project(
            self.project.extraction_settings.min_province_area_px,
            self.project.extraction_settings.max_border_thickness_px,
        )
        self.stage3_panel.editor.set_project(self.project)
        self.stage4_panel.editor.set_project(self.project)
        self.dims_lbl.setText(f"{self.project.width} × {self.project.height} px")
        self._sync_history_buttons()

    def upscale_map(
        self,
        target_width: int,
        target_height: int,
        mode: UpscaleMode = "smooth",
        border_thickness_px: int = 2,
    ) -> bool:
        try:
            scaled = upscale_project(
                self.project,
                target_width=target_width,
                target_height=target_height,
                mode=mode,
                border_thickness_px=border_thickness_px,
            )
        except ValueError as exc:
            QMessageBox.warning(self, "Błąd skalowania mapy", str(exc))
            return False

        old_w, old_h = self.project.width, self.project.height
        self.project = scaled
        self.history.clear()
        self.canvas.stage = self.current_stage
        self._bind_project_to_ui()
        self.stage3_panel.editor.refresh_all()
        self.stage4_panel.editor.refresh_all()
        self.summary_lbl.setText(
            f"Przeskalowano mapę: {old_w}×{old_h} → {scaled.width}×{scaled.height} px "
            f"({len(scaled.provinces)} prowincji, {len(scaled.edges)} granic)."
        )
        return True

    def _on_upscale_dialog(self) -> None:
        dlg = UpscaleMapDialog(self.project.width, self.project.height, parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.upscale_map(
                dlg.width_spin.value(),
                dlg.height_spin.value(),
                mode=dlg.selected_mode(),
                border_thickness_px=dlg.thickness_spin.value(),
            )

    def import_background(
        self,
        path: Optional[str | Path] = None,
        resize_canvas: Optional[bool] = None,
    ) -> bool:
        if path is None:
            selected, _ = QFileDialog.getOpenFileName(
                self,
                "Importuj istniejącą mapę PNG jako tło",
                "",
                "Obrazy PNG (*.png);;Wszystkie obrazy (*.png *.jpg *.jpeg *.bmp)",
            )
            if not selected:
                return False
            path = selected

        rgba = import_background_png(path)
        bg_h, bg_w = rgba.shape[0], rgba.shape[1]

        if bg_w != self.project.width or bg_h != self.project.height:
            do_resize = resize_canvas
            if do_resize is None:
                ans = QMessageBox.question(
                    self,
                    "Wymiary obrazu różnią się od płótna",
                    f"Importowany obraz ma wymiary {bg_w}×{bg_h} px, a obecne płótno {self.project.width}×{self.project.height} px.\n\n"
                    "Czy dopasować wymiary płótna do obrazu PNG? (Wybierz 'Nie', aby przeskalować tło do bieżącego płótna).",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                )
                do_resize = ans == QMessageBox.StandardButton.Yes

            if do_resize:
                has_any_draw = bool(np.any(self.project.stage1_canvas != 0))
                self.project = WorldMapProject.create_blank(
                    width=bg_w,
                    height=bg_h,
                    fill_full_outline=not has_any_draw,
                )
                self.history.clear()
                self._bind_project_to_ui()
            else:
                im = Image.fromarray(rgba, mode="RGBA").resize(
                    (self.project.width, self.project.height),
                    Image.Resampling.BILINEAR,
                )
                rgba = np.ascontiguousarray(np.asarray(im, dtype=np.uint8))

        self.project.background_rgba = rgba
        self.bg_visible_cb.setEnabled(True)
        self.bg_visible_cb.setChecked(True)
        self.canvas.show_background = True
        # Domyślnie lekko półprzezroczysta biel, by tło PNG było od razu dobrze widoczne
        if self.white_opacity_slider.value() > 60:
            self.white_opacity_slider.setValue(38)
        else:
            self.canvas.rebuild_display_image()
        self.summary_lbl.setText(f"Zaimportowano tło PNG ({bg_w}×{bg_h} px).")
        return True

    def save_project(self, path: Optional[str | Path] = None) -> bool:
        interactive = path is None
        if path is None:
            default_name = str(self.current_zip_path) if self.current_zip_path else "mapa.zip"
            selected, _ = QFileDialog.getSaveFileName(
                self,
                "Zapisz mapę WorldPainter (.zip)",
                default_name,
                "Paczka mapy (*.zip)",
            )
            if not selected:
                return False
            path = selected

        out_path = Path(path)
        if out_path.suffix.lower() != ".zip":
            out_path = out_path.with_suffix(".zip")

        if self.current_stage == 1:
            auto_fill_enclosed_outline_if_needed(self.project.stage1_canvas)

        save_project_zip(self.project, out_path)
        self.current_zip_path = out_path
        self.stage3_panel.editor.refresh_all()
        self.stage4_panel.editor.refresh_all()
        self.canvas.rebuild_display_image()
        self.summary_lbl.setText(
            f"Zapisano mapę do {out_path.name} "
            f"({len(self.project.provinces)} prowincji, {len(self.project.edges)} granic)."
        )
        if interactive:
            self.setWindowTitle(f"WorldPainter — {out_path.name}")
        return True

    def load_project(self, path: Optional[str | Path] = None) -> bool:
        if path is None:
            selected, _ = QFileDialog.getOpenFileName(
                self,
                "Wczytaj mapę WorldPainter (.zip)",
                "",
                "Paczka mapy (*.zip)",
            )
            if not selected:
                return False
            path = selected

        in_path = Path(path)
        try:
            loaded = load_project_zip(in_path)
        except Exception as exc:
            QMessageBox.critical(self, "Błąd wczytywania mapy", str(exc))
            return False

        self.project = loaded
        self.history.clear()
        self.current_zip_path = in_path
        has_bg = loaded.background_rgba is not None
        self.bg_visible_cb.setEnabled(has_bg)
        self.bg_visible_cb.setChecked(has_bg)
        self.canvas.show_background = has_bg
        self.white_opacity_slider.setValue(45 if has_bg else 100)
        self._bind_project_to_ui()

        target_stage: StageId = 3 if loaded.provinces else (2 if np.any(loaded.outline_mask) else 1)
        self.switch_stage(target_stage)
        self.setWindowTitle(f"WorldPainter — {in_path.name}")
        self.summary_lbl.setText(
            f"Wczytano {in_path.name} ({len(loaded.provinces)} prowincji, {len(loaded.edges)} granic)."
        )
        return True
