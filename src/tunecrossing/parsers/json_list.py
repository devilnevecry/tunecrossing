"""Парсер JSON: экспорт Spotify «Download your data» + общий JSON (ARCH §6.1)."""

from __future__ import annotations

import json
from typing import Any

from tunecrossing.core.models import Track
from tunecrossing.parsers._common import RU_PARSE_ERROR, decode_content, parse_duration_value

_TITLE_KEYS = ("name", "title", "track_name", "trackName")
_ARTIST_KEYS = ("artist_name", "artist", "artists", "performer")
_ALBUM_KEYS = ("album_name", "album", "albumName")
_LIST_KEYS = ("tracks", "items", "songs", "liked", "playlist", "data", "results")


def _first_value(obj: dict[str, Any], keys: tuple[str, ...]) -> Any:
    for key in keys:
        if obj.get(key) not in (None, ""):
            return obj[key]
    return None


def _names_from(value: Any) -> tuple[str, ...]:
    if value is None:
        return ()
    if isinstance(value, str):
        return (value,) if value.strip() else ()
    if isinstance(value, dict):
        name = value.get("name")
        return (str(name),) if name else ()
    if isinstance(value, list | tuple):
        names: list[str] = []
        for item in value:
            names.extend(_names_from(item))
        return tuple(names)
    return (str(value),)


def _album_name(value: Any) -> str | None:
    if isinstance(value, dict):
        name = value.get("name")
        return str(name) if name else None
    if isinstance(value, str) and value.strip():
        return value
    return None


def _track_from_object(raw: dict[str, Any]) -> Track | None:
    obj: dict[str, Any] = raw.get("track") if isinstance(raw.get("track"), dict) else raw
    title = _first_value(obj, _TITLE_KEYS)
    if title is None:
        return None
    # Spotify: album может нести artists, если собственных нет.
    artists = _names_from(_first_value(obj, _ARTIST_KEYS))
    album_obj = _first_value(obj, _ALBUM_KEYS)
    if not artists and isinstance(album_obj, dict):
        artists = _names_from(album_obj.get("artists"))
    duration_ms: int | None = None
    if obj.get("duration_ms") is not None:
        duration_ms = parse_duration_value(obj.get("duration_ms"))
    elif obj.get("duration") is not None:
        raw_duration = obj.get("duration")
        # «duration» без уточнения: короткие числа трактуем как секунды.
        seconds = isinstance(raw_duration, int | float) and float(raw_duration) < 10000
        duration_ms = parse_duration_value(raw_duration, seconds=seconds)
    isrc = _first_value(obj, ("isrc",))
    external_ids = obj.get("external_ids")
    if isrc is None and isinstance(external_ids, dict):
        isrc = external_ids.get("isrc")
    source_id = obj.get("id") or obj.get("track_id")
    if source_id is None and isinstance(obj.get("uri"), str) and ":" in obj["uri"]:
        source_id = obj["uri"].rsplit(":", 1)[-1]
    extra: dict[str, Any] = {}
    if isinstance(obj.get("uri"), str):
        extra["uri"] = obj["uri"]
    return Track(
        title=str(title),
        artists=artists,
        album=_album_name(album_obj),
        duration_ms=duration_ms,
        isrc=str(isrc) if isrc else None,
        source_service="file",
        source_id=str(source_id) if source_id is not None else None,
        extra=extra,
    )


def _collect_objects(data: Any) -> list[dict[str, Any]]:
    if isinstance(data, list):
        return [item for item in data if isinstance(item, dict)]
    if isinstance(data, dict):
        tracks_value = data.get("tracks")
        if isinstance(tracks_value, dict) and isinstance(tracks_value.get("items"), list):
            return [i for i in tracks_value["items"] if isinstance(i, dict)]
        if isinstance(data.get("items"), list):
            return [i for i in data["items"] if isinstance(i, dict)]
        if _track_from_object(data) is not None:
            return [data]
        collected: list[dict[str, Any]] = []
        for key in _LIST_KEYS:
            value = data.get(key)
            if isinstance(value, list):
                collected.extend(i for i in value if isinstance(i, dict))
            elif isinstance(value, dict):
                collected.extend(_collect_objects(value))
        if collected:
            return collected
        # Защитный рекурсивный поиск первого списка словарей.
        for value in data.values():
            if isinstance(value, list | dict):
                nested = _collect_objects(value)
                if nested:
                    return nested
    return []


def parse_json(content: str | bytes) -> list[Track]:
    """Распарсить JSON-экспорт в Track(source_service="file").

    Поддерживает Spotify Liked Songs/playlist (``tracks.items[].track{...}``,
    ``external_ids.isrc``), формы MyData/Spotify Account Data защитно и общий
    список объектов с ключами-синонимами title/name, artist(s), album, duration_ms.
    """
    text = decode_content(content)
    try:
        data = json.loads(text)
    except (json.JSONDecodeError, ValueError) as exc:
        raise ValueError(
            "Не получилось прочитать файл: это не похоже на JSON. " + RU_PARSE_ERROR
        ) from exc
    tracks: list[Track] = []
    for obj in _collect_objects(data):
        track = _track_from_object(obj)
        if track is not None and track.title.strip():
            tracks.append(track)
    if not tracks:
        raise ValueError(RU_PARSE_ERROR)
    return tracks
