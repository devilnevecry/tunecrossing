"""Парсер iTunes XML-библиотеки через stdlib plistlib (ARCHITECTURE §6.1)."""

from __future__ import annotations

import plistlib
from typing import Any

from tunecrossing.core.models import Track
from tunecrossing.parsers._common import RU_PARSE_ERROR


def _tracks_from_plist(data: Any) -> list[Track]:
    tracks_dict = data.get("Tracks") if isinstance(data, dict) else None
    if not isinstance(tracks_dict, dict):
        return []
    tracks: list[Track] = []
    for item in tracks_dict.values():
        if not isinstance(item, dict):
            continue
        title = item.get("Name")
        if not title:
            continue
        artist = item.get("Artist")
        total_time = item.get("Total Time")
        extra: dict[str, Any] = {}
        persistent_id = item.get("Persistent ID")
        if persistent_id is not None:
            extra["persistent_id"] = str(persistent_id)
        tracks.append(
            Track(
                title=str(title),
                artists=(str(artist),) if artist else (),
                album=str(item["Album"]) if item.get("Album") else None,
                duration_ms=int(total_time) if total_time is not None else None,
                source_service="file",
                source_id=str(persistent_id) if persistent_id is not None else None,
                extra=extra,
            )
        )
    return tracks


def parse_itunes_xml(content: bytes | str) -> list[Track]:
    """Распарсить XML-библиотеку iTunes/Music: Tracks -> Name/Artist/Album/Total Time."""
    raw = content.encode("utf-8") if isinstance(content, str) else content
    try:
        data = plistlib.loads(raw)
    except Exception as exc:  # plistlib.InvalidFileException и др.
        raise ValueError(
            "Не получилось прочитать файл: это не похоже на XML-библиотеку iTunes. "
            + RU_PARSE_ERROR
        ) from exc
    tracks = _tracks_from_plist(data)
    if not tracks:
        raise ValueError(RU_PARSE_ERROR)
    return tracks
