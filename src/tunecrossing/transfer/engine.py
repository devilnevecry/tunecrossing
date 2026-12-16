"""Движок переноса: матч -> (dry-run | запись), идемпотентно и возобновляемо.

Контракт v1 (простой): вызывающий передаёт группы
``[(source_playlist_name, tracks), ...]`` (или Playlist-объекты, или плоский
список tracks одной группой). Каждая группа пишется в новый плейлист у
назначения с именем по шаблону (по умолчанию ``"{name} (Tunecrossing)"``) либо
в лайки, если группа — лайки. Перед записью: перечитывание назначения и
только отсутствующие треки; уже записанный в журнал элемент повторно не
пишется; созданный id плейлиста группы переиспользуется из журнала.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from tunecrossing.core.errors import sanitize_diagnostics
from tunecrossing.core.matcher import Matcher
from tunecrossing.core.models import (
    MatchConfidence,
    Playlist,
    Track,
)
from tunecrossing.services.base import MusicService
from tunecrossing.storage.db import ItemStatus, Journal
from tunecrossing.transfer.report import Report, ReportItem

_DEFAULT_TEMPLATE = "{name} (Tunecrossing)"
_LIKES_GROUP_MARKERS = {
    "likes", "liked", "liked tracks", "liked songs", "любимые треки",
    "любимые", "избранное", "favorite tracks", "favorites",
}


@dataclass
class _Group:
    name: str
    tracks: list[Track]
    kind: str = "playlist"

    @property
    def is_likes(self) -> bool:
        return (
            self.kind.casefold() == "likes"
            or self.name.strip().casefold() in _LIKES_GROUP_MARKERS
        )


def _coerce_groups(
    tracks: Iterable[Track] | None,
    groups: Iterable[Any] | None,
    *,
    write_likes: bool,
) -> list[_Group]:
    if groups is not None:
        result: list[_Group] = []
        for entry in groups:
            if isinstance(entry, Playlist):
                result.append(_Group(entry.name, list(entry.tracks), entry.kind))
            elif isinstance(entry, Mapping):
                result.append(_Group(
                    str(entry.get("name") or "Playlist"),
                    list(entry.get("tracks") or []),
                    str(entry.get("kind") or "playlist"),
                ))
            else:
                seq = list(entry)
                if len(seq) == 2:
                    name, group_tracks = seq
                    kind = "playlist"
                elif len(seq) >= 3:
                    name, group_tracks, kind = seq[0], seq[1], str(seq[2])
                else:
                    raise ValueError("Группа должна быть (имя, треки) или Playlist.")
                result.append(_Group(str(name), list(group_tracks), kind))
        return result
    if tracks is not None:
        track_list = list(tracks)
        if write_likes:
            return [_Group("Любимые треки", track_list, "likes")]
        return [_Group("Playlist", track_list, "playlist")]
    return []


class TransferEngine:
    """Движок переноса поверх адаптера назначения, журнала и матчера."""

    def __init__(
        self,
        destination: MusicService,
        journal: Journal,
        matcher: Matcher | None = None,
        *,
        pacing: Callable[[], None] | None = None,
        sleep: Callable[[float], None] = time.sleep,
        pacing_delay: float = 0.0,
        progress: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        self.destination = destination
        self.journal = journal
        self.matcher = matcher or Matcher(
            service=destination, cache=journal,
            dest_service=getattr(destination, "name", "") or "",
        )
        self._pacing = pacing
        self._sleep = sleep
        self._pacing_delay = float(pacing_delay)
        self.progress = progress

    # -- служебное -----------------------------------------------------------------
    def _emit(self, event: dict[str, Any]) -> None:
        if self.progress is not None:
            self.progress(event)

    def _pace(self) -> None:
        if self._pacing is not None:
            self._pacing()
        elif self._pacing_delay > 0:
            self._sleep(self._pacing_delay)

    def _wait_while_paused(self, pause_check: Callable[[], bool] | None) -> None:
        if pause_check is None:
            return
        while pause_check():
            self._sleep(0.05)

    @staticmethod
    def _playlist_name(template: str, group_name: str) -> str:
        if not template:
            return group_name
        try:
            return template.format(name=group_name)
        except (KeyError, IndexError, ValueError):
            return template.replace("{name}", group_name)

    def _existing_keys(self, playlist_id: str) -> set[str]:
        try:
            playlist = self.destination.read_playlist(playlist_id)
        except Exception:
            return set()
        return {track.identity_key() for track in playlist.tracks}

    # -- главный запуск --------------------------------------------------------------
    def run(
        self,
        job_id: int | None,
        tracks: Iterable[Track] | None = None,
        *,
        groups: Iterable[Any] | None = None,
        dry_run: bool = False,
        manual_choices: Mapping[int, Track] | None = None,
        write_likes: bool = False,
        playlist_name_template: str = _DEFAULT_TEMPLATE,
        pause_check: Callable[[], bool] | None = None,
        progress: Callable[[dict[str, Any]], None] | None = None,
    ) -> Report:
        if progress is not None:
            self.progress = progress
        manual: dict[int, Track] = {}
        if manual_choices:
            for key, value in manual_choices.items():
                try:
                    manual[int(key)] = value
                except (TypeError, ValueError):
                    continue

        group_list = _coerce_groups(tracks, groups, write_likes=write_likes)
        flat_tracks = [track for group in group_list for track in group.tracks]
        group_ranges: list[tuple[_Group, int, int]] = []  # (group, start_idx, end_idx)
        cursor = 0
        for group in group_list:
            group_ranges.append((group, cursor, cursor + len(group.tracks)))
            cursor += len(group.tracks)

        if job_id is None:
            job_id = self.journal.create_job(
                getattr(self.destination, "name", "") or "source",
                getattr(self.destination, "name", "") or "destination",
            )
        existing_items = self.journal.list_items(job_id)
        if not existing_items and flat_tracks:
            self.journal.add_items(job_id, flat_tracks)
        elif not existing_items and not group_list:
            group_list = [_Group("Playlist", [], "playlist")]
            group_ranges = [(group_list[0], 0, 0)]
        previous = {item.idx: item for item in self.journal.list_items(job_id)}
        if not group_ranges:  # resume без входных групп: один диапазон по журналу
            fallback = _Group("Playlist", [item.track for item in previous.values()])
            group_ranges = [(fallback, 0, len(previous))]

        total = cursor if group_list else len(previous)
        report = Report(dry_run=dry_run, job_id=job_id)
        self.journal.update_job_state(job_id, "dry_run" if dry_run else "running")

        for group, start, end in group_ranges:
            is_likes = group.is_likes or (write_likes and group.kind.casefold() == "likes")
            # Фаза 1: матчинг группы (журнал обновляется по ходу).
            decisions: list[tuple[int, Track, Track | None, float | None, str, str]] = []
            for idx in range(start, end):
                self._wait_while_paused(pause_check)
                prev = previous.get(idx)
                source_track = group.tracks[idx - start] if idx - start < len(group.tracks) \
                    else (prev.track if prev else None)
                if source_track is None:
                    continue
                if prev is not None and prev.status is ItemStatus.WRITTEN and prev.chosen:
                    decisions.append(
                        (idx, source_track, prev.chosen, prev.score, "written", "resume"))
                    continue
                if idx in manual:
                    chosen = manual[idx]
                    self.journal.update_item_status(
                        job_id, idx, ItemStatus.MATCHED, chosen=chosen, score=100.0,
                        candidates=prev.candidates if prev else (),
                    )
                    decisions.append((idx, source_track, chosen, 100.0, "manual", "manual"))
                    continue
                try:
                    result = self.matcher.match(source_track)
                except Exception as exc:  # поиск упал (429/сеть) — failed, остальные идут дальше
                    error_text = sanitize_diagnostics(
                        str(exc) or exc.__class__.__name__)
                    self.journal.update_item_status(
                        job_id, idx, ItemStatus.FAILED,
                        last_error=error_text, increment_attempts=True,
                    )
                    decisions.append(
                        (idx, source_track, None, None, "failed", "search_failed"))
                    self._emit({
                        "done": idx + 1, "total": total,
                        "current": source_track.title, "idx": idx,
                        "group": group.name, "status": "failed",
                    })
                    continue
                status_map = {
                    MatchConfidence.AUTO: ItemStatus.MATCHED,
                    MatchConfidence.REVIEW: ItemStatus.REVIEW,
                    MatchConfidence.NOT_FOUND: ItemStatus.NOT_FOUND,
                }
                self.journal.update_item_status(
                    job_id, idx, status_map[result.status],
                    chosen=result.chosen, candidates=result.candidates,
                    score=result.score,
                )
                decisions.append((
                    idx, source_track, result.chosen, result.score,
                    result.status.value, result.reason_code,
                ))
                self._emit({
                    "done": idx + 1, "total": total,
                    "current": source_track.title, "idx": idx,
                    "group": group.name, "status": result.status.value,
                })

            # Фаза 2: запись (или would-write в dry-run).
            writable = [
                d for d in decisions
                if d[4] in ("auto", "manual") and d[2] is not None
            ]
            target_playlist_id: str | None = None
            existing_keys: set[str] = set()
            recorded = None if is_likes else self.journal.get_destination_playlist(
                job_id, group.name)
            if recorded is None and not is_likes:
                for idx, *_rest in decisions:
                    prev = previous.get(idx)
                    if prev is not None and prev.destination_playlist_id:
                        recorded = prev.destination_playlist_id
                        break
            if recorded:
                target_playlist_id = recorded
                report.target_playlist_ids[group.name] = recorded
            if writable and not dry_run and not is_likes:
                if recorded:
                    pass
                else:
                    target_name = self._playlist_name(playlist_name_template, group.name)
                    target_playlist_id = self.destination.create_playlist(target_name)
                    self.journal.set_destination_playlist(job_id, group.name, target_playlist_id)
                    report.created_playlist_ids[group.name] = target_playlist_id
                    report.target_playlist_ids[group.name] = target_playlist_id
                existing_keys = self._existing_keys(target_playlist_id)

            decision_by_idx = {d[0]: d for d in decisions}
            for idx, source_track, chosen, score, raw_status, reason in decisions:
                item = ReportItem(
                    idx=idx, source=source_track, status=raw_status,
                    group=group.name, chosen=chosen, score=score, reason_code=reason,
                )
                if raw_status == "resume" and chosen is not None:
                    item.status = "written"
                    report.add(item)
                    continue
                if raw_status == "failed":
                    item.status = "failed"
                    report.add(item)
                    continue
                if raw_status == "review":
                    item.status = "review"
                    report.add(item)
                    continue
                if raw_status == "not_found":
                    item.status = "not_found"
                    report.add(item)
                    continue
                if chosen is None:  # pragma: no cover - auto без chosen не бывает
                    item.status = "not_found"
                    report.add(item)
                    continue
                if dry_run:
                    item.status = "would_write"
                    report.add(item)
                    continue
                # Реальная запись одного трека; сбой одного не останавливает остальные.
                prev = previous.get(idx)
                if prev is not None and prev.status is ItemStatus.WRITTEN:
                    item.status = "written"
                    report.add(item)
                    continue
                if (
                    not is_likes
                    and target_playlist_id is not None
                    and chosen.identity_key() in existing_keys
                ):
                    self.journal.update_item_status(
                        job_id, idx, ItemStatus.WRITTEN, chosen=chosen, score=score,
                        destination_playlist_id=target_playlist_id, last_error=None,
                    )
                    item.status = "written"
                    report.add(item)
                    continue
                try:
                    if is_likes:
                        self.destination.like_tracks([chosen])
                    else:
                        if target_playlist_id is None:  # pragma: no cover
                            target_name = self._playlist_name(
                                playlist_name_template, group.name)
                            target_playlist_id = self.destination.create_playlist(target_name)
                            self.journal.set_destination_playlist(
                                job_id, group.name, target_playlist_id)
                            report.created_playlist_ids[group.name] = target_playlist_id
                            report.target_playlist_ids[group.name] = target_playlist_id
                        self.destination.add_tracks(target_playlist_id, [chosen])
                        existing_keys.add(chosen.identity_key())
                    self.journal.update_item_status(
                        job_id, idx, ItemStatus.WRITTEN, chosen=chosen, score=score,
                        destination_playlist_id=target_playlist_id, last_error=None,
                    )
                    item.status = "written"
                    report.add(item)
                except Exception as exc:  # per-track failure: запомнить и продолжить
                    error_text = sanitize_diagnostics(str(exc) or exc.__class__.__name__)
                    self.journal.update_item_status(
                        job_id, idx, ItemStatus.FAILED, chosen=chosen, score=score,
                        last_error=error_text, increment_attempts=True,
                    )
                    item.status = "failed"
                    item.error = error_text
                    report.add(item)
                self._pace()
                self._emit({
                    "done": idx + 1, "total": total,
                    "current": source_track.title, "idx": idx,
                    "group": group.name, "status": item.status,
                })
            _ = decision_by_idx

        self.journal.update_job_state(job_id, "done")
        self._emit({"done": total, "total": total, "current": "", "status": "done"})
        return report
