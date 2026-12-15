"""Парсер M3U/M3U8: #EXTINF:<секунды>,Артист - Название; #EXTALB (ARCH §6.1)."""

from __future__ import annotations

import os

from tunecrossing.core.models import Track
from tunecrossing.parsers._common import RU_PARSE_ERROR, decode_content
from tunecrossing.parsers.text_list import split_artist_title


def parse_m3u(content: str | bytes) -> list[Track]:
    """Распарсить плейлист M3U в Track(source_service="file").

    Метаданные берутся из ``#EXTINF``; строка пути — только подсказка в extra.
    Без ``#EXTINF`` название строится из имени файла без расширения.
    """
    text = decode_content(content)
    tracks: list[Track] = []
    pending_title = ""
    pending_artist = ""
    pending_duration_ms: int | None = None
    pending_album: str | None = None
    has_pending = False

    def flush(path_hint: str | None = None) -> None:
        nonlocal pending_title, pending_artist, pending_duration_ms, pending_album, has_pending
        if not has_pending or not pending_title:
            return
        extra: dict[str, object] = {}
        if path_hint:
            extra["path"] = path_hint
        tracks.append(
            Track(
                title=pending_title,
                artists=(pending_artist,) if pending_artist else (),
                album=pending_album,
                duration_ms=pending_duration_ms,
                source_service="file",
                extra=extra,
            )
        )
        pending_title, pending_artist = "", ""
        pending_duration_ms, pending_album, has_pending = None, None, False

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        upper = line.upper()
        if upper.startswith("#EXTINF"):
            flush()
            payload = line.split(":", 1)[1] if ":" in line else ""
            duration_part, _, meta = payload.partition(",")
            try:
                seconds = float(duration_part.strip())
            except ValueError:
                seconds = -1.0
            pending_duration_ms = int(round(seconds * 1000)) if seconds > 0 else None
            artist, title = split_artist_title(meta.strip())
            pending_artist, pending_title, has_pending = artist, title, True
        elif upper.startswith("#EXTALB"):
            pending_album = line.split(":", 1)[1].strip() if ":" in line else None
        elif line.startswith("#"):
            continue  # #EXTM3U и прочие директивы игнорируются
        else:
            if has_pending:
                flush(path_hint=line)
            else:
                stem = os.path.splitext(os.path.basename(line.rstrip("/\\")))[0].strip()
                if not stem:
                    continue
                artist, title = split_artist_title(stem)
                tracks.append(
                    Track(
                        title=title or stem,
                        artists=(artist,) if artist else (),
                        source_service="file",
                        extra={"path": line},
                    )
                )
    flush()
    if not tracks:
        raise ValueError(RU_PARSE_ERROR)
    return tracks
