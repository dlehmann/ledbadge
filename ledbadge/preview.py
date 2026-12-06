"""Animated LED matrix preview that imitates the badge's display modes."""

import math
import random
import time

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPixmap
from PySide6.QtWidgets import QSizePolicy, QWidget

from .core import HEIGHT, WIDTH, ants_pixel, frame_pixel

LED_ON = QColor(255, 70, 40)
LED_OFF = QColor(48, 22, 18)
BACKGROUND = QColor(17, 17, 17)


class LedPreview(QWidget):
    """Shows a bitmap on a 44x11 LED matrix with the badge's effects.

    The effects are an approximation; the real badge may differ slightly in
    timing and details.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.rows = [[False]]
        self.mode = "left"
        self.speed = 4
        self.blink = False
        self.ants = False
        self.brightness = 100
        self.start = time.monotonic()
        self.frozen_at = None  # fixed time for screenshots
        self.snow_rank = list(range(WIDTH * HEIGHT))
        self.setMinimumSize(WIDTH * 6, HEIGHT * 6)
        self.setFixedHeight(150)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.timer = QTimer(self, interval=33, timeout=self.update)
        self.timer.start()

    def heightForWidth(self, width):
        return round(width * (HEIGHT + 2) / (WIDTH + 2))

    def hasHeightForWidth(self):
        return True

    def sizeHint(self):
        size = super().sizeHint()
        size.setWidth(WIDTH * 11)
        size.setHeight(self.heightForWidth(WIDTH * 11))
        return size

    def set_message(self, rows, mode, speed, blink, ants):
        changed = (rows, mode) != (self.rows, self.mode)
        self.rows = rows or [[False]]
        self.mode, self.speed, self.blink, self.ants = mode, speed, blink, ants
        if changed:
            self.restart()

    def set_brightness(self, percent):
        self.brightness = percent

    def restart(self):
        self.start = time.monotonic()
        order = list(range(WIDTH * HEIGHT))
        random.shuffle(order)
        self.snow_rank = [0] * len(order)
        for rank, idx in enumerate(order):
            self.snow_rank[idx] = rank

    def grid(self, elapsed):
        """Compute which LEDs are lit after `elapsed` seconds."""
        rows = self.rows
        bw = len(rows[0])
        step = int(elapsed * (6 + self.speed * 5))
        offset = max(0, (WIDTH - bw) // 2)
        cycle = step % (WIDTH * 2 + 20)
        frame = 0
        if self.mode == "animation":
            frame = int(elapsed * self.speed * 0.75) % max(1, math.ceil(bw / WIDTH))
        slide = HEIGHT - min(HEIGHT, step % (HEIGHT + 30))
        grid = []
        for y in range(HEIGHT):
            line = []
            for x in range(WIDTH):
                sy = y
                if self.mode == "left":
                    sx = x - WIDTH + step % (bw + WIDTH)
                elif self.mode == "right":
                    sx = x + bw - step % (bw + WIDTH)
                elif self.mode == "animation":
                    sx = frame * WIDTH + x
                else:
                    sx = x - offset
                    if self.mode == "up":
                        sy = y - slide
                    elif self.mode == "down":
                        sy = y + slide
                on = 0 <= sx < bw and 0 <= sy < HEIGHT and rows[sy][sx]
                if self.mode == "laser" and x > cycle:
                    on = False
                elif self.mode == "picture" and abs(x - WIDTH / 2) > cycle / 2:
                    on = False
                elif self.mode == "snowflake" and self.snow_rank[y * WIDTH + x] > cycle * 6:
                    on = False
                line.append(on)
            grid.append(line)
        if self.blink and int(elapsed * 2.5) % 2:
            grid = [[False] * WIDTH for _ in range(HEIGHT)]
        if self.ants:
            phase = int(elapsed * 8)
            for y in range(HEIGHT):
                for x in range(WIDTH):
                    if ants_pixel(x, y, phase):
                        grid[y][x] = True
        return grid

    def paintEvent(self, event):
        elapsed = self.frozen_at if self.frozen_at is not None else time.monotonic() - self.start
        grid = self.grid(elapsed)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        cell = min(self.width() / (WIDTH + 2), self.height() / (HEIGHT + 2))
        w, h = cell * (WIDTH + 2), cell * (HEIGHT + 2)
        x0, y0 = (self.width() - w) / 2, (self.height() - h) / 2
        p.setPen(Qt.NoPen)
        p.setBrush(BACKGROUND)
        p.drawRoundedRect(QRectF(x0, y0, w, h), cell, cell)
        on = QColor(LED_ON)
        on.setAlphaF(0.35 + 0.65 * (self.brightness - 25) / 75)
        radius = cell * 0.36
        for y in range(HEIGHT):
            for x in range(WIDTH):
                p.setBrush(on if grid[y][x] else LED_OFF)
                cx = x0 + (x + 1.5) * cell
                cy = y0 + (y + 1.5) * cell
                p.drawEllipse(QRectF(cx - radius, cy - radius, radius * 2, radius * 2))
        p.end()


def frame_pixmap(kind, scale=2):
    """Small LED-style picture of a frame for the frame buttons."""
    pm = QPixmap(WIDTH * scale, HEIGHT * scale)
    pm.fill(BACKGROUND)
    p = QPainter(pm)
    for y in range(HEIGHT):
        for x in range(WIDTH):
            lit = ants_pixel(x, y, 0) if kind == "ants" else frame_pixel(kind, x, y)
            p.fillRect(x * scale, y * scale, scale, scale, LED_ON if lit else LED_OFF)
    p.end()
    return pm
