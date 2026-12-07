#!/usr/bin/env python3
"""Render the README screenshots without showing windows on screen.

Usage: python3 tools/screenshots.py   (writes docs/screenshots/*.png)
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from PySide6.QtCore import QEventLoop, Qt, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from ledbadge import gui  # noqa: E402
from ledbadge.core import load_preset  # noqa: E402
from ledbadge.pixeleditor import PixelEditor  # noqa: E402

ROOT = os.path.join(os.path.dirname(__file__), "..")
OUT = os.path.join(ROOT, "docs", "screenshots")

HEART = [
    "............................................",
    "...##.##.......................##.##........",
    "..#######.....#...#..##.......#######.......",
    "..#######.....#...#..##.......#######.......",
    "...#####......#...#............#####........",
    "....###.......#####..##.........###.........",
    ".....#........#...#..##..........#..........",
    "..............#...#..##.....................",
    "..............#...#..##.....................",
    "............................................",
    "............................................",
]


def shot(widget, name):
    # Let style animations (e.g. Breeze's check boxes) finish first.
    loop = QEventLoop()
    QTimer.singleShot(600, loop.quit)
    loop.exec()
    widget.grab().save(os.path.join(OUT, name))
    print("wrote", name)


def main():
    os.makedirs(OUT, exist_ok=True)
    app = QApplication(sys.argv)
    gui.MainWindow.save_session = lambda self: None  # keep the user's session untouched
    w = gui.MainWindow()
    w.setAttribute(Qt.WA_DontShowOnScreen)
    w.messages, w.brightness = load_preset(os.path.join(ROOT, "examples", "dennis.json"))
    w.reload_list(1)
    w.update_device_status = lambda: w.device_label.setText(
        "<span style='color:#3daa5c'>●</span> " + gui.tr("Badge connected"))
    w.update_device_status()
    w.resize(980, 760)
    w.show()
    app.processEvents()

    w.preview.frozen_at = 3.42  # heart and "Den" in view
    shot(w, "main-window.png")

    w.slot_list.setCurrentRow(5)
    w.preview.frozen_at = 0.1
    app.processEvents()
    shot(w, "fixed-frame.png")

    w.slot_list.setCurrentRow(3)
    w.preview.frozen_at = 3.8  # fully revealed
    app.processEvents()
    shot(w, "snowflake-ants.png")

    editor = PixelEditor(HEART, w)
    editor.setAttribute(Qt.WA_DontShowOnScreen)
    editor.show()
    app.processEvents()
    shot(editor, "pixel-editor.png")


if __name__ == "__main__":
    main()
