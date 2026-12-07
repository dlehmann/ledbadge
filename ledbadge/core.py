"""Rendering and USB protocol for 11x44 LED name badges (USB ID 0416:5020).

The badge is driven through the Linux hidraw interface, so no extra USB
library is needed. Text is rendered with Pillow from any installed font.

Protocol summary (64-byte HID output reports, no report ID):
  header (64 bytes):
    0..4    b"wang\\0"
    5       brightness (0x00=100%, 0x10=75%, 0x20=50%, 0x40=25%)
    6       blink bitmask, one bit per message
    7       marching-ants border bitmask, one bit per message
    8..15   per message: (speed - 1) << 4 | mode
    16..31  per message: length in 8-pixel columns, big endian
    38..43  timestamp (yy, mm, dd, hh, mm, ss)
  followed by the bitmaps of all messages, padded to a multiple of 64 bytes.
  A bitmap is a sequence of 8-pixel-wide columns, each made of 11 bytes
  (one byte per row, MSB is the leftmost pixel).
"""

from __future__ import annotations

import datetime
import glob
import json
import os
import subprocess
import time
from dataclasses import asdict, dataclass, fields
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFont

VENDOR_ID = 0x0416
PRODUCT_ID = 0x5020
HEIGHT = 11
WIDTH = 44
MAX_MESSAGES = 8
MAX_BYTES = 8192
REPORT_SIZE = 64

# The index of a mode is its protocol value.
MODES = ["left", "right", "up", "down", "fixed", "animation", "snowflake", "picture", "laser"]
# Modes that show the message standing still at some point; text is shrunk to fit.
STATIC_MODES = {"up", "down", "fixed", "snowflake", "picture", "laser"}
# "ants" is drawn by the badge itself, all other frames are part of the bitmap.
FRAMES = ["none", "ants", "solid", "dotted", "lines", "corners", "rounded"]
BRIGHTNESS = {100: 0x00, 75: 0x10, 50: 0x20, 25: 0x40}

DEFAULT_FONT = "DejaVu Sans"
MIN_SPACING = -1
MAX_SPACING = 4
UDEV_HINT = ("Install the udev rule 70-ledbadge.rules from the ledbadge package "
             "and replug the badge.")


class BadgeError(Exception):
    """A problem the user can fix, with a message meant for them."""


@dataclass
class Message:
    """One of the up to eight messages stored on the badge."""

    text: str = ""
    # A drawn or imported bitmap: rows of "#" (on) and "." (off). Replaces text.
    pixels: list[str] | None = None
    font: str = DEFAULT_FONT
    bold: bool = True
    size: int = 0  # font size in pixels, 0 = fit automatically
    spacing: int = 0  # extra pixels between letters
    frame: str = "none"
    mode: str = "left"
    speed: int = 4  # 1..8
    blink: bool = False

    @classmethod
    def from_dict(cls, data: dict) -> "Message":
        known = {f.name for f in fields(cls)}
        msg = cls(**{k: v for k, v in data.items() if k in known})
        msg.validate()
        return msg

    def to_dict(self) -> dict:
        return asdict(self)

    def validate(self) -> None:
        if self.mode not in MODES:
            raise BadgeError(f"Unknown mode {self.mode!r}")
        if self.frame not in FRAMES:
            raise BadgeError(f"Unknown frame {self.frame!r}")
        if not 1 <= self.speed <= 8:
            raise BadgeError(f"Speed must be between 1 and 8, not {self.speed}")
        if not MIN_SPACING <= self.spacing <= MAX_SPACING:
            raise BadgeError(f"Spacing must be between {MIN_SPACING} and {MAX_SPACING}")


# --------------------------------------------------------------------------- fonts

