"""Матчер: кэш -> ISRC exact -> скоринг RapidFuzz (ARCHITECTURE §6.2-6.3, ADR-010).

Чистый синхронный API (сервисный слой в v1 синхронный). Поиск назначения
инжектируется коллбэком ``search(query_track) -> Iterable[Track]`` либо
сервисом с методом ``search_catalog``. Кэш — протокол с методами
``get_cache``/``set_cache`` (см. storage.db.Journal), обычный dict или объект
с ``get``/``set``; все формы поддерживаются адаптером ниже.
"""

from __future__ import annotations

import asyncio
import inspect
from collections.abc import Callable, Iterable
from typing import Any, Protocol

from rapidfuzz.fuzz import token_set_ratio

from tunecrossing.core.models import (
    MatchCandidate,
    MatchConfidence,
    MatchResult,
    Track,
    normalize_isrc,
)
from tunecrossing.core.normalize import normalize_for_match, string_variants

SearchCallable = Callable[[Track], Iterable[Track]]

#: Пороги зон по умолчанию (конфиг матчера, ADR-010; калибруются на демо/live сэмплах).
DEFAULT_AUTO_THRESHOLD = 85.0
DEFAULT_REVIEW_THRESHOLD = 60.0
DURATION_TOLERANCE_MS = 3000
TOP_CANDIDATES = 5


class MatcherCache(Protocol):
    """Протокол кэша матчера (реализация — storage.db.Journal)."""

    def get_cache(self, key: str, dest_service: str = "") -> Any: ...

    def set_cache(
        self,
        key: str,
        dest_service: str = "",
        chosen: Track | None = None,
        *,
        status: str | None = None,
        score: float | None = None,
    ) -> None: ...


def _duration_diff_ms(source: Track, candidate: Track) -> int | None:
    if source.duration_ms is None or candidate.duration_ms is None:
        return None
    return abs(candidate.duration_ms - source.duration_ms)


def _normalized_variants(text: str) -> set[str]:
    variants: set[str] = set()
    for variant in string_variants(text):
        normalized = normalize_for_match(variant)
        if normalized:
            variants.add(normalized)
    return variants


def _artist_variants(track: Track) -> set[str]:
    variants: set[str] = set()
    for artist in track.artists:
        variants.update(_normalized_variants(artist))
    return variants


def _max_token_set(left: set[str], right: set[str]) -> float:
    if not left or not right:
        return 0.0
    best = 0.0
    for a in left:
        for b in right:
            score = float(token_set_ratio(a, b))
            if score > best:
                best = score
                if best >= 100.0:
                    return best
    return best


def score_candidate(source: Track, candidate: Track) -> tuple[float, float]:
    """Скор кандидата: (score 0..100, album_score для тай-брейка).

    score = 0.65*title + 0.35*artists, максимум по транслитерационным вариантам.
    Если у одной из сторон нет исполнителей, вес переносится на название.
    """
    title_score = _max_token_set(
        _normalized_variants(source.title), _normalized_variants(candidate.title)
    )
    source_artists = _artist_variants(source)
    candidate_artists = _artist_variants(candidate)
    if source_artists and candidate_artists:
        artist_score = _max_token_set(source_artists, candidate_artists)
        score = 0.65 * title_score + 0.35 * artist_score
    else:
        score = title_score
    album_score = 0.0
    if source.album and candidate.album:
        album_score = float(token_set_ratio(normalize_for_match(source.album),
                                            normalize_for_match(candidate.album)))
    return round(max(0.0, min(100.0, score)), 2), album_score


