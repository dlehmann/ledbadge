<p align="center">
  <img src="data/ledbadge-studio.svg" width="128" height="128" alt="LED badge studio logo">
</p>

<h1 align="center">ledbadge</h1>

Program the cheap USB LED name badges (11 × 44 pixels, USB ID `0416:5020`,
often sold as "LED name badge" and reported as *Winbond CH546*) on Linux,
macOS and Windows.

**LED badge studio** is a graphical editor with a live preview of the badge.
The **`ledbadge`** command does the same from the terminal.

![Main window](docs/screenshots/main-window.png)

## Features

- Up to 8 messages, each with its own text, font, effect and frame. The badge
  cycles through them, or you pick one with the button on the badge.
- Live, animated preview of the 44 × 11 LED matrix, including scrolling,
  blinking and the marching-ants border.
- Any installed font, bold or regular, with automatic or manual size and
  adjustable letter spacing (-1 to +4 pixels). In static effects, text is
  shrunk automatically until it fits the display.
- All effects of the badge: scroll left / right, up, down, fixed, animation,
  snowflake, curtain and laser, with 8 speeds and 4 brightness levels.
- Frames: the badge's own animated *marching ants*, plus solid, dotted, lines,
  corners and rounded frames drawn into the picture.
- Pixel editor to draw messages by hand, and image import (PNG, JPEG, SVG, …).
- Presets: save and load your messages as JSON files; the last session is
  restored automatically.
- On Linux no extra USB library is needed: the badge is driven through
  `hidraw`. The macOS and Windows apps bring everything they need.
- English and German user interface (picked from your system language).

| Fixed text with a solid frame | Snowflake effect with marching ants |
| --- | --- |
| ![Fixed text with a solid frame](docs/screenshots/fixed-frame.png) | ![Snowflake effect with marching ants](docs/screenshots/snowflake-ants.png) |

![Pixel editor](docs/screenshots/pixel-editor.png)

## Installation

Packages for CachyOS / Arch Linux, Debian / Ubuntu, macOS and Windows are
attached to every [release](https://github.com/dlehmann/ledbadge/releases).

**CachyOS / Arch Linux**

```bash
sudo pacman -U ledbadge-*-any.pkg.tar.zst
```

or build it from this repository:

```bash
makepkg -si
```

**Debian / Ubuntu** (needs PySide6, i.e. Debian 13 "trixie" / Ubuntu 24.10 or newer)

```bash
sudo apt install ./ledbadge_*_all.deb
```

or build it with `packaging/debian/build-deb.sh`.

The packages install a udev rule (`70-ledbadge.rules`) that gives the
logged-in user access to the badge. **Replug the badge** after installing.

**macOS** (Apple silicon)

Open `ledbadge-studio-*-macos-arm64.dmg` and drag **LED badge studio** into
*Applications*. The app is not notarized by Apple, so macOS blocks it on the
first start: open *System Settings → Privacy & Security* and click
**Open Anyway**, or run

```bash
xattr -dr com.apple.quarantine "/Applications/LED badge studio.app"
```

**Windows**

Download `ledbadge-studio-*-windows-x64.exe` and start it; no installation is
needed. The program is not signed, so Windows SmartScreen may warn about it:
click **More info → Run anyway**. Windows talks to the badge with its built-in
HID driver.

The macOS and Windows apps are built with `packaging/desktop/build.py`.

> Many badges ship with a charge-only USB cable. If the badge doesn't show up
> (in `lsusb` on Linux), try another cable.

## Usage

Start **LED badge studio** from your application menu, edit your messages and
click **Send to badge** (<kbd>Ctrl</kbd>+<kbd>Enter</kbd>).

From the terminal:

```bash
ledbadge "Hello World"
ledbadge -m fixed --frame solid "Hi!"
ledbadge -s 6 --blink 0,1 "First message" "Second message"
ledbadge -m fixed,left -f "Roboto Condensed,DejaVu Sans" --spacing 0,2 "DENNIS" "Dennis"
ledbadge @logo.png
ledbadge -p examples/dennis.json     # send a preset saved by LED badge studio
ledbadge -n "Preview only"           # print an ASCII preview, don't send
```

| Option | Description |
| --- | --- |
| `-m`, `--mode` | `left`, `right`, `up`, `down`, `fixed`, `animation`, `snowflake`, `picture` (curtain), `laser` |
| `-s`, `--speed` | speed 1–8 |
| `-b`, `--brightness` | 25, 50, 75 or 100 (all messages) |
| `--blink` | blinking messages |
| `--frame` | `none`, `ants`, `solid`, `dotted`, `lines`, `corners`, `rounded` (`--ants` is short for `--frame ants`) |
| `-f`, `--font` | font name like `"Roboto Condensed"` or a font file (default: DejaVu Sans) |
| `--regular` | regular instead of bold font |
| `--size` | font size in pixels, `0` fits automatically |
| `--spacing` | extra pixels between letters, -1 to 4 |
| `-p`, `--preset` | send a preset (JSON) saved by LED badge studio |
| `--invert-image` | light up bright instead of dark image pixels |
| `-n`, `--dry-run` | print an ASCII preview without sending |

Mode, speed, blink, frame, font, size and spacing accept comma-separated lists
with one value per message; a shorter list repeats its last value. Prefix an
argument with `@` to use an image file instead of text.

## How it works

The badge is a HID device that accepts 64-byte reports. ledbadge renders each
message with Pillow into a 1-bit bitmap that is 11 pixels high and sends a
header (effect, speed, blink, border and length per message) followed by the
bitmaps. The protocol is documented at the top of
[`ledbadge/core.py`](ledbadge/core.py).

The preview imitates the badge's effects with timings measured on a real badge
(speeds other than 4 and 6 are interpolated, so they may differ slightly). The
badge draws pictures with the marching-ants border one column further to the
right; ledbadge compensates for this when sending.

## Development

```bash
python3 -m ledbadge -n "Test"        # command line from the source tree
python3 -m ledbadge.gui              # LED badge studio from the source tree
python3 tools/screenshots.py         # regenerate the README screenshots
```

Pushing a tag like `v1.2.3` builds both packages and publishes a release. The
tag must match `pkgver` in `PKGBUILD` and `__version__` in
`ledbadge/__init__.py`.

## License

[MIT](LICENSE)
