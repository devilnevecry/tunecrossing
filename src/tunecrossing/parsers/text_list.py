"""Парсер текстового списка: одна строка — один трек (ARCHITECTURE §6.1).

Соглашение: «Исполнитель — Название» (artist-first). Разделители по приоритету:
`` — ``, `` – ``, `` - ``, `` | ``, ``: ``. Тolerant к ведущему номеру трека,
буллету и кавычкам вокруг строки. Строки без разделителя целиком уходят в title.
"""

from __future__ import annotations

import re

from tunecrossing.core.models import Track
from tunecrossing.parsers._common import RU_PARSE_ERROR, decode_content

_SEPARATORS: tuple[str, ...] = (" — ", " – ", " - ", " | ", ": ")
_LEADING_PREFIX_RE = re.compile(r"^(?:\d{1,4}\s*[.)]\s+|[-•*·]\s+)")


def split_artist_title(line: str) -> tuple[str, str]:
    """Разделить строку на (исполнитель, название) по первому подходящему разделителю."""
    for separator in _SEPARATORS:
        index = line.find(separator)
        if index >= 0:
            left = line[:index].strip()
            right = line[index + len(separator) :].strip()
            if left and right:
                return left, right
            if right:
                return "", right
            return left, ""
    # Em/en dash без пробелов: «Исполнитель—Название»
    match = re.search(r"\s*[—–]\s*", line)
    if match and match.start() > 0:
        left = line[: match.start()].strip()
        right = line[match.end() :].strip()
        if left and right:
            return left, right
    return "", line.strip()


def parse_text_list(text: str | bytes) -> list[Track]:
    """Распарсить текстовый список в Track(source_service="file")."""
    content = decode_content(text)
    tracks: list[Track] = []
    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        line = _LEADING_PREFIX_RE.sub("", line, count=1).strip()
        if len(line) >= 2 and line[0] == line[-1] and line[0] in "\"«":
            line = line[1:-1].strip()
        if not line or line.startswith("#"):
            continue
        artist, title = split_artist_title(line)
        if not title:
            continue
        tracks.append(
            Track(
                title=title,
                artists=(artist,) if artist else (),
                source_service="file",
                extra={"raw_line": raw_line.strip()},
            )
        )
    if not tracks:
        raise ValueError(RU_PARSE_ERROR)
    return tracks
