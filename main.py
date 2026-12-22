"""Punkt wejścia aplikacji desktopowej WorldPainter."""

from __future__ import annotations

import sys
from PySide6.QtWidgets import QApplication

from world_painter.gui.main_window import MainWindow
from world_painter.gui.theme import PAINT_STYLESHEET


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("WorldPainter")
    app.setStyleSheet(PAINT_STYLESHEET)

    initial_zip = sys.argv[1] if len(sys.argv) > 1 else None
    window = MainWindow(initial_zip=initial_zip)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
