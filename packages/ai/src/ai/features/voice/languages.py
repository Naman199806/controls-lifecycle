"""Languages voice mode speaks (brief 96) and text normalisation shared by the parser and the read-back.

English, Spanish, Portuguese, Hindi, Vietnamese and Chinese. A browser locale ("es-MX", "pt_BR", "zh-Hans")
maps to its language; anything else falls back to English, the language the fault libraries are written in.
"""
from __future__ import annotations

import re
import unicodedata

LANGUAGES: tuple[str, ...] = ("en", "es", "pt", "hi", "vi", "zh")
DEFAULT = "en"
# BCP 47 tag the browser's speech recognition / synthesis is asked for.
SPEECH_LOCALES: dict[str, str] = {"en": "en-US", "es": "es-ES", "pt": "pt-BR", "hi": "hi-IN", "vi": "vi-VN",
                                  "zh": "zh-CN"}
NAMES: dict[str, str] = {"en": "English", "es": "Español", "pt": "Português", "hi": "हिन्दी", "vi": "Tiếng Việt",
                         "zh": "中文"}


def normalize_language(tag: str | None) -> str:
    """'es-MX' -> 'es'; unknown or empty -> 'en'."""
    base = re.split(r"[-_]", (tag or "").strip().lower(), maxsplit=1)[0]
    return base if base in LANGUAGES else DEFAULT


def fold(text: str) -> str:
    """Lower case, Latin accents removed ('Revisé' -> 'revise', 'não' -> 'nao'), spaces collapsed.

    Only marks on Latin letters are dropped: Devanagari vowel signs are combining marks too, and removing
    them would change Hindi words. Chinese is left as it is."""
    out: list[str] = []
    prev_latin = False
    for ch in unicodedata.normalize("NFD", text.lower()):
        if unicodedata.combining(ch):
            if prev_latin:
                continue
            out.append(ch)
            continue
        if ch == "đ":
            ch = "d"
        prev_latin = ch.isascii() and ch.isalpha() or ("À" <= ch <= "ɏ")
        out.append(ch)
    text = unicodedata.normalize("NFC", "".join(out))
    text = text.replace("’", "'").replace("‘", "'")
    return re.sub(r"\s+", " ", text).strip()


__all__ = ["DEFAULT", "LANGUAGES", "NAMES", "SPEECH_LOCALES", "fold", "normalize_language"]