class Matcher:
    """Конвейер матчинга одного трека в каталоге назначения."""

    def __init__(
        self,
        search: SearchCallable | Any | None = None,
        *,
        service: Any | None = None,
        cache: Any | None = None,
        dest_service: str = "",
        auto_threshold: float = DEFAULT_AUTO_THRESHOLD,
        review_threshold: float = DEFAULT_REVIEW_THRESHOLD,
        duration_tolerance_ms: int = DURATION_TOLERANCE_MS,
        top_candidates: int = TOP_CANDIDATES,
    ) -> None:
        if service is not None:
            search = service.search_catalog
            dest_service = dest_service or getattr(service, "name", "") or ""
        if search is None:
            raise ValueError("Matcher требует search callable или service")
        self._search = search
        self.cache = cache
        self.dest_service = dest_service
        self.auto_threshold = float(auto_threshold)
        self.review_threshold = float(review_threshold)
        self.duration_tolerance_ms = int(duration_tolerance_ms)
        self.top_candidates = int(top_candidates)

    @classmethod
    def from_service(cls, service: Any, cache: Any | None = None, **kwargs: Any) -> Matcher:
        return cls(service=service, cache=cache, **kwargs)

    # -- поиск ------------------------------------------------------------------
    def _call_search(self, track: Track) -> list[Track]:
        search = self._search
        if hasattr(search, "search_catalog"):
            result = search.search_catalog(track)
        else:
            result = search(track)
        if inspect.isawaitable(result):
            try:
                asyncio.get_running_loop()
            except RuntimeError:
                result = asyncio.run(result)  # type: ignore[arg-type]
            else:  # pragma: no cover - sync API внутри живого цикла не поддерживается
                raise RuntimeError("Matcher синхронный: async search внутри event loop запрещён")
        return list(result or [])

    # -- кэш --------------------------------------------------------------------
    def _cache_get(self, key: str) -> tuple[bool, MatchResult | None]:
        """(hit, result). hit=False — промах; result может быть None-исходом not_found."""
        cache = self.cache
        if cache is None:
            return False, None
        raw: Any = None
        found = False
        if isinstance(cache, dict):
            if key in cache:
                raw, found = cache[key], True
        elif hasattr(cache, "get_cache"):
            raw = cache.get_cache(key, self.dest_service)
            found = raw is not None
            if not found and hasattr(cache, "get_cached_track"):
                track = cache.get_cached_track(key, self.dest_service)
                if track is not None:
                    raw, found = track, True
        elif hasattr(cache, "get_cached"):
            raw = cache.get_cached(key, self.dest_service)
            found = raw is not None
        elif hasattr(cache, "get"):
            try:
                raw = cache.get(key, self.dest_service)
            except TypeError:
                raw = cache.get(key)
            found = raw is not None
        if not found:
            return False, None
        return True, self._coerce_cached(raw)

    def _coerce_cached(self, raw: Any) -> MatchResult:
        if isinstance(raw, MatchResult):
            return raw
        if isinstance(raw, Track):
            return MatchResult(
                status=MatchConfidence.AUTO, chosen=raw, score=100.0, reason_code="cache"
            )
        if isinstance(raw, dict):
            chosen_raw = raw.get("chosen", raw.get("track"))
            chosen = Track.from_dict(chosen_raw) if isinstance(chosen_raw, dict) else None
            status_raw = str(raw.get("status") or "").casefold()
            if chosen is not None:
                status = MatchConfidence.AUTO
            elif status_raw == "review":
                status = MatchConfidence.REVIEW
            elif status_raw == "not_found":
                status = MatchConfidence.NOT_FOUND
            else:
                status = MatchConfidence.NOT_FOUND
            return MatchResult(
                status=status,
                chosen=chosen,
                candidates=(),
                score=float(raw.get("score") or (100.0 if chosen else 0.0)),
                reason_code="cache",
            )
        return MatchResult(status=MatchConfidence.NOT_FOUND, reason_code="cache")

    def _cache_set(self, track: Track, result: MatchResult) -> None:
        cache = self.cache
        if cache is None:
            return
        status = result.status.value
        chosen = result.chosen if result.status is MatchConfidence.AUTO else None
        for key in track.cache_keys():
            try:
                if isinstance(cache, dict):
                    cache[key] = (
                        result if chosen is None and result.status is not MatchConfidence.AUTO
                        else (chosen if chosen is not None else result)
                    )
                elif hasattr(cache, "set_cache"):
                    cache.set_cache(key, self.dest_service, chosen,
                                    status=status, score=result.score)
                elif hasattr(cache, "set_cached"):
                    cache.set_cached(key, self.dest_service, chosen)
                elif hasattr(cache, "set"):
                    try:
                        cache.set(key, self.dest_service, chosen)
                    except TypeError:
                        cache.set(key, chosen)
            except TypeError:
                continue

    # -- главный конвейер --------------------------------------------------------
    def match(self, track: Track) -> MatchResult:
        # 1. Кэш: ISRC, затем сервис+id, затем нормализованный ключ.
        for key in track.cache_keys():
            hit, cached = self._cache_get(key)
            if hit:
                return cached if cached is not None else MatchResult(
                    status=MatchConfidence.NOT_FOUND, reason_code="cache"
                )

        candidates = self._call_search(track)
        scored: list[tuple[MatchCandidate, float]] = []  # (candidate, album_score)
        for candidate in candidates:
            score, album_score = score_candidate(track, candidate)
            scored.append(
                (
                    MatchCandidate(
                        track=candidate,
                        score=score,
                        duration_diff_ms=_duration_diff_ms(track, candidate),
                    ),
                    album_score,
                )
            )
        scored.sort(
            key=lambda item: (
                -item[0].score,
                -item[1],
                item[0].duration_diff_ms if item[0].duration_diff_ms is not None else 10**9,
            )
        )
        top = tuple(candidate for candidate, _album in scored[: self.top_candidates])

        # 2. ISRC exact среди кандидатов.
        source_isrc = normalize_isrc(track.isrc)
        if source_isrc:
            isrc_matches = [
                candidate
                for candidate, _album in scored
                if normalize_isrc(candidate.track.isrc) == source_isrc
            ]
            if isrc_matches:
                chosen = isrc_matches[0]
                if (
                    chosen.duration_diff_ms is not None
                    and chosen.duration_diff_ms > self.duration_tolerance_ms
                ):
                    result = MatchResult(
                        status=MatchConfidence.REVIEW,
                        chosen=None,
                        candidates=top,
                        score=chosen.score,
                        reason_code="isrc_duration_conflict",
                    )
                else:
                    result = MatchResult(
                        status=MatchConfidence.AUTO,
                        chosen=chosen.track,
                        candidates=top,
                        score=100.0,
                        reason_code="isrc_exact",
                    )
                self._cache_set(track, result)
                return result

        # 3. Зоны по порогам и якорю длительности.
        if not top:
            result = MatchResult(
                status=MatchConfidence.NOT_FOUND, reason_code="no_candidates"
            )
            self._cache_set(track, result)
            return result

        best = top[0]
        duration_ok = (
            best.duration_diff_ms is None
            or best.duration_diff_ms <= self.duration_tolerance_ms
        )
        if best.score >= self.auto_threshold and duration_ok:
            result = MatchResult(
                status=MatchConfidence.AUTO,
                chosen=best.track,
                candidates=top,
                score=best.score,
                reason_code="score_auto",
            )
        elif best.score >= self.auto_threshold and not duration_ok:
            result = MatchResult(
                status=MatchConfidence.REVIEW,
                candidates=top,
                score=best.score,
                reason_code="duration_mismatch",
            )
        elif best.score >= self.review_threshold:
            result = MatchResult(
                status=MatchConfidence.REVIEW,
                candidates=top,
                score=best.score,
                reason_code="review_threshold",
            )
        else:
            result = MatchResult(
                status=MatchConfidence.NOT_FOUND,
                candidates=top,
                score=best.score,
                reason_code="low_score",
            )
        self._cache_set(track, result)
        return result

    def match_many(self, tracks: Iterable[Track]) -> list[MatchResult]:
        return [self.match(track) for track in tracks]

    __call__ = match
