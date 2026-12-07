"""Animated LED matrix preview that imitates the badge's display modes."""

import math
import time

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPixmap
from PySide6.QtWidgets import QSizePolicy, QWidget

from .core import ANTS_STEPS_PER_SECOND, HEIGHT, WIDTH, ants_pixel, frame_pixel

LED_ON = QColor(255, 70, 40)
LED_OFF = QColor(48, 22, 18)
BACKGROUND = QColor(17, 17, 17)
# How long the badge holds a static message between building it up and
# taking it down (measured: about 2.5 seconds).
HOLD_SECONDS = 2.5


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

    def tick(self):
        """Seconds per animation step at the current speed.

        Measured on a real badge: speed 4 moves 13 columns per second,
        speed 6 moves 30; the other speeds are interpolated from these.
        """
        return 0.077 * (0.033 / 0.077) ** ((self.speed - 4) / 2)

    def grid(self, elapsed):
        """Compute which LEDs are lit after `elapsed` seconds.

        The timings follow a video of a real badge: a message is built up,
        held for a while (for the static effects) and taken down again.
        """
        rows = self.rows
        bw = len(rows[0])
        tick = self.tick()
        step = int(elapsed / tick)
        offset = max(0, (WIDTH - bw) // 2)
        hold = max(1, round(HOLD_SECONDS / tick))

        def pixel(sx, sy):
            return 0 <= sx < bw and 0 <= sy < HEIGHT and rows[sy][sx]

        def phases(build, leave):
            """Split the loop into build up, hold and take down."""
            s = step % (build + hold + leave)
            if s < build:
                return "in", s
            if s < build + hold:
                return "hold", 0
            return "out", s - build - hold

        grid = [[False] * WIDTH for _ in range(HEIGHT)]
        mode = self.mode
        if mode in ("left", "right"):
            s = step % (bw + WIDTH)
            for y in range(HEIGHT):
                for x in range(WIDTH):
                    sx = x - WIDTH + s if mode == "left" else x + bw - s
                    grid[y][x] = pixel(sx, y)
        elif mode == "animation":
            frame = int(elapsed * self.speed * 0.75) % max(1, math.ceil(bw / WIDTH))
            for y in range(HEIGHT):
                for x in range(WIDTH):
                    grid[y][x] = pixel(frame * WIDTH + x, y)
        elif mode in ("up", "down"):
            phase, s = phases(HEIGHT, HEIGHT)
            shift = {"in": HEIGHT - s, "hold": 0, "out": -s - 1}[phase]
            if mode == "down":
                shift = -shift
            for y in range(HEIGHT):
                for x in range(WIDTH):
                    grid[y][x] = pixel(x - offset, y - shift)
        elif mode == "laser":
            # Columns appear from the left; the newest one shoots its lit
            # rows to the right edge. Taking down works the same way from
            # the left, with the beams going to the left edge.
            phase, c = phases(WIDTH, WIDTH)
            for y in range(HEIGHT):
                for x in range(WIDTH):
                    if phase == "hold":
                        on = pixel(x - offset, y)
                    elif phase == "in":
                        on = pixel(x - offset, y) if x < c else (
                            x >= c and pixel(c - offset, y))
                    else:
                        on = pixel(x - offset, y) if x > c else pixel(c - offset, y)
                    grid[y][x] = on
        elif mode == "snowflake":
            # The rows fall in from the top one after another, bottom row
            # first, and fall out at the bottom the same way.
            gap = 2
            span = gap * (HEIGHT - 1) + HEIGHT
            phase, s = phases(span, span)
            for r in range(HEIGHT):
                k = HEIGHT - 1 - r  # bottom row starts first
                if phase == "hold":
                    y = r
                elif phase == "in":
                    t = s - k * gap
                    if t < 0:
                        continue
                    y = min(r, t)
                else:
                    t = s - k * gap
                    y = r + max(0, t + 1) if t >= 0 else r
                if 0 <= y < HEIGHT:
                    for x in range(WIDTH):
                        grid[y][x] = grid[y][x] or pixel(x - offset, r)
        else:  # fixed, picture
            cycle = step % (WIDTH * 2 + 20)
            for y in range(HEIGHT):
                for x in range(WIDTH):
                    on = pixel(x - offset, y)
                    if mode == "picture" and abs(x - WIDTH / 2) > cycle / 2:
                        on = False
                    grid[y][x] = on
        if self.blink and int(elapsed * 2.5) % 2:
            grid = [[False] * WIDTH for _ in range(HEIGHT)]
        if self.ants:
            phase = int(elapsed * ANTS_STEPS_PER_SECOND)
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
