"""Uniwersalny panel tworzenia i edycji atrybutów prowincji (wierzchołków) oraz granic (krawędzi)."""

from __future__ import annotations

from typing import Any, Literal, Optional
from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from ..models import (
    AttributeDef,
    AttributeKind,
    AttributeTarget,
    WorldMapProject,
    coerce_attribute_value,
    pick_default_option_color,
)
from .theme import hex_to_rgb

KIND_LABELS: dict[AttributeKind, str] = {
    "enum": "Lista opcji (enum)",
    "number": "Liczba",
    "text": "Tekst",
    "boolean": "Tak / Nie (boolean)",
}


def _apply_swatch_style(btn: QPushButton, hex_color: str) -> None:
    btn.setStyleSheet(
        f"background-color: {hex_color}; border: 1px solid #444444; border-radius: 0px; padding: 0px;"
    )


def _make_swatch_button(hex_color: str, tooltip: str, on_click) -> QPushButton:
    btn = QPushButton("")
    btn.setFixedSize(24, 18)
    btn.setToolTip(tooltip)
    btn.setCursor(Qt.CursorShape.PointingHandCursor)
    _apply_swatch_style(btn, hex_color)
    btn.clicked.connect(on_click)
    return btn


class _NumberIntensityBar(QWidget):
    """Prostokątny pasek gradientu intensywności (alfa nad bielą) dla atrybutów liczbowych."""

    def __init__(self, base_hex: str, min_text: str, max_text: str, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.base_hex = base_hex
        self.min_text = min_text
        self.max_text = max_text
        self.setFixedHeight(32)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        br, bg, bb = hex_to_rgb(self.base_hex)
        bar_rect = QRectF(1, 1, max(10, self.width() - 2), 14)

        low_r = int(round(255.0 * 0.92 + br * 0.08))
        low_g = int(round(255.0 * 0.92 + bg * 0.08))
        low_b = int(round(255.0 * 0.92 + bb * 0.08))

        grad = QLinearGradient(bar_rect.left(), 0, bar_rect.right(), 0)
        grad.setColorAt(0.0, QColor(low_r, low_g, low_b))
        grad.setColorAt(1.0, QColor(br, bg, bb))

        painter.fillRect(bar_rect, grad)
        painter.setPen(QPen(QColor(136, 136, 136), 1.0))
        painter.drawRect(bar_rect)

        painter.setPen(QColor(60, 60, 60))
        text_rect = QRectF(1, 17, max(10, self.width() - 2), 14)
        painter.drawText(text_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self.min_text)
        painter.drawText(text_rect, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, self.max_text)
        painter.end()


class AttributeDefDialog(QDialog):
    """Dialog tworzenia lub edycji definicji atrybutu przez użytkownika."""

    def __init__(
        self,
        target: AttributeTarget,
        existing: Optional[AttributeDef] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.target = target
        self.existing = existing
        self.setWindowTitle("Edytuj atrybut" if existing else "Nowy atrybut")
        self.setMinimumWidth(420)

        self._option_colors: dict[str, str] = dict(existing.option_colors) if existing else {}

        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.name_edit = QLineEdit(existing.key if existing else "")
        self.name_edit.setPlaceholderText(
            "np. typ, populacja, teren" if target == "province" else "np. typ, koszt_ruchu, przeprawa"
        )
        form.addRow("Nazwa atrybutu:", self.name_edit)

        self.kind_combo = QComboBox()
        for kind, label in KIND_LABELS.items():
            self.kind_combo.addItem(label, kind)
        if existing:
            idx = self.kind_combo.findData(existing.kind)
            if idx >= 0:
                self.kind_combo.setCurrentIndex(idx)
        form.addRow("Typ wartości:", self.kind_combo)
        layout.addLayout(form)

        # Sekcja opcji dla typu enum
        self.enum_box = QGroupBox("Opcje listy (enum)")
        enum_layout = QVBoxLayout(self.enum_box)
        self.options_list = QListWidget()
        self.options_list.setMaximumHeight(130)
        enum_layout.addWidget(self.options_list)

        add_row = QHBoxLayout()
        self.new_opt_edit = QLineEdit()
        self.new_opt_edit.setPlaceholderText("Wpisz opcję (np. Ląd, Morze, Brzeg)...")
        self.add_opt_btn = QPushButton("Dodaj opcję")
        self.color_opt_btn = QPushButton("Kolor...")
        self.del_opt_btn = QPushButton("Usuń")
        add_row.addWidget(self.new_opt_edit, 1)
        add_row.addWidget(self.add_opt_btn)
        add_row.addWidget(self.color_opt_btn)
        add_row.addWidget(self.del_opt_btn)
        enum_layout.addLayout(add_row)
        layout.addWidget(self.enum_box)

        # Sekcja koloru intensywności dla typu number
        self._option_colors.setdefault("base", "#000000")
        self.number_color_box = QGroupBox("Kolor podświetlenia (intensywność)")
        num_col_layout = QHBoxLayout(self.number_color_box)
        self.num_swatch_btn = _make_swatch_button(
            self._option_colors.get("base", "#000000"),
            "Kliknij, aby wybrać kolor bazowy intensywności",
            self._on_pick_number_color,
        )
        self.num_color_btn = QPushButton("Wybierz kolor...")
        self.num_color_btn.clicked.connect(self._on_pick_number_color)
        num_info = QLabel("Domyślnie czarny (jasność)")
        num_info.setProperty("muted", "true")
        num_col_layout.addWidget(self.num_swatch_btn)
        num_col_layout.addWidget(self.num_color_btn)
        num_col_layout.addWidget(num_info, 1)
        layout.addWidget(self.number_color_box)

        # Sekcja kolorów Tak / Nie dla typu boolean
        self._option_colors.setdefault("true", "#2e9c5a")
        self._option_colors.setdefault("false", "#c94040")
        self.bool_color_box = QGroupBox("Kolory podświetlenia (Tak / Nie)")
        bool_col_layout = QHBoxLayout(self.bool_color_box)
        self.bool_true_swatch = _make_swatch_button(
            self._option_colors.get("true", "#2e9c5a"),
            "Kolor dla Tak",
            lambda: self._on_pick_bool_color("true"),
        )
        self.bool_true_btn = QPushButton("Kolor dla Tak...")
        self.bool_true_btn.clicked.connect(lambda: self._on_pick_bool_color("true"))
        self.bool_false_swatch = _make_swatch_button(
            self._option_colors.get("false", "#c94040"),
            "Kolor dla Nie",
            lambda: self._on_pick_bool_color("false"),
        )
        self.bool_false_btn = QPushButton("Kolor dla Nie...")
        self.bool_false_btn.clicked.connect(lambda: self._on_pick_bool_color("false"))
        bool_col_layout.addWidget(self.bool_true_swatch)
        bool_col_layout.addWidget(self.bool_true_btn)
        bool_col_layout.addSpacing(8)
        bool_col_layout.addWidget(self.bool_false_swatch)
        bool_col_layout.addWidget(self.bool_false_btn)
        bool_col_layout.addStretch(1)
        layout.addWidget(self.bool_color_box)

        # Sekcja wartości domyślnej
        self.default_group = QGroupBox("Wartość domyślna (opcjonalna)")
        def_layout = QVBoxLayout(self.default_group)
        self.has_default_cb = QCheckBox("Ustaw wartość domyślną dla tego atrybutu")
        def_layout.addWidget(self.has_default_cb)

        self.default_enum_combo = QComboBox()
        self.default_text_edit = QLineEdit()
        self.default_bool_cb = QCheckBox("Tak (True)")
        def_layout.addWidget(self.default_enum_combo)
        def_layout.addWidget(self.default_text_edit)
        def_layout.addWidget(self.default_bool_cb)

        self.apply_existing_cb = QCheckBox(
            "Przypisz wartość domyślną od razu wszystkim istniejącym elementom"
        )
        self.apply_existing_cb.setVisible(existing is None)
        def_layout.addWidget(self.apply_existing_cb)
        layout.addWidget(self.default_group)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Zapisz")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Anuluj")
        layout.addWidget(buttons)

        # Wypełnienie początkowe
        if existing:
            for opt in existing.options:
                self._add_option_item(opt)
            self.has_default_cb.setChecked(existing.has_default)
            if existing.has_default and existing.default_value is not None:
                if existing.kind == "boolean":
                    self.default_bool_cb.setChecked(bool(existing.default_value))
                elif existing.kind == "enum":
                    i = self.default_enum_combo.findText(str(existing.default_value))
                    if i >= 0:
                        self.default_enum_combo.setCurrentIndex(i)
                else:
                    self.default_text_edit.setText(str(existing.default_value))

        # Sygnały
        self.kind_combo.currentIndexChanged.connect(self._sync_kind_ui)
        self.has_default_cb.toggled.connect(self._sync_kind_ui)
        self.add_opt_btn.clicked.connect(self._on_add_option)
        self.new_opt_edit.returnPressed.connect(self._on_add_option)
        self.del_opt_btn.clicked.connect(self._on_remove_option)
        self.color_opt_btn.clicked.connect(self._on_pick_option_color)
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)

        self._sync_kind_ui()

    def _current_kind(self) -> AttributeKind:
        return self.kind_combo.currentData()

    def _add_option_item(self, opt: str) -> None:
        idx = self.options_list.count()
        hx = self._option_colors.setdefault(opt, pick_default_option_color(idx))
        item = QListWidgetItem(opt)
        item.setForeground(QColor(*hex_to_rgb(hx)))
        self.options_list.addItem(item)
        self.default_enum_combo.addItem(opt)

    def _on_add_option(self) -> None:
        raw = self.new_opt_edit.text().strip()
        if not raw:
            return
        # Obsługa wpisania po przecinku np. "Ląd, Morze, Brzeg"
        parts = [p.strip() for p in raw.split(",") if p.strip()]
        existing_opts = {self.options_list.item(i).text() for i in range(self.options_list.count())}
        for p in parts:
            if p not in existing_opts:
                self._add_option_item(p)
                existing_opts.add(p)
        self.new_opt_edit.clear()

    def _on_remove_option(self) -> None:
        row = self.options_list.currentRow()
        if row < 0:
            return
        opt = self.options_list.item(row).text()
        self.options_list.takeItem(row)
        idx = self.default_enum_combo.findText(opt)
        if idx >= 0:
            self.default_enum_combo.removeItem(idx)
        self._option_colors.pop(opt, None)

    def _on_pick_option_color(self) -> None:
        row = self.options_list.currentRow()
        if row < 0:
            return
        item = self.options_list.item(row)
        opt = item.text()
        curr = QColor(self._option_colors.get(opt, "#4caf7d"))
        chosen = QColorDialog.getColor(curr, self, f"Kolor dla opcji '{opt}'")
        if chosen.isValid():
            hx = chosen.name()
            self._option_colors[opt] = hx
            item.setForeground(chosen)

    def _on_pick_number_color(self) -> None:
        curr = QColor(self._option_colors.get("base", "#000000"))
        chosen = QColorDialog.getColor(curr, self, "Kolor podświetlenia dla wartości liczbowych")
        if chosen.isValid():
            hx = chosen.name()
            self._option_colors["base"] = hx
            _apply_swatch_style(self.num_swatch_btn, hx)

    def _on_pick_bool_color(self, key: str) -> None:
        default_hex = "#2e9c5a" if key == "true" else "#c94040"
        label = "Tak" if key == "true" else "Nie"
        curr = QColor(self._option_colors.get(key, default_hex))
        chosen = QColorDialog.getColor(curr, self, f"Kolor podświetlenia dla '{label}'")
        if chosen.isValid():
            hx = chosen.name()
            self._option_colors[key] = hx
            target_btn = self.bool_true_swatch if key == "true" else self.bool_false_swatch
            _apply_swatch_style(target_btn, hx)

    def _sync_kind_ui(self) -> None:
        kind = self._current_kind()
        self.enum_box.setVisible(kind == "enum")
        self.number_color_box.setVisible(kind == "number")
        self.bool_color_box.setVisible(kind == "boolean")
        has_def = self.has_default_cb.isChecked()
        self.default_enum_combo.setVisible(has_def and kind == "enum")
        self.default_text_edit.setVisible(has_def and kind in ("number", "text"))
        self.default_bool_cb.setVisible(has_def and kind == "boolean")
        self.apply_existing_cb.setEnabled(has_def)
        if kind == "number":
            self.default_text_edit.setPlaceholderText("np. 100000 lub 1.5")
        elif kind == "text":
            self.default_text_edit.setPlaceholderText("Domyślny tekst...")

    def _on_accept(self) -> None:
        try:
            self.build_definition()
        except ValueError as exc:
            QMessageBox.warning(self, "Nieprawidłowa definicja", str(exc))
            return
        self.accept()

    def build_definition(self) -> AttributeDef:
        key = self.name_edit.text().strip()
        if not key:
            raise ValueError("Podaj nazwę atrybutu.")
        kind = self._current_kind()
        options = [self.options_list.item(i).text() for i in range(self.options_list.count())]
        if kind == "enum" and not options:
            raise ValueError("Atrybut typu 'Lista opcji' musi zawierać co najmniej jedną opcję.")

        has_default = self.has_default_cb.isChecked()
        default_val: Any = None
        defn = AttributeDef(
            key=key,
            kind=kind,
            options=options,
            has_default=has_default,
            default_value=None,
            option_colors=dict(self._option_colors),
        )
        if has_default:
            if kind == "enum":
                raw = self.default_enum_combo.currentText()
            elif kind == "boolean":
                raw = self.default_bool_cb.isChecked()
            else:
                raw = self.default_text_edit.text()
            default_val = coerce_attribute_value(defn, raw)
            defn.default_value = default_val
        defn.ensure_option_colors()
        return defn

    @property
    def apply_to_existing(self) -> bool:
        return self.has_default_cb.isChecked() and self.apply_existing_cb.isChecked()


