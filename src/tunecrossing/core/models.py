"""Доменная модель: Track, коллекции и результаты матчинга (ARCHITECTURE §5, §6.2).

Сырые форматы сервисов внутрь движка не протекают: адаптеры и парсеры
возвращают только эти нормализованные типы.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

_ISRC_STRIP_RE = re.compile(r"[\s-]+")


def normalize_isrc(isrc: str | None) -> str | None:
    """Нормализовать ISRC для сравнения: верхний регистр, без дефисов и пробелов."""
    if not isrc:
        return None
    cleaned = _ISRC_STRIP_RE.sub("", str(isrc)).upper()
    return cleaned or None


@dataclass(frozen=True)
class Track:
    """Единая нормализованная модель трека для всех источников и целей."""

    title: str
    artists: tuple[str, ...] = ()
    album: str | None = None
    duration_ms: int | None = None
    isrc: str | None = None
    source_service: str = "file"
    source_id: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        artists = self.artists
        if isinstance(artists, str):
            artists = (artists,)
        object.__setattr__(self, "artists", tuple(str(a) for a in artists))
        object.__setattr__(self, "isrc", normalize_isrc(self.isrc))
        if self.duration_ms is not None:
            object.__setattr__(self, "duration_ms", int(self.duration_ms))

    # -- стабильные ключи кэша -------------------------------------------------
    def isrc_key(self) -> str | None:
        """Ключ кэша по ISRC или None, если ISRC нет."""
        return f"isrc:{self.isrc}" if self.isrc else None

    def service_key(self) -> str | None:
        """Ключ кэша по (source_service, source_id) или None."""
        if self.source_service and self.source_id:
            return f"svc:{self.source_service}:{self.source_id}"
        return None

    def normalized_key(self) -> str:
        """Ключ кэша по нормализованным «исполнитель+название» (для файловых источников)."""
        from tunecrossing.core.normalize import normalize_for_match

        title = normalize_for_match(self.title)
        artists = "|".join(sorted(normalize_for_match(a) for a in self.artists))
        return f"norm:{artists}|{title}"

    def cache_key(self) -> str:
        """Стабильный основной ключ кэша: сервис+id, иначе ISRC, иначе нормализованный."""
        return self.service_key() or self.isrc_key() or self.normalized_key()

    def cache_keys(self) -> tuple[str, ...]:
        """Все доступные ключи кэша в порядке приоритета поиска."""
        keys: list[str] = []
        for key in (self.isrc_key(), self.service_key(), self.normalized_key()):
            if key and key not in keys:
                keys.append(key)
        return tuple(keys)

    def identity_key(self) -> str:
        """Ключ идентичности трека для дедупликации у назначения."""
        if self.source_id:
            return f"{self.source_service}:{self.source_id}"
        return self.normalized_key()

    # -- сериализация для журнала ----------------------------------------------
    def to_dict(self) -> dict[str, Any]:
        return {
            "title": self.title,
            "artists": list(self.artists),
            "album": self.album,
            "duration_ms": self.duration_ms,
            "isrc": self.isrc,
            "source_service": self.source_service,
            "source_id": self.source_id,
            "extra": dict(self.extra),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Track:
        artists = data.get("artists") or ()
        if isinstance(artists, str):
            artists = (artists,)
        duration = data.get("duration_ms")
        return cls(
            title=str(data.get("title") or ""),
            artists=tuple(str(a) for a in artists),
            album=data.get("album"),
            duration_ms=int(duration) if duration is not None else None,
            isrc=data.get("isrc"),
            source_service=str(data.get("source_service") or "file"),
            source_id=data.get("source_id"),
            extra=dict(data.get("extra") or {}),
        )


@dataclass
class Playlist:
    """Плейлист сервиса или список («свой список» из файла/текста).

    Любимые треки представляются обычным Playlist с именем «Любимые треки»
    (см. ``kind="likes"``) — отдельной сущности не нужно.
    """

    name: str
    tracks: list[Track] = field(default_factory=list)
    id: str | None = None
    owner: str | None = None
    source: str | None = None
    kind: str = "playlist"

    @property
    def source_service(self) -> str | None:
        return self.source

    @property
    def track_count(self) -> int:
        return len(self.tracks)

    def to_ref(self) -> PlaylistRef:
        return PlaylistRef(id=self.id or "", name=self.name, track_count=len(self.tracks))


#: Любимые треки — Playlist с kind="likes" и именем вида «Любимые треки».
LikedTracks = Playlist


@dataclass(frozen=True)
class PlaylistRef:
    """Лёгкая ссылка на плейлист: id, название, число треков."""

    id: str
    name: str
    track_count: int = 0


class MatchConfidence(StrEnum):
    """Зоны решения матчера (ADR-010)."""

    AUTO = "auto"
    REVIEW = "review"
    NOT_FOUND = "not_found"


@dataclass(frozen=True)
class MatchCandidate:
    """Один кандидат каталога назначения с оценкой."""

    track: Track
    score: float
    duration_diff_ms: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "track": self.track.to_dict(),
            "score": self.score,
            "duration_diff_ms": self.duration_diff_ms,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> MatchCandidate:
        track_data = data.get("track") or data
        duration_diff = data.get("duration_diff_ms")
        return cls(
            track=Track.from_dict(track_data),
            score=float(data.get("score") or 0.0),
            duration_diff_ms=int(duration_diff) if duration_diff is not None else None,
        )


@dataclass(frozen=True)
class MatchResult:
    """Результат матчинга одного исходного трека."""

    status: MatchConfidence
    chosen: Track | None = None
    candidates: tuple[MatchCandidate, ...] = ()
    score: float = 0.0
    reason_code: str = ""
    manual: bool = False

    @property
    def is_auto(self) -> bool:
        return self.status is MatchConfidence.AUTO

    @property
    def is_review(self) -> bool:
        return self.status is MatchConfidence.REVIEW

    @property
    def is_not_found(self) -> bool:
        return self.status is MatchConfidence.NOT_FOUND
