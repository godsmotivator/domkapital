"""Tags and notes typed inside a message: «такси 12 #отпуск (из аэропорта)»."""
from __future__ import annotations

import re

_HASH = re.compile(r"#([\w-]{1,30})")
_SPOKEN = re.compile(r"(?<!\w)(?:хештег|хэштег|тег)\s+([\w-]{1,30})", re.IGNORECASE)  # for voice messages
_NOTE = re.compile(r"\(([^()]{1,200})\)")
MAX_TAGS = 5


def normalize_tags(value) -> str:
    """Any list or «#a, b c» string -> «a b c» (lowercase, unique, at most MAX_TAGS)."""
    if isinstance(value, (list, tuple)):
        value = " ".join(str(v) for v in value)
    out: list[str] = []
    for word in re.split(r"[\s,;]+", str(value or "")):
        tag = re.sub(r"[^\w-]", "", word).lower()[:30]
        if tag and tag not in out:
            out.append(tag)
    return " ".join(out[:MAX_TAGS])


def extract_meta(text: str) -> tuple[str, str, str]:
    """Return (text without tags and note, tags, note)."""
    note = "; ".join(m.strip() for m in _NOTE.findall(text))
    text = _NOTE.sub(" ", text)
    found = _HASH.findall(text) + _SPOKEN.findall(text)
    text = _SPOKEN.sub(" ", _HASH.sub(" ", text))
    text = re.sub(r"[ \t]+", " ", text).strip(" ,;")
    return text, normalize_tags(found), note[:200]
