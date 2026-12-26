"""LED badge studio: graphical editor for USB LED name badges."""

import copy
import os
import sys

from PySide6.QtCore import QLocale, QSize, Qt, QTimer
from PySide6.QtGui import QFont, QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import (QApplication, QButtonGroup, QCheckBox, QFileDialog, QFontComboBox,
                               QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QMainWindow, QMessageBox,
                               QPushButton, QSizePolicy, QSlider, QSplitter, QToolButton, QVBoxLayout,
                               QWidget)

from . import __version__, i18n
from .core import (DEFAULT_FONT, FRAMES, MAX_MESSAGES, MAX_SPACING, MIN_SPACING, MODES,
                   PIXEL_FONT_NAME, BadgeError, Message,
                   bitmap_rows, build_payload, device_writable, find_device, image_to_pixels, load_image,
                   load_preset, render_message, save_preset, send_messages)
from .i18n import tr
from .pixeleditor import PixelEditor
from .preview import LedPreview, frame_pixmap

APP_ID = "ledbadge-studio"
BRIGHTNESS_STEPS = [25, 50, 75, 100]

MODE_LABELS = {
    "left": "Scroll left", "right": "Scroll right", "up": "Up", "down": "Down",
    "fixed": "Fixed", "animation": "Animation", "snowflake": "Snowflake",
    "picture": "Curtain", "laser": "Laser",
}
MODE_ICONS = {
    "left": ["go-previous"], "right": ["go-next"], "up": ["go-up"], "down": ["go-down"],
    "fixed": ["window-pin", "pin"], "animation": ["media-playback-start"],
    "snowflake": ["weather-snow", "weather-snow-scattered"],
    "picture": ["view-split-left-right", "object-columns"],
    "laser": ["flashlight-on", "draw-line", "games-hint"],
}
FRAME_LABELS = {
    "none": "None", "ants": "Ants (badge)", "solid": "Solid", "dotted": "Dotted",
    "lines": "Lines", "corners": "Corners", "rounded": "Rounded",
}


def theme_icon(names):
    for name in names:
        if QIcon.hasThemeIcon(name):
            return QIcon.fromTheme(name)
    return QIcon()


def config_dir():
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or os.path.expanduser("~")
    elif sys.platform == "darwin":
        base = os.path.expanduser("~/Library/Application Support")
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return os.path.join(base, "ledbadge")


def session_path():
    return os.path.join(config_dir(), "session.json")


