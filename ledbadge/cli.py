"""Command line interface: ledbadge "Hello" "World" -m fixed,left"""

import argparse
import sys

from . import __version__
from .core import (BRIGHTNESS, DEFAULT_FONT, FRAMES, MAX_MESSAGES, MODES, BadgeError,
                   Message, build_payload, load_image, load_preset, preview_text,
                   render_message, send_messages)


def per_message(value, count, convert, name):
    """Expand a comma-separated option to one value per message.

    A single value applies to all messages; a shorter list repeats its last value.
    """
    items = [v.strip() for v in str(value).split(",")]
    if len(items) > count:
        raise BadgeError(f"--{name}: {len(items)} values given for {count} messages")
    items += [items[-1]] * (count - len(items))
    try:
        return [convert(v) for v in items]
    except ValueError:
        raise BadgeError(f"--{name}: invalid value in {value!r}") from None


def _choice(options):
    def convert(value):
        if value not in options:
            raise ValueError(value)
        return value
    return convert


def _flag(value):
    if value not in ("0", "1"):
        raise ValueError(value)
    return value == "1"


def parse_args(argv):
    p = argparse.ArgumentParser(
        prog="ledbadge",
        description="Write text or images to a USB LED name badge (11x44, USB ID 0416:5020).",
        epilog="Prefix an argument with @ to load an image file, e.g. @logo.png. "
               "Mode, speed, blink, frame, font, size and spacing accept comma-separated "
               "lists with one value per message, e.g. -m fixed,left --blink 0,1. "
               "Use the graphical editor ledbadge-studio for a live preview.",
    )
    p.add_argument("messages", nargs="*", help=f"up to {MAX_MESSAGES} texts, or @image.png")
    p.add_argument("-p", "--preset", help="send a preset saved by ledbadge-studio (JSON)")
    p.add_argument("-m", "--mode", default="left", help=f"{', '.join(MODES)} (default: left)")
    p.add_argument("-s", "--speed", default="4", help="speed 1-8 (default: 4)")
    p.add_argument("-b", "--brightness", type=int, choices=sorted(BRIGHTNESS), default=100,
                   help="brightness in percent (default: 100)")
    p.add_argument("--blink", nargs="?", const="1", default="0", metavar="0,1,...",
                   help="let the messages blink")
    p.add_argument("--frame", default="none", help=f"{', '.join(FRAMES)} (default: none)")
    p.add_argument("--ants", action="store_true", help="short for --frame ants")
    p.add_argument("-f", "--font", default=DEFAULT_FONT,
                   help=f"font name like 'Roboto Condensed' or a font file (default: {DEFAULT_FONT})")
    p.add_argument("--regular", action="store_true", help="use the regular instead of the bold font")
    p.add_argument("--size", default="0", help="font size in pixels, 0 = fit (default: 0)")
    p.add_argument("--spacing", default="0", help="extra pixels between letters, -1 to 4")
    p.add_argument("--threshold", default="0",
                   help="grayscale cutoff 1-255, or 0 for FreeType 1-bit (default: 0)")
    p.add_argument("--invert-image", action="store_true",
                   help="light up bright instead of dark image pixels")
    p.add_argument("-d", "--device", help="device: hidraw node on Linux, hidapi path elsewhere (default: auto-detect)")
    p.add_argument("-n", "--dry-run", action="store_true", help="only print a preview")
    p.add_argument("-V", "--version", action="version", version=f"%(prog)s {__version__}")
    args = p.parse_args(argv)
    if not args.messages and not args.preset:
        p.error("give at least one message or --preset")
    if len(args.messages) > MAX_MESSAGES:
        p.error(f"at most {MAX_MESSAGES} messages are supported")
    return args


def messages_from_args(args) -> list[Message]:
    n = len(args.messages)
    modes = per_message(args.mode, n, _choice(MODES), "mode")
    speeds = per_message(args.speed, n, int, "speed")
    blinks = per_message(args.blink, n, _flag, "blink")
    frames = per_message("ants" if args.ants else args.frame, n, _choice(FRAMES), "frame")
    fonts = per_message(args.font, n, str, "font")
    sizes = per_message(args.size, n, int, "size")
    spacings = per_message(args.spacing, n, int, "spacing")
    thresholds = per_message(args.threshold, n, int, "threshold")
    messages = []
    for i, text in enumerate(args.messages):
        msg = Message(font=fonts[i], bold=not args.regular, size=sizes[i], spacing=spacings[i],
                      threshold=thresholds[i], frame=frames[i], mode=modes[i],
                      speed=speeds[i], blink=blinks[i])
        if text.startswith("@"):
            msg.pixels = load_image(text[1:], invert=args.invert_image)
        else:
            msg.text = text
        msg.validate()
        messages.append(msg)
    return messages


def console_safe(text: str) -> str:
    """Use plain ASCII for the preview if the console can't show it (e.g. cp1252)."""
    try:
        text.encode(sys.stdout.encoding or "ascii")
    except UnicodeEncodeError:
        return text.replace("\u2588", "#").replace("\u00b7", ".")
    return text


def main(argv=None) -> int:
    args = parse_args(argv)
    try:
        if args.preset:
            messages, brightness = load_preset(args.preset)
            messages += messages_from_args(args) if args.messages else []
            if args.brightness != 100:
                brightness = args.brightness
        else:
            messages, brightness = messages_from_args(args), args.brightness
        for msg in messages:
            print(console_safe(preview_text(render_message(msg)[0])) + "\n")
        payload = build_payload(messages, brightness)
        if args.dry_run:
            print(f"{len(payload)} bytes, not sent (dry run)")
            return 0
        device, sent_bytes = send_messages(messages, brightness, args.device)
    except BadgeError as exc:
        print(f"ledbadge: {exc}", file=sys.stderr)
        return 1
    print(f"Sent {sent_bytes} bytes to {device}")
    return 0
