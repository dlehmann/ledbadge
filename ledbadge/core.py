"""Rendering and USB protocol for 11x44 LED name badges (USB ID 0416:5020).

On Linux the badge is driven through the hidraw interface, so no extra USB
library is needed; on macOS and Windows the hidapi module is used. Text is
rendered with Pillow from any installed font.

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
import math
import os
import select
import struct
import subprocess
import sys
import time
from dataclasses import asdict, dataclass, fields
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFont

from .pixelfont import PIXEL_FONT_NAME, render_pixel_text

VENDOR_ID = 0x0416
PRODUCT_ID = 0x5020
HDSMART_VENDOR_ID = 0x0483
HDSMART_PRODUCT_ID = 0x5750
HDSMART_USAGE_PAGE = 0x8C
HDSMART_PACKET_PAYLOAD = 52
HDSMART_EFFECTS = {
    "fixed": 0,
    "up": 1,
    "down": 2,
    "left": 3,
    "right": 4,
    "snowflake": 5,
    "picture": 6,
    "animation": 7,
    "laser": 11,
}
HDSMART_ATLAS = bytes.fromhex(
    "00160022002e003a00460052005e006a00760082008effff"
    "8f7777777777778fffffffffdf9fdfdfdfdfdf8fffffffff"
    "8f7777efdfbf7f07ffffffff8f77f7cff7f7778fffffffff"
    "efcfafaf6f87efe7ffffffff077f7f0ff7f7778fffffffff"
    "8f6f7f0f7777778fffffffff076fefdfdfdfdfdfffffffff"
    "8f77778f7777778fffffffff8f77777787f7b78fffffffff"
    "b7574fafd7cbabb7ffff"
)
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

IS_LINUX = sys.platform.startswith("linux")
IS_WINDOWS = sys.platform == "win32"
IS_MACOS = sys.platform == "darwin"

if IS_WINDOWS:
    DEFAULT_FONT = "Arial"
elif IS_MACOS:
    DEFAULT_FONT = "Helvetica"
else:
    DEFAULT_FONT = "DejaVu Sans"
# Used when neither the requested nor the default font is installed.
FALLBACK_FONTS = ("DejaVu Sans", "Arial", "Helvetica", "Liberation Sans", "Noto Sans")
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
    threshold: int = 0  # 0 = FreeType 1-bit, 1..255 = grayscale cutoff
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
        if not 0 <= self.threshold <= 255:
            raise BadgeError("Threshold must be between 0 and 255")


# --------------------------------------------------------------------------- fonts

FONT_EXTENSIONS = (".ttf", ".otf", ".ttc", ".otc")


def _font_dirs() -> list[str]:
    home = os.path.expanduser("~")
    if IS_WINDOWS:
        dirs = [os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")]
        if os.environ.get("LOCALAPPDATA"):
            dirs.append(os.path.join(os.environ["LOCALAPPDATA"], "Microsoft", "Windows", "Fonts"))
        return dirs
    if IS_MACOS:
        return ["/System/Library/Fonts", "/Library/Fonts", os.path.join(home, "Library", "Fonts")]
    return ["/usr/share/fonts", "/usr/local/share/fonts",
            os.path.join(home, ".local", "share", "fonts"), os.path.join(home, ".fonts")]


@lru_cache(maxsize=None)
def _font_index() -> dict[str, list[tuple[str, str, int]]]:
    """Map lower-case family and full font names to (style, file, face index)."""
    index: dict[str, list[tuple[str, str, int]]] = {}
    for base in _font_dirs():
        for root, _dirs, files in os.walk(base):
            for name in files:
                if not name.lower().endswith(FONT_EXTENSIONS):
                    continue
                path = os.path.join(root, name)
                collection = name.lower().endswith((".ttc", ".otc"))
                for face in range(64 if collection else 1):
                    try:
                        family, style = ImageFont.truetype(path, 10, index=face).getname()
                    except (OSError, ValueError):
                        break
                    if not family:
                        continue
                    entry = (style or "Regular", path, face)
                    index.setdefault(family.lower(), []).append(entry)
                    index.setdefault(f"{family} {style}".lower(), []).append(entry)
    return index


_WEIGHTS = (("thin", 100), ("hairline", 100), ("extralight", 200), ("ultralight", 200),
            ("semilight", 350), ("light", 300), ("semibold", 600), ("demibold", 600),
            ("extrabold", 800), ("ultrabold", 800), ("bold", 700), ("black", 900),
            ("heavy", 900), ("medium", 500))


def _weight(style: str) -> int:
    style = style.lower().replace(" ", "").replace("-", "")
    for word, weight in _WEIGHTS:
        if word in style:
            return weight
    return 400  # regular, book, normal, roman, ...


def _pick_face(faces: list[tuple[str, str, int]], bold: bool) -> tuple[str, int]:
    target = 700 if bold else 400

    def score(face):
        style = face[0].lower()
        italic = "italic" in style or "oblique" in style
        return (italic, abs(_weight(style) - target), len(style))
    style, path, face = min(faces, key=score)
    return path, face


@lru_cache(maxsize=None)
def resolve_font(spec: str, bold: bool = False) -> tuple[str, int]:
    """Return (file, face index) for a font file or a name like 'Roboto Condensed'.

    Like fontconfig on Linux, an unknown name falls back to the default font.
    """
    if os.path.isfile(spec):
        return spec, 0
    if IS_LINUX:
        pattern = spec + (":weight=bold" if bold else "")
        try:
            out = subprocess.run(["fc-match", "-f", "%{file}\n%{index}", pattern],
                                 capture_output=True, text=True, check=True).stdout
            path, _, face = out.partition("\n")
            if os.path.isfile(path):
                return path, int(face or 0)
        except (OSError, ValueError, subprocess.CalledProcessError):
            pass
    index = _font_index()
    for name in (spec, DEFAULT_FONT, *FALLBACK_FONTS):
        faces = index.get(name.lower())
        if faces:
            return _pick_face(faces, bold)
    raise BadgeError(f"Font {spec!r} not found")


@lru_cache(maxsize=256)
def _font(path: str, face: int, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(path, size, index=face)


# --------------------------------------------------------------------------- rendering

def _draw_text(text: str, font: ImageFont.FreeTypeFont, spacing: int,
               threshold: int = 0) -> Image.Image:
    """Draw text on a generous canvas; returns the untrimmed 1-bit image."""
    ascent, descent = font.getmetrics()
    advances = [font.getlength(ch) for ch in text]
    width = int(sum(advances) + max(spacing, 0) * len(text) + font.size + 8)
    mode = "L" if threshold else "1"
    fill = 255 if threshold else 1
    img = Image.new(mode, (max(width, 1), ascent + descent + 8), 0)
    draw = ImageDraw.Draw(img)
    if not threshold:
        draw.fontmode = "1"  # no anti-aliasing, crisp LEDs
    if spacing == 0:
        draw.text((4, 4), text, font=font, fill=fill)  # keeps the font's kerning
    else:
        x = 4.0
        for ch, advance in zip(text, advances):
            draw.text((round(x), 4), ch, font=font, fill=fill)
            x += advance + spacing
    if threshold:
        img = img.point(lambda v: 255 if v >= threshold else 0, mode="1")
    return img


def _ink(img: Image.Image) -> Image.Image | None:
    bbox = img.getbbox()
    return img.crop(bbox) if bbox else None


def render_text(text: str, font: str = DEFAULT_FONT, bold: bool = True, size: int = 0,
                spacing: int = 0, max_height: int = HEIGHT,
                max_width: int | None = None, threshold: int = 0) -> tuple[Image.Image, int]:
    """Render text trimmed to its ink. Returns the image and the font size used.

    With size 0 the largest size is picked whose ink fits max_height (and
    max_width, if given). A fixed size that is too high is cut off evenly.
    """
    if font == PIXEL_FONT_NAME:
        if not text.strip():
            return Image.new("1", (1, max_height), 0), 7
        return render_pixel_text(text, spacing)
    path, face = resolve_font(font, bold)
    if not text.strip():
        return Image.new("1", (1, max_height), 0), size or 0
    if size:
        ink = _ink(_draw_text(text, _font(path, face, size), spacing, threshold))
        if ink is None:
            return Image.new("1", (1, max_height), 0), size
        if ink.height > max_height:
            top = (ink.height - max_height) // 2
            ink = ink.crop((0, top, ink.width, top + max_height))
        return ink, size
    ink, used = None, 5
    for candidate in range(24, 4, -1):
        ink = _ink(_draw_text(text, _font(path, face, candidate), spacing, threshold))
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
                                    inner_h, max_w, msg.threshold)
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


def _hidapi():
    """The hidapi module used on macOS and Windows, or None if it is missing."""
    try:
        import hid
    except ImportError:
        return None
    return hid


def pack_hdsmart_bitmap(img: Image.Image) -> bytes:
    """Pack a bitmap for HDSmart 44x11: active-low, MSB-left, 8-column banks."""
    if img.height != HEIGHT or not 1 <= img.width <= 4096:
        raise BadgeError("Images must be 11 pixels high and at most 4096 pixels wide.")
    mono = img.convert("1")
    packed = bytearray([0xFF] * (math.ceil(mono.width / 8) * HEIGHT))
    for x in range(mono.width):
        for y in range(HEIGHT):
            if mono.getpixel((x, y)):
                packed[(x // 8) * HEIGHT + y] &= ~(0x80 >> (x % 8))
    return bytes(packed)


def build_hdsmart_payload(messages: list[Message]) -> bytes:
    """Build an HDSmart V3.7 (HD-framed, 0483:5750) payload for 44x11 badges."""
    if not messages:
        raise BadgeError("Add at least one message")
    if len(messages) > MAX_MESSAGES:
        raise BadgeError(f"The badge stores at most {MAX_MESSAGES} messages")
    blocks = []
    for msg in messages:
        msg.validate()
        bmp, _ = render_message(msg)
        # HDSmart skips the 4 unused bits at the end of every 6-bank (48-px) slice,
        # so wide bitmaps must be packed as 44-px (66-byte) chunks.
        blank_chunk = bytes([0xFF] * (math.ceil(WIDTH / 8) * HEIGHT))
        packed = bytearray(blank_chunk) if msg.mode == "left" else bytearray()
        n_chunks = math.ceil(bmp.width / WIDTH)
        for chunk_idx in range(n_chunks):
            chunk = Image.new("1", (WIDTH, HEIGHT), 0)
            x0 = chunk_idx * WIDTH
            chunk.paste(bmp.crop((x0, 0, min(x0 + WIDTH, bmp.width), HEIGHT)), (0, 0))
            packed += pack_hdsmart_bitmap(chunk)
        if msg.mode == "right":
            packed += blank_chunk
        total_chunks = n_chunks + int(msg.mode in ("left", "right"))
        bits = bytes(packed)
        image_block = struct.pack(">HHB", len(bits) + 5, total_chunks * WIDTH, 0) + bits
        pheader = bytearray(30)
        struct.pack_into(">H", pheader, 0, 30 + len(image_block))
        hold = 0 if msg.mode in ("left", "right") else 3
        pheader[2:6] = bytes([HDSMART_EFFECTS[msg.mode], msg.speed, hold, int(bool(msg.blink))])
        pheader[6] = 1 if msg.frame == "ants" else 0
        pheader[7] = 5  # Default border speed.
        pheader[10] = 1
        pheader[14] = 30
        blocks.append(bytes(pheader) + image_block)
    header = bytearray(100)
    header[0] = WIDTH
    header[49] = len(blocks)
    offset = 100
    for i, block in enumerate(blocks):
        struct.pack_into(">I", header, 50 + i * 4, offset)
        offset += len(block)
    if offset > 65535 or offset + len(HDSMART_ATLAS) > 65535:
        raise BadgeError("Messages exceed the HDSmart badge transfer limit.")
    struct.pack_into(">H", header, 47, offset)
    return bytes(header) + b"".join(blocks) + HDSMART_ATLAS


def hdsmart_frame(command: int, payload: bytes, index: int = 1,
                  count: int | None = None, total: int | None = None) -> bytes:
    if len(payload) > HDSMART_PACKET_PAYLOAD:
        raise BadgeError("A USB frame carries at most 52 bytes.")
    total = len(payload) if total is None else total
    count = max(1, math.ceil(total / HDSMART_PACKET_PAYLOAD)) if count is None else count
    if not 0 <= total <= 65535 or not 1 <= index <= count <= 65535:
        raise BadgeError("Invalid transfer size or sequence.")
    buf = bytearray(REPORT_SIZE)
    struct.pack_into(">2sHHHB", buf, 0, b"HD", total, count, index, command)
    buf[9:9 + len(payload)] = payload
    struct.pack_into(">H", buf, 61, sum(buf[:61]) & 65535)
    buf[63] = 0xAA
    return b"\0" + bytes(buf)


def hdsmart_validate_reply(raw: bytes, command: int, index: int = 1) -> bytes | None:
    b = bytes(raw)
    if len(b) == 65 and b[0] == 0:
        b = b[1:]
    if len(b) != REPORT_SIZE or b[:2] != b"HD" or b[63] != 0xAA:
        raise BadgeError("The badge returned an incomplete or unrecognized USB reply.")
    if int.from_bytes(b[61:63], "big") != (sum(b[:61]) & 65535):
        raise BadgeError("The USB reply failed its checksum. Reconnect the badge and try again.")
    if b[8] != command or int.from_bytes(b[6:8], "big") != index:
        return None
    if b[9] != 0:
        raise BadgeError(f"The badge rejected packet {index} (status {b[9]}).")
    return b


def _is_hdsmart_info(info: dict) -> bool:
    return (info.get("interface_number") in (0, -1)
            and info.get("usage_page") == HDSMART_USAGE_PAGE)


def _find_hidapi_device(hid) -> tuple[str, str] | None:
    for info in hid.enumerate(VENDOR_ID, PRODUCT_ID):
        path = info.get("path")
        if path:
            return (path.decode() if isinstance(path, bytes) else path), "wang"
    for info in hid.enumerate(HDSMART_VENDOR_ID, HDSMART_PRODUCT_ID):
        path = info.get("path")
        if path and _is_hdsmart_info(info):
            return (path.decode() if isinstance(path, bytes) else path), "hdsmart"
    return None


def _find_linux_device() -> tuple[str, str] | None:
    nodes = sorted(glob.glob("/sys/class/hidraw/hidraw*"))
    for vid, pid, proto in (
        (VENDOR_ID, PRODUCT_ID, "wang"),
        (HDSMART_VENDOR_ID, HDSMART_PRODUCT_ID, "hdsmart"),
    ):
        wanted = f"HID_ID=0003:{vid:08X}:{pid:08X}"
        for node in nodes:
            try:
                with open(os.path.join(node, "device", "uevent")) as f:
                    if wanted in f.read():
                        return "/dev/" + os.path.basename(node), proto
            except OSError:
                continue
    return None


def device_protocol(device: str) -> str:
    """Return 'hdsmart' for 0483:5750 badges, otherwise 'wang'."""
    if IS_LINUX:
        try:
            uevent_path = os.path.join("/sys/class/hidraw", os.path.basename(device),
                                       "device", "uevent")
            with open(uevent_path) as f:
                if f"HID_ID=0003:{HDSMART_VENDOR_ID:08X}:{HDSMART_PRODUCT_ID:08X}" in f.read():
                    return "hdsmart"
        except OSError:
            pass
        return "wang"
    hid = _hidapi()
    if hid is None:
        return "wang"
    for info in hid.enumerate(HDSMART_VENDOR_ID, HDSMART_PRODUCT_ID):
        path = info.get("path")
        if path:
            decoded = path.decode() if isinstance(path, bytes) else path
            if decoded == device:
                return "hdsmart"
    return "wang"


def find_device() -> str | None:
    """Return the device of the first connected badge.

    On Linux this is a hidraw node like /dev/hidraw3, elsewhere a hidapi path.
    Checks 0416:5020 (wang) first, then 0483:5750 (HDSmart V3.7).
    """
    if not IS_LINUX:
        hid = _hidapi()
        found = _find_hidapi_device(hid) if hid is not None else None
        return found[0] if found else None
    found = _find_linux_device()
    return found[0] if found else None


def device_writable(device: str) -> bool:
    """Whether we may write to the device (only checked on Linux)."""
    return os.access(device, os.W_OK) if IS_LINUX else True


def _reports(payload: bytes):
    # First byte is the report number; 0 because the badge has none.
    for i in range(0, len(payload), REPORT_SIZE):
        yield b"\0" + payload[i:i + REPORT_SIZE]


def _send_hidapi(payload: bytes, device: str) -> None:
    hid = _hidapi()
    if hid is None:
        raise BadgeError("The Python module hidapi is missing (pip install hidapi).")
    dev = hid.device()
    try:
        dev.open_path(device.encode())
    except (OSError, IOError) as exc:
        raise BadgeError(f"Cannot open the badge: {exc}") from exc
    try:
        for report in _reports(payload):
            if dev.write(report) < 0:
                raise BadgeError(f"Writing to the badge failed: {dev.error()}")
            time.sleep(0.005)
    except (OSError, IOError, ValueError) as exc:
        raise BadgeError(f"Writing to the badge failed: {exc}") from exc
    finally:
        dev.close()


def _hdsmart_exchange(write_fn, read_fn, command: int, payload: bytes,
                      index: int = 1, count: int | None = None,
                      total: int | None = None) -> bytes:
    packet = hdsmart_frame(command, payload, index, count, total)
    if write_fn(packet) != len(packet):
        raise BadgeError("USB write was incomplete. Reconnect the badge.")
    deadline = time.monotonic() + 2.5
    while time.monotonic() < deadline:
        reply = read_fn()
        if reply:
            parsed = hdsmart_validate_reply(reply, command, index)
            if parsed is not None:
                return parsed
    raise BadgeError("The badge did not acknowledge the transfer. Reconnect USB and try again.")


def _send_hdsmart(payload: bytes, device: str) -> None:
    if not IS_LINUX:
        hid = _hidapi()
        if hid is None:
            raise BadgeError("The Python module hidapi is missing (pip install hidapi).")
        dev = hid.device()
        try:
            dev.open_path(device.encode())
        except (OSError, IOError) as exc:
            raise BadgeError(f"Cannot open the badge: {exc}") from exc
        try:
            while dev.read(65, 1):
                pass
            write_fn = dev.write
            read_fn = lambda: dev.read(65, 500)
            info = _hdsmart_exchange(write_fn, read_fn, 3, b"0")
            if (info[10], info[11]) != (WIDTH, HEIGHT):
                raise BadgeError(f"Unsupported HDSmart badge size: {info[10]}x{info[11]}.")
            count = math.ceil(len(payload) / HDSMART_PACKET_PAYLOAD)
            for i in range(count):
                chunk = payload[i * HDSMART_PACKET_PAYLOAD:(i + 1) * HDSMART_PACKET_PAYLOAD]
                _hdsmart_exchange(write_fn, read_fn, 0, chunk, i + 1, count, len(payload))
        except (OSError, IOError, ValueError) as exc:
            raise BadgeError(f"Writing to the badge failed: {exc}") from exc
        finally:
            dev.close()
        return
    try:
        fd = os.open(device, os.O_RDWR)
    except PermissionError as exc:
        raise BadgeError(f"No permission to write {device}. {UDEV_HINT}") from exc
    except OSError as exc:
        raise BadgeError(f"Cannot open {device}: {exc}") from exc
    try:
        while select.select([fd], [], [], 0.001)[0]:
            os.read(fd, 65)
        write_fn = lambda pkt: os.write(fd, pkt)
        read_fn = lambda: os.read(fd, 65) if select.select([fd], [], [], 0.5)[0] else b""
        info = _hdsmart_exchange(write_fn, read_fn, 3, b"0")
        if (info[10], info[11]) != (WIDTH, HEIGHT):
            raise BadgeError(f"Unsupported HDSmart badge size: {info[10]}x{info[11]}.")
        count = math.ceil(len(payload) / HDSMART_PACKET_PAYLOAD)
        for i in range(count):
            chunk = payload[i * HDSMART_PACKET_PAYLOAD:(i + 1) * HDSMART_PACKET_PAYLOAD]
            _hdsmart_exchange(write_fn, read_fn, 0, chunk, i + 1, count, len(payload))
    except OSError as exc:
        raise BadgeError(f"Writing to {device} failed: {exc}") from exc
    finally:
        os.close(fd)


def send_messages(messages: list[Message], brightness: int = 100,
                  device: str | None = None) -> tuple[str, int]:
    """Encode and write messages using the protocol matching the connected badge."""
    device = device or find_device()
    if not device:
        raise BadgeError("No LED badge found. Plug it in with a data cable "
                         "(many badges ship with a charge-only cable).")
    if device_protocol(device) == "hdsmart":
        payload = build_hdsmart_payload(messages)
        _send_hdsmart(payload, device)
        return device, len(payload)
    payload = build_payload(messages, brightness)
    send(payload, device)
    return device, len(payload)


def send(payload: bytes, device: str | None = None) -> str:
    """Write a payload to the badge; returns the device used."""
    device = device or find_device()
    if not device:
        raise BadgeError("No LED badge found. Plug it in with a data cable "
                         "(many badges ship with a charge-only cable).")
    if not IS_LINUX:
        _send_hidapi(payload, device)
        return device
    try:
        with open(device, "wb", buffering=0) as f:
            for report in _reports(payload):
                f.write(report)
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