def section_label(text):
    label = QLabel(text)
    font = label.font()
    font.setBold(True)
    label.setFont(font)
    return label


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("LED badge studio")
        self.messages = [Message(text="Hello")]
        self.brightness = 100
        self.current = 0
        self.loading = False
        self.preset_path = None

        self.save_timer = QTimer(self, singleShot=True, interval=500, timeout=self.save_session)
        self.device_timer = QTimer(self, interval=2000, timeout=self.update_device_status)

        self.build_ui()
        self.restore_session()
        self.update_device_status()
        self.device_timer.start()

    # ------------------------------------------------------------------ layout

    def build_ui(self):
        # Messages list
        self.slot_list = QListWidget()
        self.slot_list.setIconSize(QSize(16, 16))
        self.slot_list.currentRowChanged.connect(self.select_message)
        self.add_btn = self.tool_button("list-add", tr("Add message"), self.add_message)
        self.remove_btn = self.tool_button("list-remove", tr("Remove message"), self.remove_message)
        self.up_btn = self.tool_button("go-up", tr("Move up"), lambda: self.move_message(-1))
        self.down_btn = self.tool_button("go-down", tr("Move down"), lambda: self.move_message(1))
        list_buttons = QHBoxLayout()
        for b in (self.add_btn, self.remove_btn):
            list_buttons.addWidget(b)
        list_buttons.addStretch()
        for b in (self.up_btn, self.down_btn):
            list_buttons.addWidget(b)
        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.addWidget(section_label(tr("Messages")))
        left_layout.addWidget(self.slot_list)
        left_layout.addLayout(list_buttons)

        # Preview
        self.preview = LedPreview()

        # Text row
        self.text_edit = QLineEdit(placeholderText=tr("Your text"))
        self.text_edit.textEdited.connect(self.text_changed)
        self.draw_btn = QPushButton(QIcon.fromTheme("draw-freehand"), tr("Draw…"))
        self.draw_btn.setToolTip(tr("Draw the message pixel by pixel"))
        self.draw_btn.clicked.connect(self.edit_pixels)
        self.image_btn = QPushButton(QIcon.fromTheme("insert-image"), tr("Image…"))
        self.image_btn.setToolTip(tr("Import an image"))
        self.image_btn.clicked.connect(self.import_image)
        text_row = QHBoxLayout()
        text_row.addWidget(self.text_edit, 1)
        text_row.addWidget(self.draw_btn)
        text_row.addWidget(self.image_btn)
        self.drawing_note = QLabel(tr("This message is a drawing. Type text to replace it."))
        self.drawing_note.setEnabled(False)

        # Font
        self.font_box = QFontComboBox()
        self.font_box.setFontFilters(QFontComboBox.ScalableFonts)
        self.font_box.currentFontChanged.connect(self.controls_changed)
        self.pixel_font_box = QCheckBox(tr("LED 5×7"))
        self.pixel_font_box.setToolTip(tr("Built-in crisp pixel font (fits inside borders)"))
        self.pixel_font_box.toggled.connect(self.controls_changed)
        self.bold_btn = self.tool_button("format-text-bold", tr("Bold"), self.controls_changed)
        self.bold_btn.setCheckable(True)
        font_row = QHBoxLayout()
        font_row.addWidget(self.font_box, 1)
        font_row.addWidget(self.pixel_font_box)
        font_row.addWidget(self.bold_btn)

        self.auto_size = QCheckBox(tr("Auto"))
        self.auto_size.setToolTip(tr("Use the largest size that fits"))
        self.auto_size.toggled.connect(self.auto_size_toggled)
        self.size_slider = QSlider(Qt.Horizontal, minimum=5, maximum=24)
        self.size_slider.valueChanged.connect(self.size_moved)
        self.size_label = QLabel()
        self.size_label.setMinimumWidth(48)
        self.spacing_slider = QSlider(Qt.Horizontal, minimum=MIN_SPACING, maximum=MAX_SPACING)
        self.spacing_slider.valueChanged.connect(self.controls_changed)
        self.spacing_label = QLabel()
        self.spacing_label.setMinimumWidth(48)
        self.threshold_slider = QSlider(Qt.Horizontal, minimum=0, maximum=255)
        self.threshold_slider.setToolTip(tr("0 = FreeType 1-bit; 1–255 = grayscale cutoff"))
        self.threshold_slider.valueChanged.connect(self.controls_changed)
        self.threshold_label = QLabel()
        self.threshold_label.setMinimumWidth(48)

        size_grid = QGridLayout()
        size_head = QHBoxLayout()
        size_head.addWidget(QLabel(tr("Size")))
        size_head.addStretch()
        size_head.addWidget(self.auto_size)
        size_grid.addLayout(size_head, 0, 0, 1, 2)
        size_grid.addWidget(self.size_slider, 1, 0)
        size_grid.addWidget(self.size_label, 1, 1)
        size_grid.addWidget(QLabel(tr("Letter spacing")), 0, 2, 1, 2)
        size_grid.addWidget(self.spacing_slider, 1, 2)
        size_grid.addWidget(self.spacing_label, 1, 3)
        size_grid.addWidget(QLabel(tr("Threshold")), 2, 0, 1, 2)
        size_grid.addWidget(self.threshold_slider, 3, 0, 1, 3)
        size_grid.addWidget(self.threshold_label, 3, 3)
        size_grid.setColumnStretch(0, 1)
        size_grid.setColumnStretch(2, 1)
        size_grid.setHorizontalSpacing(12)

        # Frames
        self.frame_group = QButtonGroup(self)
        self.frame_group.idClicked.connect(self.controls_changed)
        frame_grid = QGridLayout()
        frame_grid.setSpacing(6)
        for i, kind in enumerate(FRAMES):
            b = QToolButton(checkable=True, autoRaise=False)
            b.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
            b.setIcon(QIcon(frame_pixmap(kind)))
            b.setIconSize(QSize(88, 22))
            b.setText(tr(FRAME_LABELS[kind]))
            b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
            if kind == "ants":
                b.setToolTip(tr("Animated border drawn by the badge itself"))
            else:
                b.setToolTip(tr("Drawn into the picture; leaves 9 rows for the text"))
            self.frame_group.addButton(b, i)
            frame_grid.addWidget(b, i // 4, i % 4)

        # Effects
        self.mode_group = QButtonGroup(self)
        self.mode_group.idClicked.connect(self.controls_changed)
        mode_grid = QGridLayout()
        mode_grid.setSpacing(6)
        for i, mode in enumerate(MODES):
            b = QToolButton(checkable=True)
            b.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
            b.setIcon(theme_icon(MODE_ICONS[mode]))
            b.setText(tr(MODE_LABELS[mode]))
            b.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
            self.mode_group.addButton(b, i)
            mode_grid.addWidget(b, i // 5, i % 5)

        # Speed, brightness, blink
        self.speed_slider = QSlider(Qt.Horizontal, minimum=1, maximum=8)
        self.speed_slider.valueChanged.connect(self.controls_changed)
        self.speed_label = QLabel()
        self.speed_label.setMinimumWidth(24)
        self.bright_slider = QSlider(Qt.Horizontal, minimum=0, maximum=3)
        self.bright_slider.setToolTip(tr("Applies to all messages"))
        self.bright_slider.valueChanged.connect(self.brightness_changed)
        self.bright_label = QLabel()
        self.bright_label.setMinimumWidth(48)
        self.blink_box = QCheckBox(tr("Blink"))
        self.blink_box.toggled.connect(self.controls_changed)
        sliders = QGridLayout()
        sliders.addWidget(QLabel(tr("Speed")), 0, 0, 1, 2)
        sliders.addWidget(self.speed_slider, 1, 0)
        sliders.addWidget(self.speed_label, 1, 1)
        sliders.addWidget(QLabel(tr("Brightness")), 0, 2, 1, 2)
        sliders.addWidget(self.bright_slider, 1, 2)
        sliders.addWidget(self.bright_label, 1, 3)
        sliders.setColumnStretch(0, 1)
        sliders.setColumnStretch(2, 1)
        sliders.setHorizontalSpacing(12)

        # Bottom row
        self.info_label = QLabel()
        self.open_btn = QPushButton(QIcon.fromTheme("document-open"), tr("Open preset…"))
        self.open_btn.clicked.connect(self.open_preset)
        self.save_btn = QPushButton(QIcon.fromTheme("document-save"), tr("Save preset…"))
        self.save_btn.clicked.connect(self.save_preset_as)
        self.send_btn = QPushButton(QIcon.fromTheme("document-send"), tr("Send to badge"))
        self.send_btn.setDefault(True)
        self.send_btn.clicked.connect(self.send_to_badge)
        bottom = QHBoxLayout()
        bottom.addWidget(self.info_label, 1)
        bottom.addWidget(self.open_btn)
        bottom.addWidget(self.save_btn)
        bottom.addWidget(self.send_btn)

        line = QFrame(frameShape=QFrame.HLine, frameShadow=QFrame.Sunken)

        right = QWidget()
        r = QVBoxLayout(right)
        r.setContentsMargins(0, 0, 0, 0)
        r.addWidget(self.preview)
        r.addSpacing(6)
        r.addLayout(text_row)
        r.addWidget(self.drawing_note)
        r.addSpacing(6)
        r.addWidget(section_label(tr("Font")))
        r.addLayout(font_row)
        r.addLayout(size_grid)
        r.addSpacing(6)
        r.addWidget(section_label(tr("Frame")))
        r.addLayout(frame_grid)
        r.addSpacing(6)
        r.addWidget(section_label(tr("Effect")))
        r.addLayout(mode_grid)
        r.addSpacing(6)
        r.addLayout(sliders)
        r.addWidget(self.blink_box)
        r.addStretch()
        r.addWidget(line)
        r.addLayout(bottom)

        splitter = QSplitter()
        splitter.addWidget(left)
        splitter.addWidget(right)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([200, 700])
        splitter.setChildrenCollapsible(False)
        container = QWidget()
        outer = QVBoxLayout(container)
        outer.addWidget(splitter)
        self.setCentralWidget(container)

        self.device_label = QLabel()
        self.statusBar().addPermanentWidget(self.device_label)

        QShortcut(QKeySequence.Save, self, activated=self.save_preset_as)
        QShortcut(QKeySequence.Open, self, activated=self.open_preset)
        QShortcut(QKeySequence("Ctrl+Return"), self, activated=self.send_to_badge)
        self.resize(980, 760)

    def tool_button(self, icon, tooltip, slot):
        b = QToolButton()
        b.setIcon(QIcon.fromTheme(icon))
        if b.icon().isNull():
            b.setText(tooltip)
        b.setToolTip(tooltip)
        b.clicked.connect(slot)
        return b

    # ------------------------------------------------------------------ state

    @property
    def msg(self):
        return self.messages[self.current]

    def restore_session(self):
        if os.path.exists(session_path()):
            try:
                self.messages, self.brightness = load_preset(session_path())
            except BadgeError:
                pass
        if not self.messages:
            self.messages = [Message(text="Hello")]
        self.reload_list(0)

    def save_session(self):
        try:
            save_preset(session_path(), self.messages, self.brightness)
        except OSError:
            pass

    def reload_list(self, select):
        self.slot_list.blockSignals(True)
        self.slot_list.clear()
        for i, _ in enumerate(self.messages):
            self.slot_list.addItem(QListWidgetItem())
            self.update_slot(i)
        self.slot_list.blockSignals(False)
        self.slot_list.setCurrentRow(select)
        self.select_message(select)

    def update_slot(self, i):
        m = self.messages[i]
        item = self.slot_list.item(i)
        label = tr("Drawing") if m.pixels else (m.text or tr("Empty"))
        item.setText(f"{i + 1}  {label}")
        item.setIcon(theme_icon(MODE_ICONS[m.mode]))

    def select_message(self, row):
        if row < 0 or row >= len(self.messages):
            return
        self.current = row
        self.load_controls()

    def load_controls(self):
        m = self.msg
        self.loading = True
        self.text_edit.setText(m.text)
        is_pixel = m.font == PIXEL_FONT_NAME
        self.pixel_font_box.setChecked(is_pixel)
        self.font_box.setCurrentFont(QFont(DEFAULT_FONT if is_pixel else m.font))
        self.bold_btn.setChecked(m.bold)
        self.auto_size.setChecked(m.size == 0)
        if m.size:
            self.size_slider.setValue(m.size)
        self.spacing_slider.setValue(m.spacing)
        self.threshold_slider.setValue(m.threshold)
        self.frame_group.button(FRAMES.index(m.frame)).setChecked(True)
        self.mode_group.button(MODES.index(m.mode)).setChecked(True)
        self.speed_slider.setValue(m.speed)
        self.blink_box.setChecked(m.blink)
        self.bright_slider.setValue(BRIGHTNESS_STEPS.index(self.brightness))
        self.loading = False
        self.refresh()

    def controls_changed(self, *_):
        if self.loading:
            return
        m = self.msg
        m.font = (PIXEL_FONT_NAME if self.pixel_font_box.isChecked()
                  else self.font_box.currentFont().family())
        m.bold = self.bold_btn.isChecked()
        m.size = 0 if self.auto_size.isChecked() else self.size_slider.value()
        m.spacing = self.spacing_slider.value()
        m.threshold = self.threshold_slider.value()
        m.frame = FRAMES[self.frame_group.checkedId()]
        m.mode = MODES[self.mode_group.checkedId()]
        m.speed = self.speed_slider.value()
        m.blink = self.blink_box.isChecked()
        self.refresh()

    def text_changed(self, text):
        self.msg.text = text
        self.msg.pixels = None
        self.refresh()

    def auto_size_toggled(self, checked):
        if not checked and not self.loading:
            self.msg.size = self.size_slider.value()
        self.controls_changed()

    def size_moved(self, value):
        if self.loading:
            return
        if self.auto_size.isChecked():
            self.auto_size.blockSignals(True)
            self.auto_size.setChecked(False)
            self.auto_size.blockSignals(False)
        self.controls_changed()

    def brightness_changed(self, step):
        self.brightness = BRIGHTNESS_STEPS[step]
        self.bright_label.setText(f"{self.brightness} %")
        self.preview.set_brightness(self.brightness)
        if not self.loading:
            self.save_timer.start()

    def refresh(self):
        """Re-render the current message and update everything that shows it."""
        m = self.msg
        drawing = bool(m.pixels)
        is_pixel = m.font == PIXEL_FONT_NAME
        self.pixel_font_box.setEnabled(not drawing)
        self.spacing_slider.setEnabled(not drawing)
        for w in (self.font_box, self.bold_btn, self.auto_size, self.size_slider,
                  self.threshold_slider):
            w.setEnabled(not drawing and not is_pixel)
        self.drawing_note.setVisible(drawing)
        self.speed_label.setText(str(m.speed))
        self.spacing_label.setText(f"{m.spacing} px")
        self.threshold_label.setText(tr("1-bit") if m.threshold == 0 else str(m.threshold))
        try:
            img, size = render_message(m)
            rows = bitmap_rows(img)
        except (BadgeError, OSError) as exc:
            rows, size = [[False]], 0
            self.info_label.setText(str(exc))
        if not drawing:
            self.size_label.setText(f"{size} px")
            if m.size == 0 and size:
                self.size_slider.blockSignals(True)
                self.size_slider.setValue(size)
                self.size_slider.blockSignals(False)
        else:
            self.size_label.setText("–")
        self.preview.set_message(rows, m.mode, m.speed, m.blink, m.frame == "ants")
        self.update_slot(self.current)
        self.add_btn.setEnabled(len(self.messages) < MAX_MESSAGES)
        self.remove_btn.setEnabled(len(self.messages) > 1)
        self.up_btn.setEnabled(self.current > 0)
        self.down_btn.setEnabled(self.current < len(self.messages) - 1)
        self.update_info()
        self.save_timer.start()

    def update_info(self):
        try:
            size = len(build_payload(copy.deepcopy(self.messages), self.brightness))
        except (BadgeError, OSError) as exc:
            self.info_label.setText(str(exc))
            self.info_label.setStyleSheet("color: #d9534f")
            return
        self.info_label.setStyleSheet("")
        self.info_label.setText(tr("{n} of {max} messages, {bytes} bytes", n=len(self.messages),
                                   max=MAX_MESSAGES, bytes=size))

    def update_device_status(self):
        device = find_device()
        if not device:
            text, color = tr("No badge found"), "palette(mid)"
        elif not device_writable(device):
            text, color = tr("Badge found, no permission"), "#e0a020"
        else:
            text, color = tr("Badge connected"), "#3daa5c"
        self.device_label.setText(f"<span style='color:{color}'>●</span> {text}")

    # ------------------------------------------------------------------ actions

    def add_message(self):
        if len(self.messages) >= MAX_MESSAGES:
            return
        new = copy.deepcopy(self.msg)
        new.text, new.pixels = tr("New message"), None
        self.messages.insert(self.current + 1, new)
        self.reload_list(self.current + 1)
        self.text_edit.selectAll()
        self.text_edit.setFocus()

    def remove_message(self):
        if len(self.messages) <= 1:
            return
        del self.messages[self.current]
        self.reload_list(min(self.current, len(self.messages) - 1))

    def move_message(self, delta):
        i, j = self.current, self.current + delta
        if 0 <= j < len(self.messages):
            self.messages[i], self.messages[j] = self.messages[j], self.messages[i]
            self.reload_list(j)

    def edit_pixels(self):
        m = self.msg
        if m.pixels:
            rows = m.pixels
        else:
            plain = copy.deepcopy(m)
            plain.frame, plain.mode = "none", "left"
            try:
                rows = image_to_pixels(render_message(plain)[0])
            except (BadgeError, OSError):
                rows = ["." * 44] * 11
            if not m.text.strip():
                rows = ["." * 44] * 11
        dialog = PixelEditor(rows, self)
        if dialog.exec():
            m.pixels = dialog.pixels()
            self.refresh()
            self.load_controls()

    def import_image(self):
        path, _ = QFileDialog.getOpenFileName(
            self, tr("Import image"), os.path.expanduser("~"),
            tr("Images") + " (*.png *.jpg *.jpeg *.gif *.bmp *.webp *.svg)")
        if not path:
            return
        try:
            self.msg.pixels = load_image(path)
        except BadgeError as exc:
            QMessageBox.warning(self, tr("Import image"), str(exc))
            return
        self.load_controls()

    def open_preset(self):
        path, _ = QFileDialog.getOpenFileName(
            self, tr("Open preset"), self.preset_dir(), tr("Badge presets") + " (*.json)")
        if not path:
            return
        try:
            self.messages, self.brightness = load_preset(path)
        except BadgeError as exc:
            QMessageBox.warning(self, tr("Open preset"), str(exc))
            return
        self.preset_path = path
        self.reload_list(0)

    def save_preset_as(self):
        start = self.preset_path or os.path.join(self.preset_dir(), "badge.json")
        path, _ = QFileDialog.getSaveFileName(
            self, tr("Save preset"), start, tr("Badge presets") + " (*.json)")
        if not path:
            return
        if not path.endswith(".json"):
            path += ".json"
        try:
            save_preset(path, self.messages, self.brightness)
        except OSError as exc:
            QMessageBox.warning(self, tr("Save preset"), str(exc))
            return
        self.preset_path = path
        self.statusBar().showMessage(tr("Saved {path}", path=path), 4000)

    def preset_dir(self):
        path = os.path.join(config_dir(), "presets")
        os.makedirs(path, exist_ok=True)
        return path

    def send_to_badge(self):
        try:
            device, sent_bytes = send_messages(copy.deepcopy(self.messages), self.brightness)
        except BadgeError as exc:
            QMessageBox.warning(self, tr("Send to badge"), str(exc))
            return
        self.statusBar().showMessage(
            tr("Sent {bytes} bytes to {device}", bytes=sent_bytes, device=device), 5000)

    def closeEvent(self, event):
        self.save_session()
        super().closeEvent(event)


def app_icon():
    icon = QIcon.fromTheme(APP_ID)
    if icon.isNull():
        # Next to the package in the source tree and in the macOS/Windows bundles.
        local = os.path.join(os.path.dirname(__file__), "..", "data", f"{APP_ID}.svg")
        icon = QIcon(local)
    return icon


def main():
    i18n.use_system_language(QLocale.system().name())
    app = QApplication(sys.argv)
    app.setApplicationName("ledbadge-studio")
    app.setApplicationDisplayName("LED badge studio")
    app.setApplicationVersion(__version__)
    app.setDesktopFileName(APP_ID)
    app.setWindowIcon(app_icon())
    window = MainWindow()
    window.show()
    if "--smoke-test" in sys.argv:  # used by CI: start, show the window, quit
        QTimer.singleShot(500, app.quit)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