class _AttributeRowWidget(QWidget):
    """Pojedynczy wiersz w inspektorze: checkbox przypisania + nazwa + kontrolka wartości."""

    changed = Signal()

    def __init__(
        self,
        defn: AttributeDef,
        state: Literal["all", "none", "mixed"],
        common_value: Any,
        mixed_values: bool,
        on_set_value,
        on_unset_value,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.defn = defn
        self._on_set_value = on_set_value
        self._on_unset_value = on_unset_value
        self._block = True

        row = QHBoxLayout(self)
        row.setContentsMargins(2, 2, 2, 2)
        row.setSpacing(6)

        self.assign_cb = QCheckBox(defn.key)
        self.assign_cb.setToolTip(f"Przypisz / usuń atrybut '{defn.key}'")
        self.assign_cb.setMinimumWidth(110)
        if state == "mixed":
            self.assign_cb.setTristate(True)
            self.assign_cb.setCheckState(Qt.CheckState.PartiallyChecked)
        elif state == "all":
            self.assign_cb.setChecked(True)
        else:
            self.assign_cb.setChecked(False)
        row.addWidget(self.assign_cb)

        self.value_widget: QWidget
        if defn.kind == "enum":
            cb = QComboBox()
            for opt in defn.options:
                cb.addItem(opt)
            if state != "none" and not mixed_values and common_value is not None:
                idx = cb.findText(str(common_value))
                if idx >= 0:
                    cb.setCurrentIndex(idx)
            elif mixed_values:
                cb.insertItem(0, "— różne wartości —")
                cb.setCurrentIndex(0)
            cb.currentIndexChanged.connect(self._apply_enum)
            self.value_widget = cb
        elif defn.kind == "boolean":
            cb = QComboBox()
            cb.addItem("Tak", True)
            cb.addItem("Nie", False)
            if state != "none" and not mixed_values and common_value is not None:
                cb.setCurrentIndex(0 if bool(common_value) else 1)
            elif mixed_values:
                cb.insertItem(0, "— różne wartości —", None)
                cb.setCurrentIndex(0)
            cb.currentIndexChanged.connect(self._apply_bool)
            self.value_widget = cb
        else:
            le = QLineEdit()
            if mixed_values:
                le.setPlaceholderText("— różne wartości —")
            elif state != "none" and common_value is not None:
                le.setText(str(common_value))
            else:
                le.setPlaceholderText("liczba..." if defn.kind == "number" else "tekst...")
            le.editingFinished.connect(self._apply_text_or_number)
            self.value_widget = le

        row.addWidget(self.value_widget, 1)
        self.assign_cb.stateChanged.connect(self._on_assign_changed)
        self._block = False

    def _on_assign_changed(self, state_val: int) -> None:
        if self._block:
            return
        if state_val == Qt.CheckState.Unchecked.value:
            self._on_unset_value(self.defn.key)
            self.changed.emit()
        elif state_val == Qt.CheckState.Checked.value:
            # Spróbuj zastosować bieżącą wartość z kontrolki lub wartość domyślną
            self._apply_current_control_value()

    def _apply_current_control_value(self) -> None:
        if self.defn.kind == "enum":
            self._apply_enum()
        elif self.defn.kind == "boolean":
            self._apply_bool()
        else:
            self._apply_text_or_number(fallback_to_default=True)

    def _apply_enum(self) -> None:
        if self._block:
            return
        cb = self.value_widget
        assert isinstance(cb, QComboBox)
        txt = cb.currentText()
        if txt == "— różne wartości —":
            return
        self._block = True
        self.assign_cb.setTristate(False)
        self.assign_cb.setChecked(True)
        self._block = False
        self._on_set_value(self.defn.key, txt)
        self.changed.emit()

    def _apply_bool(self) -> None:
        if self._block:
            return
        cb = self.value_widget
        assert isinstance(cb, QComboBox)
        data = cb.currentData()
        if data is None:
            return
        self._block = True
        self.assign_cb.setTristate(False)
        self.assign_cb.setChecked(True)
        self._block = False
        self._on_set_value(self.defn.key, bool(data))
        self.changed.emit()

    def _apply_text_or_number(self, fallback_to_default: bool = False) -> None:
        if self._block:
            return
        le = self.value_widget
        assert isinstance(le, QLineEdit)
        raw = le.text()
        if not raw.strip() and self.defn.kind == "number":
            if fallback_to_default and self.defn.has_default and self.defn.default_value is not None:
                raw = str(self.defn.default_value)
                le.setText(raw)
            else:
                return
        try:
            val = coerce_attribute_value(self.defn, raw)
        except ValueError as exc:
            QMessageBox.warning(self, "Błędna wartość", str(exc))
            return
        self._block = True
        self.assign_cb.setTristate(False)
        self.assign_cb.setChecked(True)
        self._block = False
        self._on_set_value(self.defn.key, val)
        self.changed.emit()


class GraphAttributeEditorPanel(QWidget):
    """Panel boczny dla Etapu 3 (prowincje) i Etapu 4 (granice)."""

    attributesChanged = Signal()
    cursorModeChanged = Signal(str)       # "select" | "paint"
    colorAttributeChanged = Signal(object)  # Optional[str]
    graphOverlayToggled = Signal(bool)
    labelsToggled = Signal(bool)
    selectionRequested = Signal(list)

    def __init__(
        self,
        project: WorldMapProject,
        target: AttributeTarget,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.project = project
        self.target: AttributeTarget = target
        self.selected_ids: list[Any] = []
        self._building_ui = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(6)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        content = QWidget()
        self._root_layout = QVBoxLayout(content)
        self._root_layout.setContentsMargins(4, 4, 4, 4)
        self._root_layout.setSpacing(8)
        scroll.setWidget(content)
        outer.addWidget(scroll)

        # --- Sekcja 1: Podświetlenie i wizualizacja na mapie (na górze, od razu widoczna) ---
        vis_box = QGroupBox("1. Podświetlenie na mapie według atrybutu")
        vis_layout = QVBoxLayout(vis_box)
        vis_layout.addWidget(QLabel("Podświetl według atrybutu:"))
        self.color_attr_combo = QComboBox()
        vis_layout.addWidget(self.color_attr_combo)

        self.legend_container = QWidget()
        self.legend_layout = QVBoxLayout(self.legend_container)
        self.legend_layout.setContentsMargins(0, 4, 0, 0)
        self.legend_layout.setSpacing(3)
        vis_layout.addWidget(self.legend_container)

        self.show_graph_cb = QCheckBox("Pokaż graf sąsiedztwa (wierzchołki i połączenia)")
        self.show_labels_cb = QCheckBox("Pokaż etykiety na mapie")
        self.show_labels_cb.setChecked(True)
        vis_layout.addWidget(self.show_graph_cb)
        vis_layout.addWidget(self.show_labels_cb)
        self._root_layout.addWidget(vis_box)

        # --- Sekcja 2: Schemat atrybutów użytkownika ---
        schema_box = QGroupBox(
            "2. Atrybuty prowincji (tworzone przez użytkownika)"
            if target == "province"
            else "2. Atrybuty granic (tworzone przez użytkownika)"
        )
        schema_layout = QVBoxLayout(schema_box)
        self.empty_schema_lbl = QLabel(
            "Brak zdefiniowanych atrybutów. Dodaj własne atrybuty poniżej (zero predefiniowanych)."
        )
        self.empty_schema_lbl.setWordWrap(True)
        self.empty_schema_lbl.setProperty("muted", "true")
        schema_layout.addWidget(self.empty_schema_lbl)

        self.schema_list = QListWidget()
        self.schema_list.setMaximumHeight(115)
        schema_layout.addWidget(self.schema_list)

        s_btns = QHBoxLayout()
        self.add_attr_btn = QPushButton("+ Dodaj atrybut")
        self.add_attr_btn.setProperty("accent", "primary")
        self.edit_attr_btn = QPushButton("Edytuj")
        self.del_attr_btn = QPushButton("Usuń")
        self.del_attr_btn.setProperty("accent", "danger")
        s_btns.addWidget(self.add_attr_btn)
        s_btns.addWidget(self.edit_attr_btn)
        s_btns.addWidget(self.del_attr_btn)
        schema_layout.addLayout(s_btns)

        self.apply_default_btn = QPushButton("Nadaj wartość domyślną nieprzypisanym")
        schema_layout.addWidget(self.apply_default_btn)
        self._root_layout.addWidget(schema_box)

        # --- Sekcja 3: Tryb kursora i malowanie atrybutu ---
        paint_box = QGroupBox("3. Interakcja i malowanie na mapie")
        paint_layout = QVBoxLayout(paint_box)

        mode_row = QHBoxLayout()
        self.mode_select_btn = QPushButton("Zaznaczanie")
        self.mode_select_btn.setCheckable(True)
        self.mode_select_btn.setChecked(True)
        self.mode_paint_btn = QPushButton("Maluj atrybut")
        self.mode_paint_btn.setCheckable(True)
        self._mode_group = QButtonGroup(self)
        self._mode_group.addButton(self.mode_select_btn)
        self._mode_group.addButton(self.mode_paint_btn)
        mode_row.addWidget(self.mode_select_btn)
        mode_row.addWidget(self.mode_paint_btn)
        paint_layout.addLayout(mode_row)

        self.paint_controls = QWidget()
        pc_layout = QVBoxLayout(self.paint_controls)
        pc_layout.setContentsMargins(0, 4, 0, 0)
        self.paint_attr_combo = QComboBox()
        pc_layout.addWidget(QLabel("Malowany atrybut:"))
        pc_layout.addWidget(self.paint_attr_combo)

        self.paint_remove_cb = QCheckBox("Usuń ten atrybut przy kliknięciu (gumka)")
        pc_layout.addWidget(self.paint_remove_cb)

        self.paint_val_label = QLabel("Malowana wartość:")
        pc_layout.addWidget(self.paint_val_label)
        self.paint_enum_combo = QComboBox()
        self.paint_text_edit = QLineEdit()
        self.paint_bool_cb = QCheckBox("Tak (True)")
        pc_layout.addWidget(self.paint_enum_combo)
        pc_layout.addWidget(self.paint_text_edit)
        pc_layout.addWidget(self.paint_bool_cb)
        paint_layout.addWidget(self.paint_controls)
        self._root_layout.addWidget(paint_box)

        # --- Sekcja 4: Inspektor zaznaczenia ---
        insp_box = QGroupBox("4. Inspektor zaznaczenia (Shift+przeciągnij / Ctrl+klik)")
        insp_layout = QVBoxLayout(insp_box)
        self.sel_info_lbl = QLabel("Nic nie zaznaczono.")
        self.sel_info_lbl.setWordWrap(True)
        insp_layout.addWidget(self.sel_info_lbl)

        quick_sel = QHBoxLayout()
        self.sel_all_btn = QPushButton("Zaznacz wszystkie")
        self.sel_clear_btn = QPushButton("Wyczyść")
        self.sel_filter_btn = QPushButton("Wg wartości...")
        quick_sel.addWidget(self.sel_all_btn)
        quick_sel.addWidget(self.sel_clear_btn)
        quick_sel.addWidget(self.sel_filter_btn)
        insp_layout.addLayout(quick_sel)

        self.rows_container = QWidget()
        self.rows_layout = QVBoxLayout(self.rows_container)
        self.rows_layout.setContentsMargins(0, 4, 0, 0)
        self.rows_layout.setSpacing(4)
        insp_layout.addWidget(self.rows_container)
        self._root_layout.addWidget(insp_box)
        self._root_layout.addStretch(1)

        # Połączenia sygnałów
        self.add_attr_btn.clicked.connect(self._on_add_attr_dialog)
        self.edit_attr_btn.clicked.connect(self._on_edit_attr_dialog)
        self.del_attr_btn.clicked.connect(self._on_delete_attr)
        self.apply_default_btn.clicked.connect(self._on_apply_defaults)
        self.schema_list.currentRowChanged.connect(self._sync_schema_buttons)

        self.mode_select_btn.toggled.connect(self._on_cursor_mode_toggled)
        self.paint_attr_combo.currentIndexChanged.connect(self._sync_paint_value_controls)
        self.paint_remove_cb.toggled.connect(self._sync_paint_value_controls)

        self.sel_all_btn.clicked.connect(self._on_select_all)
        self.sel_clear_btn.clicked.connect(lambda: self.selectionRequested.emit([]))
        self.sel_filter_btn.clicked.connect(self._on_select_by_filter)

        self.color_attr_combo.currentIndexChanged.connect(self._on_color_attr_changed)
        self.show_graph_cb.toggled.connect(self.graphOverlayToggled.emit)
        self.show_labels_cb.toggled.connect(self.labelsToggled.emit)

        self.refresh_all()

    def set_project(self, project: WorldMapProject) -> None:
        self.project = project
        self.selected_ids = []
        self.refresh_all()

    def set_selection(self, ids: list[Any]) -> None:
        self.selected_ids = list(ids)
        self._rebuild_inspector()

    def refresh_all(self) -> None:
        self._building_ui = True
        defs = self.project.get_attribute_defs(self.target)
        self.empty_schema_lbl.setVisible(len(defs) == 0)

        curr_schema_row = self.schema_list.currentRow()
        self.schema_list.clear()
        for d in defs:
            def_txt = f" | domyślnie: {d.default_value}" if d.has_default else ""
            self.schema_list.addItem(f"{d.key}  [{KIND_LABELS[d.kind]}{def_txt}]")
        if 0 <= curr_schema_row < len(defs):
            self.schema_list.setCurrentRow(curr_schema_row)
        elif defs:
            self.schema_list.setCurrentRow(0)

        prev_paint_key = self.paint_attr_combo.currentData()
        self.paint_attr_combo.clear()
        for d in defs:
            self.paint_attr_combo.addItem(d.key, d.key)
        if prev_paint_key:
            idx = self.paint_attr_combo.findData(prev_paint_key)
            if idx >= 0:
                self.paint_attr_combo.setCurrentIndex(idx)

        prev_color_key = self.color_attr_combo.currentData()
        self.color_attr_combo.clear()
        self.color_attr_combo.addItem(
            "Domyślne kolory prowincji" if self.target == "province" else "Domyślny kolor granic",
            None,
        )
        for d in defs:
            self.color_attr_combo.addItem(f"Atrybut: {d.key}", d.key)
        if prev_color_key is not None:
            idx = self.color_attr_combo.findData(prev_color_key)
            if idx >= 0:
                self.color_attr_combo.setCurrentIndex(idx)

        self._building_ui = False
        self._sync_schema_buttons()
        self._sync_paint_value_controls()
        self._rebuild_inspector()
        self._rebuild_legend()

    def _sync_schema_buttons(self) -> None:
        defs = self.project.get_attribute_defs(self.target)
        row = self.schema_list.currentRow()
        has_sel = 0 <= row < len(defs)
        self.edit_attr_btn.setEnabled(has_sel)
        self.del_attr_btn.setEnabled(has_sel)
        self.apply_default_btn.setEnabled(has_sel and defs[row].has_default)

    def _on_cursor_mode_toggled(self) -> None:
        mode = "paint" if self.mode_paint_btn.isChecked() else "select"
        self.paint_controls.setEnabled(mode == "paint")
        self.cursorModeChanged.emit(mode)

    def _sync_paint_value_controls(self) -> None:
        key = self.paint_attr_combo.currentData()
        defn = self.project.get_attribute_def(self.target, key) if key else None
        is_remove = self.paint_remove_cb.isChecked()
        enabled = defn is not None and not is_remove

        self.paint_val_label.setVisible(defn is not None)
        self.paint_enum_combo.setVisible(defn is not None and defn.kind == "enum")
        self.paint_text_edit.setVisible(defn is not None and defn.kind in ("number", "text"))
        self.paint_bool_cb.setVisible(defn is not None and defn.kind == "boolean")

        self.paint_enum_combo.setEnabled(enabled)
        self.paint_text_edit.setEnabled(enabled)
        self.paint_bool_cb.setEnabled(enabled)

        if defn is not None and defn.kind == "enum":
            curr = self.paint_enum_combo.currentText()
            self.paint_enum_combo.clear()
            for opt in defn.options:
                self.paint_enum_combo.addItem(opt)
            idx = self.paint_enum_combo.findText(curr)
            if idx >= 0:
                self.paint_enum_combo.setCurrentIndex(idx)

    def _on_color_attr_changed(self) -> None:
        if self._building_ui:
            return
        key = self.color_attr_combo.currentData()
        self._rebuild_legend()
        self.colorAttributeChanged.emit(key)

    def _pick_live_color(self, defn: AttributeDef, color_key: str, title: str, fallback: str) -> None:
        curr = QColor(defn.option_colors.get(color_key, fallback))
        chosen = QColorDialog.getColor(curr, self, title)
        if chosen.isValid():
            defn.option_colors[color_key] = chosen.name()
            self._rebuild_legend()
            self.attributesChanged.emit()

    def _rebuild_legend(self) -> None:
        while self.legend_layout.count():
            item = self.legend_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        key = self.color_attr_combo.currentData()
        if not key:
            return
        defn = self.project.get_attribute_def(self.target, key)
        if defn is None:
            return
        defn.ensure_option_colors()

        if defn.kind == "enum":
            for opt in defn.options:
                hx = defn.option_colors.get(opt, "#7f8fa6")
                row_w = QWidget()
                row_l = QHBoxLayout(row_w)
                row_l.setContentsMargins(0, 0, 0, 0)
                row_l.setSpacing(6)
                swatch = _make_swatch_button(
                    hx,
                    f"Kliknij, aby zmienić kolor dla '{opt}'",
                    lambda checked=False, d=defn, o=opt, fb=hx: self._pick_live_color(
                        d, o, f"Kolor dla opcji '{o}'", fb
                    ),
                )
                lbl = QLabel(opt)
                row_l.addWidget(swatch)
                row_l.addWidget(lbl, 1)
                self.legend_layout.addWidget(row_w)
        elif defn.kind == "boolean":
            for txt, ck, fb in [("Tak", "true", "#2e9c5a"), ("Nie", "false", "#c94040")]:
                hx = defn.option_colors.get(ck, fb)
                row_w = QWidget()
                row_l = QHBoxLayout(row_w)
                row_l.setContentsMargins(0, 0, 0, 0)
                row_l.setSpacing(6)
                swatch = _make_swatch_button(
                    hx,
                    f"Kliknij, aby zmienić kolor dla '{txt}'",
                    lambda checked=False, d=defn, ckey=ck, t=txt, f=fb: self._pick_live_color(
                        d, ckey, f"Kolor dla '{t}'", f
                    ),
                )
                lbl = QLabel(txt)
                row_l.addWidget(swatch)
                row_l.addWidget(lbl, 1)
                self.legend_layout.addWidget(row_w)
        elif defn.kind == "number":
            base_hx = defn.option_colors.get("base", "#000000")
            items = self.project.get_target_items(self.target)
            vals = []
            for it in items.values():
                if defn.key in it.attributes:
                    try:
                        vals.append(float(it.attributes[defn.key]))
                    except (TypeError, ValueError):
                        pass
            if vals:
                min_txt = f"min: {min(vals):g}"
                max_txt = f"max: {max(vals):g}"
            else:
                min_txt = "min: —"
                max_txt = "max: —"
            bar = _NumberIntensityBar(base_hx, min_txt, max_txt, self.legend_container)
            self.legend_layout.addWidget(bar)

            row_w = QWidget()
            row_l = QHBoxLayout(row_w)
            row_l.setContentsMargins(0, 0, 0, 0)
            row_l.setSpacing(6)
            swatch = _make_swatch_button(
                base_hx,
                "Kliknij, aby zmienić kolor intensywności",
                lambda checked=False, d=defn: self._pick_live_color(
                    d, "base", f"Kolor intensywności dla '{d.key}'", "#000000"
                ),
            )
            btn = QPushButton("Zmień kolor...")
            btn.clicked.connect(
                lambda checked=False, d=defn: self._pick_live_color(
                    d, "base", f"Kolor intensywności dla '{d.key}'", "#000000"
                )
            )
            row_l.addWidget(swatch)
            row_l.addWidget(btn)
            row_l.addStretch(1)
            self.legend_layout.addWidget(row_w)
        else:
            lbl = QLabel("Kolory przypisywane automatycznie wg tekstu")
            lbl.setProperty("muted", "true")
            self.legend_layout.addWidget(lbl)

        unassigned_lbl = QLabel("Kreskowany szary: brak przypisanego atrybutu")
        unassigned_lbl.setProperty("muted", "true")
        self.legend_layout.addWidget(unassigned_lbl)

    def _rebuild_inspector(self) -> None:
        while self.rows_layout.count():
            item = self.rows_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        items_map = self.project.get_target_items(self.target)
        valid_ids = [i for i in self.selected_ids if i in items_map]

        if not valid_ids:
            self.sel_info_lbl.setText(
                "Kliknij prowincję na mapie (Shift+przeciągnij dla wielu)."
                if self.target == "province"
                else "Kliknij granicę na mapie (Shift+przeciągnij dla wielu)."
            )
            return

        if len(valid_ids) == 1:
            eid = valid_ids[0]
            if self.target == "province":
                p = self.project.provinces[eid]
                nbrs_txt = ", ".join(str(n) for n in p.neighbors) if p.neighbors else "brak"
                self.sel_info_lbl.setText(
                    f"Prowincja #{p.id} | Pozycja: ({p.position[0]:.1f}, {p.position[1]:.1f})\n"
                    f"Powierzchnia: {p.area_px} px | Sąsiedzi ({len(p.neighbors)}): {nbrs_txt}"
                )
            else:
                e = self.project.edges[eid]
                self.sel_info_lbl.setText(
                    f"Granica: Prowincja #{e.source} ↔ Prowincja #{e.target}\n"
                    f"Długość: {e.length_px:.1f} px | Środek: ({e.midpoint[0]:.1f}, {e.midpoint[1]:.1f})"
                )
        else:
            self.sel_info_lbl.setText(f"Zaznaczono {len(valid_ids)} elementów (edycja grupowa).")

        defs = self.project.get_attribute_defs(self.target)
        if not defs:
            lbl = QLabel("Zdefiniuj atrybuty w sekcji 1, aby przypisywać im wartości.")
            lbl.setWordWrap(True)
            lbl.setProperty("muted", "true")
            self.rows_layout.addWidget(lbl)
            return

        for defn in defs:
            present_vals = [
                items_map[i].attributes[defn.key]
                for i in valid_ids
                if defn.key in items_map[i].attributes
            ]
            if len(present_vals) == 0:
                state: Literal["all", "none", "mixed"] = "none"
                common = None
                mixed = False
            elif len(present_vals) == len(valid_ids):
                state = "all"
                first = present_vals[0]
                mixed = any(v != first for v in present_vals[1:])
                common = None if mixed else first
            else:
                state = "mixed"
                first = present_vals[0]
                mixed = any(v != first for v in present_vals[1:])
                common = None if mixed else first

            def make_setter(ids=list(valid_ids)):
                def setter(k: str, v: Any) -> None:
                    for item_id in ids:
                        self.project.set_item_attribute(self.target, item_id, k, v)
                    self.attributesChanged.emit()
                return setter

            def make_unsetter(ids=list(valid_ids)):
                def unsetter(k: str) -> None:
                    for item_id in ids:
                        self.project.unset_item_attribute(self.target, item_id, k)
                    self.attributesChanged.emit()
                return unsetter

            row_w = _AttributeRowWidget(
                defn=defn,
                state=state,
                common_value=common,
                mixed_values=mixed,
                on_set_value=make_setter(),
                on_unset_value=make_unsetter(),
            )
            self.rows_layout.addWidget(row_w)

    # --- Akcje na definicjach atrybutów ---

    def _on_add_attr_dialog(self) -> None:
        dlg = AttributeDefDialog(self.target, parent=self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        defn = dlg.build_definition()
        try:
            self.project.add_attribute_def(
                self.target,
                defn,
                apply_default_to_existing=dlg.apply_to_existing,
            )
        except ValueError as exc:
            QMessageBox.warning(self, "Błąd", str(exc))
            return
        self.refresh_all()
        self.attributesChanged.emit()

    def _on_edit_attr_dialog(self) -> None:
        defs = self.project.get_attribute_defs(self.target)
        row = self.schema_list.currentRow()
        if not (0 <= row < len(defs)):
            return
        old_def = defs[row]
        dlg = AttributeDefDialog(self.target, existing=old_def, parent=self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        new_def = dlg.build_definition()
        try:
            if new_def.key != old_def.key:
                self.project.rename_attribute_def(self.target, old_def.key, new_def.key)
            self.project.update_attribute_def(self.target, new_def)
        except ValueError as exc:
            QMessageBox.warning(self, "Błąd", str(exc))
            return
        self.refresh_all()
        self.attributesChanged.emit()

    def _on_delete_attr(self) -> None:
        defs = self.project.get_attribute_defs(self.target)
        row = self.schema_list.currentRow()
        if not (0 <= row < len(defs)):
            return
        key = defs[row].key
        self.project.delete_attribute_def(self.target, key)
        self.refresh_all()
        self.attributesChanged.emit()

    def _on_apply_defaults(self) -> None:
        defs = self.project.get_attribute_defs(self.target)
        row = self.schema_list.currentRow()
        if not (0 <= row < len(defs)):
            return
        self.project.apply_default_to_missing(self.target, defs[row].key)
        self._rebuild_inspector()
        self.attributesChanged.emit()

    def apply_paint_to_item(self, item_id: Any) -> bool:
        """Aplikuje aktualnie wybrany w pędzlu atrybut (lub usuwa go) dla klikniętego elementu."""
        key = self.paint_attr_combo.currentData()
        if not key:
            return False
        defn = self.project.get_attribute_def(self.target, key)
        if defn is None:
            return False

        if self.paint_remove_cb.isChecked():
            self.project.unset_item_attribute(self.target, item_id, key)
            self._rebuild_inspector()
            self.attributesChanged.emit()
            return True

        if defn.kind == "enum":
            raw: Any = self.paint_enum_combo.currentText()
        elif defn.kind == "boolean":
            raw = self.paint_bool_cb.isChecked()
        else:
            raw = self.paint_text_edit.text()

        try:
            self.project.set_item_attribute(self.target, item_id, key, raw)
        except ValueError as exc:
            QMessageBox.warning(self, "Nieprawidłowa wartość pędzla", str(exc))
            return False

        self._rebuild_inspector()
        self.attributesChanged.emit()
        return True

    def _on_select_all(self) -> None:
        items = self.project.get_target_items(self.target)
        self.selectionRequested.emit(sorted(items.keys()))

    def _on_select_by_filter(self) -> None:
        defs = self.project.get_attribute_defs(self.target)
        if not defs:
            return
        key = self.paint_attr_combo.currentData() or defs[0].key
        defn = self.project.get_attribute_def(self.target, key)
        if defn is None:
            return
        items = self.project.get_target_items(self.target)
        if self.paint_remove_cb.isChecked():
            # Wybierz elementy NIEposiadające tego atrybutu
            matched = [k for k, item in items.items() if defn.key not in item.attributes]
        else:
            if defn.kind == "enum":
                target_val = self.paint_enum_combo.currentText()
            elif defn.kind == "boolean":
                target_val = self.paint_bool_cb.isChecked()
            else:
                try:
                    target_val = coerce_attribute_value(defn, self.paint_text_edit.text())
                except ValueError:
                    target_val = None
            if target_val is None:
                matched = [k for k, item in items.items() if defn.key in item.attributes]
            else:
                matched = [k for k, item in items.items() if item.attributes.get(defn.key) == target_val]
        self.selectionRequested.emit(sorted(matched))
