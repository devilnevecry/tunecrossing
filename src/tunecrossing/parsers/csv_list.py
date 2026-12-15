"""Парсер CSV с детектом заголовка и разделителя (ARCHITECTURE §6.1)."""

from __future__ import annotations

import csv
import io

from tunecrossing.core.models import Track
from tunecrossing.parsers._common import RU_PARSE_ERROR, decode_content, parse_duration_value

_TITLE_HEADERS = {"title", "track", "track_name", "name", "название", "трек", "песня",
                  "наименование", "track title"}
_ARTIST_HEADERS = {"artist", "artists", "artist_name", "исполнитель", "артист",
                   "исполнители", "performer"}
_ALBUM_HEADERS = {"album", "album_name", "альбом"}
_DURATION_HEADERS = {"duration", "duration_ms", "duration_sec", "duration_seconds",
                     "длительность", "длительность (мс)", "длительность (сек)",
                     "длительность (секунды)", "time", "length"}
_ISRC_HEADERS = {"isrc"}


def _normalize_header(cell: str) -> str:
    return " ".join(cell.strip().casefold().split()).strip("﻿")


def _field_for_header(header: str) -> str | None:
    normalized = _normalize_header(header)
    if normalized in _TITLE_HEADERS:
        return "title"
    if normalized in _ARTIST_HEADERS:
        return "artists"
    if normalized in _ALBUM_HEADERS:
        return "album"
    if normalized in _DURATION_HEADERS or normalized.startswith("длительность") \
            or normalized.startswith("duration"):
        return "duration"
    if normalized in _ISRC_HEADERS:
        return "isrc"
    return None


def _duration_is_seconds(header: str) -> bool:
    normalized = _normalize_header(header)
    return "сек" in normalized or normalized.endswith(("_sec", "_seconds", " s")) \
        or normalized == "duration_sec"


def parse_csv(content: str | bytes) -> list[Track]:
    """Распарсить CSV: заголовок + строки либо строки без заголовка.

    Без заголовка действует artist-first соглашение текста: 1 колонка — title,
    2 колонки — artist,title, далее album,duration,isrc. Неизвестные колонки
    с заголовком попадают в extra по имени заголовка.
    """
    text = decode_content(content)
    lines = [line for line in text.splitlines() if line.strip()]
    if not lines:
        raise ValueError(RU_PARSE_ERROR)
    sample = "\n".join(lines[:20])
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
        delimiter = dialect.delimiter
    except csv.Error:
        delimiter = "," if lines[0].count(",") >= lines[0].count(";") else ";"
    rows = [
        row
        for row in csv.reader(io.StringIO("\n".join(lines)), delimiter=delimiter)
        if any(cell.strip() for cell in row)
    ]
    if not rows:
        raise ValueError(RU_PARSE_ERROR)

    first = [cell.strip() for cell in rows[0]]
    field_map: dict[int, str] = {}
    duration_seconds = False
    headers: list[str] = []
    has_header = any(_field_for_header(cell) for cell in first)
    if has_header:
        headers = first
        for index, cell in enumerate(first):
            field_name = _field_for_header(cell)
            if field_name:
                field_map[index] = field_name
                if field_name == "duration" and _duration_is_seconds(cell):
                    duration_seconds = True
        data_rows = rows[1:]
    else:
        data_rows = rows

    tracks: list[Track] = []
    for row in data_rows:
        cells = [cell.strip() for cell in row]
        title = ""
        artists: tuple[str, ...] = ()
        album: str | None = None
        duration_ms: int | None = None
        isrc: str | None = None
        extra: dict[str, object] = {}
        if has_header:
            for index, value in enumerate(cells):
                if not value:
                    continue
                field_name = field_map.get(index)
                if field_name == "title":
                    title = value
                elif field_name == "artists":
                    artists = (value,)
                elif field_name == "album":
                    album = value
                elif field_name == "duration":
                    duration_ms = parse_duration_value(value, seconds=duration_seconds)
                elif field_name == "isrc":
                    isrc = value
                elif index < len(headers) and headers[index]:
                    extra[headers[index]] = value
            if not title:
                continue
        else:
            if len(cells) == 1:
                title = cells[0]
            elif len(cells) >= 2:
                artists = (cells[0],) if cells[0] else ()
                title = cells[1]
                if len(cells) >= 3 and cells[2]:
                    album = cells[2]
                if len(cells) >= 4:
                    duration_ms = parse_duration_value(cells[3])
                if len(cells) >= 5 and cells[4]:
                    isrc = cells[4]
            if not title:
                continue
        tracks.append(
            Track(
                title=title,
                artists=artists,
                album=album,
                duration_ms=duration_ms,
                isrc=isrc,
                source_service="file",
                extra=extra,
            )
        )
    if not tracks:
        raise ValueError(RU_PARSE_ERROR)
    return tracks
