"""Отчёт переноса и экспорт CSV (ARCHITECTURE §6.6)."""

from __future__ import annotations

import csv
import io
from dataclasses import dataclass, field

from tunecrossing.core.models import Track


@dataclass
class ReportItem:
    """Одна строка отчёта: исходный трек и итог по нему."""

    idx: int
    source: Track
    status: str
    group: str = ""
    chosen: Track | None = None
    score: float | None = None
    error: str | None = None
    reason_code: str = ""

    @property
    def title(self) -> str:
        return self.source.title

    @property
    def artists(self) -> tuple[str, ...]:
        return self.source.artists


@dataclass
class Report:
    """Итог запуска движка: списки по статусам, группы и созданные плейлисты."""

    written: list[ReportItem] = field(default_factory=list)
    would_write: list[ReportItem] = field(default_factory=list)
    skipped_review: list[ReportItem] = field(default_factory=list)
    not_found: list[ReportItem] = field(default_factory=list)
    failed: list[ReportItem] = field(default_factory=list)
    skipped: list[ReportItem] = field(default_factory=list)
    items: list[ReportItem] = field(default_factory=list)
    per_playlist: dict[str, list[ReportItem]] = field(default_factory=dict)
    created_playlist_ids: dict[str, str] = field(default_factory=dict)
    target_playlist_ids: dict[str, str] = field(default_factory=dict)
    dry_run: bool = False
    job_id: int | None = None
    paused: bool = False

    @property
    def total(self) -> int:
        return len(self.items)

    @property
    def written_count(self) -> int:
        return len(self.written)

    @property
    def would_write_count(self) -> int:
        return len(self.would_write)

    @property
    def would_create_count(self) -> int:
        """Сколько треков было бы записано в dry-run."""
        return len(self.would_write)

    @property
    def created_ids(self) -> list[str]:
        return list(self.created_playlist_ids.values())

    def add(self, item: ReportItem) -> None:
        self.items.append(item)
        self.per_playlist.setdefault(item.group, []).append(item)
        bucket = {
            "written": self.written,
            "would_write": self.would_write,
            "matched": self.would_write,
            "review": self.skipped_review,
            "skipped_review": self.skipped_review,
            "not_found": self.not_found,
            "failed": self.failed,
            "skipped": self.skipped,
        }.get(item.status)
        if bucket is not None and item not in bucket:
            bucket.append(item)


def _all_report_items(report: Report) -> list[ReportItem]:
    if report.items:
        return list(report.items)
    seen: set[int] = set()
    combined: list[ReportItem] = []
    for bucket in (report.written, report.would_write, report.skipped_review,
                   report.not_found, report.failed, report.skipped):
        for item in bucket:
            if item.idx not in seen:
                seen.add(item.idx)
                combined.append(item)
    return sorted(combined, key=lambda item: item.idx)


def report_to_csv(report: Report) -> str:
    """CSV-отчёт: title, artists, album, status, matched title/artist, score."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(["title", "artists", "album", "status",
                     "matched_title", "matched_artist", "score"])
    for item in _all_report_items(report):
        chosen = item.chosen
        writer.writerow([
            item.source.title,
            "; ".join(item.source.artists),
            item.source.album or "",
            item.status,
            chosen.title if chosen else "",
            "; ".join(chosen.artists) if chosen else "",
            "" if item.score is None else f"{item.score:.0f}" if float(item.score).is_integer()
            else f"{item.score:.2f}".rstrip("0").rstrip("."),
        ])
    return buffer.getvalue()