@lru_cache(maxsize=None)
def resolve_font(spec: str, bold: bool = False) -> str:
    """Return the font file for a path or a fontconfig name like 'Roboto Condensed'."""
    if os.path.isfile(spec):
        return spec
    pattern = spec + (":weight=bold" if bold else "")
    try:
        path = subprocess.run(["fc-match", "-f", "%{file}", pattern],
                              capture_output=True, text=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        path = ""
    if not os.path.isfile(path):
        raise BadgeError(f"Font {spec!r} not found")
    return path


@lru_cache(maxsize=256)
def _font(path: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(path, size)


# --------------------------------------------------------------------------- rendering

def _draw_text(text: str, font: ImageFont.FreeTypeFont, spacing: int) -> Image.Image:
    """Draw text on a generous canvas; returns the untrimmed 1-bit image."""
    ascent, descent = font.getmetrics()
    advances = [font.getlength(ch) for ch in text]
    width = int(sum(advances) + max(spacing, 0) * len(text) + font.size + 8)
    img = Image.new("1", (max(width, 1), ascent + descent + 8), 0)
    draw = ImageDraw.Draw(img)
    draw.fontmode = "1"  # no anti-aliasing, crisp LEDs
    if spacing == 0:
        draw.text((4, 4), text, font=font, fill=1)  # keeps the font's kerning
    else:
        x = 4.0
        for ch, advance in zip(text, advances):
            draw.text((round(x), 4), ch, font=font, fill=1)
            x += advance + spacing
    return img


def _ink(img: Image.Image) -> Image.Image | None:
    bbox = img.getbbox()
    return img.crop(bbox) if bbox else None


def render_text(text: str, font: str = DEFAULT_FONT, bold: bool = True, size: int = 0,
                spacing: int = 0, max_height: int = HEIGHT,
                max_width: int | None = None) -> tuple[Image.Image, int]:
    """Render text trimmed to its ink. Returns the image and the font size used.

    With size 0 the largest size is picked whose ink fits max_height (and
    max_width, if given). A fixed size that is too high is cut off evenly.
    """
    path = resolve_font(font, bold)
    if not text.strip():
        return Image.new("1", (1, max_height), 0), size or 0
    if size:
        ink = _ink(_draw_text(text, _font(path, size), spacing))
        if ink is None:
            return Image.new("1", (1, max_height), 0), size
        if ink.height > max_height:
            top = (ink.height - max_height) // 2
            ink = ink.crop((0, top, ink.width, top + max_height))
        return ink, size
    ink, used = None, 5
    for candidate in range(24, 4, -1):
        ink = _ink(_draw_text(text, _font(path, candidate), spacing))
        used = candidate
        if ink is None:
            return Image.new("1", (1, max_height), 0), candidate
        if ink.height <= max_height and (max_width is None or ink.width <= max_width):
            break
    if ink.height > max_height:
        ink = ink.crop((0, 0, ink.width, max_height))
    return ink, used


def pixels_to_image(rows: list[str]) -> Image.Image:
    width = max((len(r) for r in rows), default=1) or 1
    img = Image.new("1", (width, HEIGHT), 0)
    px = img.load()
    for y, row in enumerate(rows[:HEIGHT]):
        for x, ch in enumerate(row):
            if ch == "#":
                px[x, y] = 1
    return img


def image_to_pixels(img: Image.Image) -> list[str]:
    img = img.convert("1")
    px = img.load()
    return ["".join("#" if px[x, y] else "." for x in range(img.width))
            for y in range(min(img.height, HEIGHT))]


def load_image(path: str, threshold: int = 128, invert: bool = False) -> list[str]:
    """Load an image file and convert it to badge pixels (11 rows)."""
    try:
        img = Image.open(path).convert("RGBA")
    except OSError as exc:
        raise BadgeError(f"Cannot open image {path}: {exc}") from exc
    # Transparent pixels count as background.
    background = Image.new("RGBA", img.size, (255, 255, 255, 255))
    img = Image.alpha_composite(background, img).convert("L")
    if img.height != HEIGHT:
        width = max(1, round(img.width * HEIGHT / img.height))
        img = img.resize((width, HEIGHT), Image.LANCZOS)
    img = img.point(lambda v: 255 if (v < threshold) != invert else 0).convert("1")
    return image_to_pixels(img)


def frame_pixel(kind: str, x: int, y: int, width: int = WIDTH, height: int = HEIGHT) -> bool:
    """Whether a pixel belongs to a drawn frame (not used for "ants")."""
    edge = x in (0, width - 1) or y in (0, height - 1)
    corner = x in (0, width - 1) and y in (0, height - 1)
    if kind == "solid":
        return edge
    if kind == "dotted":
        return edge and (x + y) % 2 == 0
    if kind == "lines":
        return y in (0, height - 1)
    if kind == "corners":
        return edge and (x < 4 or x > width - 5) and (y < 3 or y > height - 4)
    if kind == "rounded":
        return edge and not corner
    return False


ANTS_STEPS_PER_SECOND = 10  # measured on a real badge


def ants_pixel(x: int, y: int, phase: int, width: int = WIDTH, height: int = HEIGHT) -> bool:
    """The badge's own marching-ants border at a given phase.

    Measured on a real badge: every fourth LED of the outermost ring is lit
    and the dots move counter-clockwise, one LED per step. The top and bottom
    rows own the corners; the bottom row and the left column are out of step
    with the others by two LEDs.
    """
    p = -phase
    if y == 0:
        return (x - p) % 4 == 0
    if y == height - 1:
        return (x + p - 2) % 4 == 0
    if x == width - 1:
        return (y - p - 1) % 4 == 0
    if x == 0:
        return (y + p) % 4 == 0
    return False


def drawn_frame(msg: Message) -> bool:
    return msg.frame not in ("none", "ants")


def render_message(msg: Message) -> tuple[Image.Image, int]:
    """Render a message to its final 11-pixel-high bitmap.

    Returns the bitmap and the font size used (0 for drawings).
    """
    framed = drawn_frame(msg)
    bordered = msg.frame != "none"  # the badge's own ants need the same margin
    static = msg.mode in STATIC_MODES
    inner_h = HEIGHT - 2 if bordered else HEIGHT
    if msg.pixels:
        content, size = pixels_to_image(msg.pixels), 0
    else:
        max_w = (WIDTH - 4 if bordered else WIDTH) if static else None
        content, size = render_text(msg.text, msg.font, msg.bold, msg.size, msg.spacing,
                                    inner_h, max_w)
    if static:
        width = max(WIDTH, content.width)
    elif bordered:
        width = content.width + 6
    else:
        width = content.width
    out = Image.new("1", (width, HEIGHT), 0)
    out.paste(content, ((width - content.width) // 2, (HEIGHT - content.height) // 2))
    if framed:
        px = out.load()
        for y in range(HEIGHT):
            for x in range(width):
                if frame_pixel(msg.frame, x, y, width, HEIGHT):
                    px[x, y] = 1
    return out, size


def badge_bitmap(msg: Message) -> Image.Image:
    """The bitmap as it has to be sent so the badge shows what the preview shows.

    With the marching-ants border switched on, the badge draws the picture one
    column further to the right; this is undone here by shifting it left.
    """
    img = render_message(msg)[0]
    if msg.frame == "ants" and img.width > 1:
        shifted = Image.new("1", img.size, 0)
        shifted.paste(img.crop((1, 0, img.width, img.height)), (0, 0))
        img = shifted
    return img


def bitmap_rows(img: Image.Image) -> list[list[bool]]:
    px = img.load()
    return [[bool(px[x, y]) for x in range(img.width)] for y in range(img.height)]


# --------------------------------------------------------------------------- protocol

def to_columns(img: Image.Image) -> tuple[int, bytes]:
    """Encode a bitmap as badge columns: 11 bytes per 8-pixel-wide column."""
    columns = (img.width + 7) // 8
    px = img.load()
    data = bytearray()
    for col in range(columns):
        for row in range(HEIGHT):
            byte = 0
            for bit in range(8):
                x = col * 8 + bit
                if x < img.width and px[x, row]:
                    byte |= 0x80 >> bit
            data.append(byte)
    return columns, bytes(data)


def build_payload(messages: list[Message], brightness: int = 100) -> bytes:
    if not messages:
        raise BadgeError("Add at least one message")
    if len(messages) > MAX_MESSAGES:
        raise BadgeError(f"The badge stores at most {MAX_MESSAGES} messages")
    if brightness not in BRIGHTNESS:
        raise BadgeError("Brightness must be 25, 50, 75 or 100")
    header = bytearray(REPORT_SIZE)
    header[0:5] = b"wang\0"
    header[5] = BRIGHTNESS[brightness]
    body = bytearray()
    for i, msg in enumerate(messages):
        msg.validate()
        columns, data = to_columns(badge_bitmap(msg))
        body += data
        if msg.blink:
            header[6] |= 1 << i
        if msg.frame == "ants":
            header[7] |= 1 << i
        header[8 + i] = ((msg.speed - 1) << 4) | MODES.index(msg.mode)
        header[16 + 2 * i] = columns >> 8
        header[17 + 2 * i] = columns & 0xFF
    now = datetime.datetime.now()
    header[38:44] = bytes((now.year % 100, now.month, now.day, now.hour, now.minute, now.second))
    payload = bytes(header) + bytes(body)
    if len(payload) % REPORT_SIZE:
        payload += bytes(REPORT_SIZE - len(payload) % REPORT_SIZE)
    if len(payload) > MAX_BYTES:
        raise BadgeError(f"Too much content: {len(payload)} bytes, the badge stores {MAX_BYTES}")
    return payload


def find_device() -> str | None:
    """Return the hidraw device node of the first connected badge."""
    wanted = f"HID_ID=0003:{VENDOR_ID:08X}:{PRODUCT_ID:08X}"
    for node in sorted(glob.glob("/sys/class/hidraw/hidraw*")):
        try:
            with open(os.path.join(node, "device", "uevent")) as f:
                if wanted in f.read():
                    return "/dev/" + os.path.basename(node)
        except OSError:
            continue
    return None


def send(payload: bytes, device: str | None = None) -> str:
    """Write a payload to the badge; returns the device node used."""
    device = device or find_device()
    if not device:
        raise BadgeError("No LED badge found. Plug it in with a data cable "
                         "(many badges ship with a charge-only cable).")
    try:
        with open(device, "wb", buffering=0) as f:
            for i in range(0, len(payload), REPORT_SIZE):
                # First byte is the report number; 0 because the badge has none.
                f.write(b"\0" + payload[i:i + REPORT_SIZE])
                time.sleep(0.005)
    except PermissionError as exc:
        raise BadgeError(f"No permission to write {device}. {UDEV_HINT}") from exc
    except OSError as exc:
        raise BadgeError(f"Writing to {device} failed: {exc}") from exc
    return device


# --------------------------------------------------------------------------- presets

def save_preset(path: str, messages: list[Message], brightness: int) -> None:
    data = {"version": 1, "brightness": brightness,
            "messages": [m.to_dict() for m in messages]}
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def load_preset(path: str) -> tuple[list[Message], int]:
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        messages = [Message.from_dict(m) for m in data["messages"]][:MAX_MESSAGES]
        brightness = int(data.get("brightness", 100))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise BadgeError(f"Cannot read preset {path}: {exc}") from exc
    if brightness not in BRIGHTNESS:
        brightness = 100
    return messages, brightness


def preview_text(img: Image.Image) -> str:
    """ASCII-art preview of a bitmap for the terminal."""
    px = img.load()
    return "\n".join("".join("█" if px[x, y] else "·" for x in range(img.width))
                     for y in range(img.height))
