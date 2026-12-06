"""Dialog to draw a message pixel by pixel."""

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QPushButton,
                               QScrollArea, QSpinBox, QVBoxLayout, QWidget)

from .core import HEIGHT, WIDTH
from .i18n import tr
from .preview import BACKGROUND, LED_OFF, LED_ON

CELL = 16


class PixelCanvas(QWidget):
    """Click or drag to switch LEDs on and off."""

    def __init__(self, rows, parent=None):
        super().__init__(parent)
        width = max((len(r) for r in rows), default=WIDTH) or WIDTH
        self.rows = [[c == "#" for c in r.ljust(width, ".")] for r in rows[:HEIGHT]]
        while len(self.rows) < HEIGHT:
            self.rows.append([False] * width)
        self.paint_value = True
        self.setFixedSize(self.sizeHint())
        self.setCursor(Qt.CrossCursor)

    @property
    def columns(self):
        return len(self.rows[0])

    def sizeHint(self):
        return QSize(self.columns * CELL + 1, HEIGHT * CELL + 1)

    def set_columns(self, count):
        for row in self.rows:
            del row[count:]
            row.extend([False] * (count - len(row)))
        self.setFixedSize(self.sizeHint())
        self.update()

    def clear(self):
        self.rows = [[False] * self.columns for _ in range(HEIGHT)]
        self.update()

    def invert(self):
        self.rows = [[not v for v in row] for row in self.rows]
        self.update()

    def shift(self, delta):
        self.rows = [row[-delta:] + row[:-delta] for row in self.rows]
        self.update()

    def pixels(self):
        return ["".join("#" if v else "." for v in row) for row in self.rows]

    def _cell(self, pos):
        x, y = int(pos.x() // CELL), int(pos.y() // CELL)
        if 0 <= x < self.columns and 0 <= y < HEIGHT:
            return x, y
        return None

    def mousePressEvent(self, event):
        cell = self._cell(event.position())
        if cell:
            x, y = cell
            self.paint_value = event.button() != Qt.RightButton and not self.rows[y][x]
            self.rows[y][x] = self.paint_value
            self.update()

    def mouseMoveEvent(self, event):
        cell = self._cell(event.position())
        if cell and event.buttons():
            x, y = cell
            self.rows[y][x] = self.paint_value
            self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.fillRect(self.rect(), BACKGROUND)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        for y, row in enumerate(self.rows):
            for x, on in enumerate(row):
                p.setBrush(LED_ON if on else LED_OFF)
                p.drawEllipse(x * CELL + 2, y * CELL + 2, CELL - 3, CELL - 3)
        # Mark the visible display width.
        p.setPen(QColor(255, 255, 255, 90))
        for x in range(WIDTH, self.columns, WIDTH):
            p.drawLine(x * CELL, 0, x * CELL, HEIGHT * CELL)
        p.end()


class PixelEditor(QDialog):
    def __init__(self, rows, parent=None):
        super().__init__(parent)
        self.setWindowTitle(tr("Draw pixels"))
        self.canvas = PixelCanvas(rows)

        scroll = QScrollArea()
        scroll.setWidget(self.canvas)
        scroll.setWidgetResizable(False)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        bar = scroll.horizontalScrollBar().sizeHint().height()
        scroll.setMinimumHeight(self.canvas.height() + bar + 2 * scroll.frameWidth())
        scroll.setMinimumWidth(min(self.canvas.width(), WIDTH * CELL + 1) + 2 * scroll.frameWidth() + 2)

        width = QSpinBox(minimum=1, maximum=600, value=self.canvas.columns)
        width.valueChanged.connect(self.canvas.set_columns)
        clear = QPushButton(tr("Clear"), clicked=self.canvas.clear)
        invert = QPushButton(tr("Invert"), clicked=self.canvas.invert)
        left = QPushButton("←", clicked=lambda: self.canvas.shift(-1))
        right = QPushButton("→", clicked=lambda: self.canvas.shift(1))
        left.setToolTip(tr("Move left"))
        right.setToolTip(tr("Move right"))

        tools = QHBoxLayout()
        tools.addWidget(QLabel(tr("Width")))
        tools.addWidget(width)
        tools.addStretch()
        for button in (left, right, invert, clear):
            tools.addWidget(button)

        hint = QLabel(tr("Click or drag to switch LEDs on and off. Right-click erases. "
                         "The lines mark the 44-pixel display width."))
        hint.setWordWrap(True)
        hint.setEnabled(False)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addLayout(tools)
        layout.addWidget(scroll)
        layout.addWidget(hint)
        layout.addWidget(buttons)

    def pixels(self):
        return self.canvas.pixels()
