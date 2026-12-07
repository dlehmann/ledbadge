"""Minimal translation support. Source strings are English; a German
translation is used automatically when the system language is German."""

import os

GERMAN = {
    "Messages": "Nachrichten",
    "Add message": "Nachricht hinzufügen",
    "Remove message": "Nachricht entfernen",
    "Move up": "Nach oben",
    "Move down": "Nach unten",
    "Your text": "Dein Text",
    "Draw…": "Zeichnen…",
    "Draw the message pixel by pixel": "Nachricht Pixel für Pixel zeichnen",
    "Image…": "Bild…",
    "Import an image": "Ein Bild importieren",
    "This message is a drawing. Type text to replace it.":
        "Diese Nachricht ist eine Zeichnung. Tippe Text, um sie zu ersetzen.",
    "Font": "Schrift",
    "Bold": "Fett",
    "Auto": "Automatisch",
    "Use the largest size that fits": "Die größte Schrift wählen, die passt",
    "Size": "Größe",
    "Letter spacing": "Buchstabenabstand",
    "Frame": "Rahmen",
    "None": "Ohne",
    "Ants (badge)": "Ameisen (Schild)",
    "Solid": "Durchgehend",
    "Dotted": "Gepunktet",
    "Lines": "Linien",
    "Corners": "Ecken",
    "Rounded": "Abgerundet",
    "Animated border drawn by the badge itself": "Animierter Rahmen, den das Schild selbst zeichnet",
    "Drawn into the picture; leaves 9 rows for the text":
        "Wird ins Bild gezeichnet; für den Text bleiben 9 Zeilen",
    "Effect": "Effekt",
    "Scroll left": "Nach links",
    "Scroll right": "Nach rechts",
    "Up": "Hoch",
    "Down": "Runter",
    "Fixed": "Stehend",
    "Animation": "Animation",
    "Snowflake": "Schneeflocken",
    "Curtain": "Vorhang",
    "Laser": "Laser",
    "Speed": "Geschwindigkeit",
    "Brightness": "Helligkeit",
    "Applies to all messages": "Gilt für alle Nachrichten",
    "Blink": "Blinken",
    "Open preset…": "Vorlage öffnen…",
    "Save preset…": "Vorlage speichern…",
    "Open preset": "Vorlage öffnen",
    "Save preset": "Vorlage speichern",
    "Send to badge": "Aufs Schild senden",
    "Badge presets": "Schild-Vorlagen",
    "Saved {path}": "{path} gespeichert",
    "Sent {bytes} bytes to {device}": "{bytes} Bytes an {device} gesendet",
    "{n} of {max} messages, {bytes} bytes": "{n} von {max} Nachrichten, {bytes} Bytes",
    "No badge found": "Kein Schild gefunden",
    "Badge found, no permission": "Schild gefunden, keine Berechtigung",
    "Badge connected": "Schild verbunden",
    "New message": "Neue Nachricht",
    "Drawing": "Zeichnung",
    "Empty": "Leer",
    "Import image": "Bild importieren",
    "Images": "Bilder",
    "Draw pixels": "Pixel zeichnen",
    "Clear": "Leeren",
    "Invert": "Umkehren",
    "Move left": "Nach links schieben",
    "Move right": "Nach rechts schieben",
    "Width": "Breite",
    "Click or drag to switch LEDs on and off. Right-click erases. "
    "The lines mark the 44-pixel display width.":
        "Klicken oder ziehen schaltet LEDs an und aus, Rechtsklick radiert. "
        "Die Linien markieren die Anzeigebreite von 44 Pixeln.",
}

_lang = (os.environ.get("LC_ALL") or os.environ.get("LC_MESSAGES")
         or os.environ.get("LANG") or "")
_table = GERMAN if _lang.startswith("de") else {}


def use_system_language(name: str) -> None:
    """Use the language reported by the desktop (e.g. Qt's "de_DE").

    Only applies when no locale environment variable is set, which is the
    usual case for apps started on macOS and Windows.
    """
    global _table
    if not _lang:
        _table = GERMAN if name.lower().startswith("de") else {}


def tr(text: str, **kwargs) -> str:
    result = _table.get(text, text)
    return result.format(**kwargs) if kwargs else result
