"""SQLite-журнал переносов и кэш матчера (ARCHITECTURE §6.4, ADR-009).

Один локальный файл, stdlib sqlite3, секретов в БД нет. Идемпотентность записи:
``write_key`` уникален в пределах job'а (UNIQUE(job_id, write_key)) — повторное
добавление тех же элементов не плодит дублей, возобновление берёт pending_items.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from tunecrossing.core.models import MatchCandidate, Track


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


class ItemStatus(StrEnum):
    PENDING = "pending"
    MATCHED = "matched"
    REVIEW = "review"
    NOT_FOUND = "not_found"
    WRITTEN = "written"
    FAILED = "failed"
    SKIPPED = "skipped"


#: Статусы, с которыми элемент ещё ждёт обработки при возобновлении.
_WORK_REMAINING = (ItemStatus.PENDING, ItemStatus.MATCHED, ItemStatus.REVIEW)


@dataclass
class ItemRecord:
    """Одна строка items журнала в разобранном виде."""

    idx: int
    track: Track
    status: ItemStatus
    chosen: Track | None = None
    candidates: tuple[MatchCandidate, ...] = ()
    score: float | None = None
    attempts: int = 0
    last_error: str | None = None
    write_key: str = ""
    destination_playlist_id: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)


def _candidate_to_json(candidate: MatchCandidate | dict[str, Any] | Track) -> dict[str, Any]:
    if isinstance(candidate, MatchCandidate):
        return candidate.to_dict()
    if isinstance(candidate, Track):
        return {"track": candidate.to_dict(), "score": 0.0, "duration_diff_ms": None}
    track_data = candidate.get("track") or candidate
    return {
        "track": track_data,
        "score": float(candidate.get("score") or 0.0),
        "duration_diff_ms": candidate.get("duration_diff_ms"),
    }


class Journal:
    """Журнал job'ов и кэш матчера в SQLite. Путь инжектится; ``:memory:`` для тестов."""

    def __init__(self, path: str = ":memory:") -> None:
        self.path = path
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._create_schema()

    def _create_schema(self) -> None:
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS jobs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source TEXT NOT NULL DEFAULT '',
                destination TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT '',
                state TEXT NOT NULL DEFAULT 'pending',
                destination_playlists_json TEXT NOT NULL DEFAULT '{}'
            );
            CREATE TABLE IF NOT EXISTS items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                job_id INTEGER NOT NULL REFERENCES jobs(id),
                idx INTEGER NOT NULL,
                track_json TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                chosen_json TEXT,
                candidates_json TEXT,
                score REAL,
                attempts INTEGER NOT NULL DEFAULT 0,
                last_error TEXT,
                write_key TEXT NOT NULL,
                destination_playlist_id TEXT,
                UNIQUE(job_id, write_key)
            );
            CREATE INDEX IF NOT EXISTS idx_items_job ON items(job_id, idx);
            CREATE TABLE IF NOT EXISTS match_cache (
                key TEXT PRIMARY KEY,
                dest_service TEXT NOT NULL DEFAULT '',
                chosen_json TEXT,
                updated_at TEXT NOT NULL DEFAULT ''
            );
            """
        )
        self._conn.commit()

    # -- jobs -------------------------------------------------------------------
    def create_job(self, source: str, destination: str) -> int:
        with self._lock:
            cursor = self._conn.execute(
                "INSERT INTO jobs (source, destination, created_at, state)"
                " VALUES (?, ?, ?, 'running')",
                (source, destination, _now_iso()),
            )
            self._conn.commit()
            return int(cursor.lastrowid)

    def update_job_state(self, job_id: int, state: str) -> None:
        with self._lock:
            self._conn.execute("UPDATE jobs SET state = ? WHERE id = ?", (state, job_id))
            self._conn.commit()

    def get_destination_playlists(self, job_id: int) -> dict[str, str]:
        with self._lock:
            row = self._conn.execute(
                "SELECT destination_playlists_json FROM jobs WHERE id = ?", (job_id,)
            ).fetchone()
        if row is None or not row[0]:
            return {}
        try:
            parsed = json.loads(row[0])
        except (json.JSONDecodeError, TypeError):
            return {}
        return {str(k): str(v) for k, v in parsed.items()} if isinstance(parsed, dict) else {}

    def set_destination_playlist(self, job_id: int, group_key: str, playlist_id: str) -> None:
        """Записать id созданного плейлиста группы (check-before-recreate, ADR-009)."""
        mapping = self.get_destination_playlists(job_id)
        mapping[group_key] = playlist_id
        with self._lock:
            self._conn.execute(
                "UPDATE jobs SET destination_playlists_json = ? WHERE id = ?",
                (json.dumps(mapping, ensure_ascii=False), job_id),
            )
            self._conn.commit()

    def get_destination_playlist(self, job_id: int, group_key: str) -> str | None:
        return self.get_destination_playlists(job_id).get(group_key)

    # -- items ------------------------------------------------------------------
    @staticmethod
    def _write_key(idx: int, track: Track) -> str:
        return f"{idx}:{track.cache_key()}"

    def add_items(self, job_id: int, tracks: Iterable[Track]) -> int:
        """Добавить элементы job'а идемпотентно по write_key; вернуть число новых."""
        track_list = list(tracks)
        inserted = 0
        with self._lock:
            for idx, track in enumerate(track_list):
                cursor = self._conn.execute(
                    "INSERT OR IGNORE INTO items (job_id, idx, track_json, status, write_key)"
                    " VALUES (?, ?, ?, 'pending', ?)",
                    (job_id, idx, json.dumps(track.to_dict(), ensure_ascii=False),
                     self._write_key(idx, track)),
                )
                inserted += cursor.rowcount if cursor.rowcount > 0 else 0
            self._conn.commit()
        return inserted

    def update_item_status(
        self,
        job_id: int,
        idx: int,
        status: ItemStatus | str,
        *,
        chosen: Track | None = None,
        candidates: Iterable[MatchCandidate | dict[str, Any] | Track] | None = None,
        score: float | None = None,
        last_error: str | None = None,
        increment_attempts: bool = False,
        destination_playlist_id: str | None = None,
    ) -> None:
        status_value = status.value if isinstance(status, ItemStatus) else str(status)
        assignments = ["status = ?"]
        params: list[Any] = [status_value]
        if chosen is not None:
            assignments.append("chosen_json = ?")
            params.append(json.dumps(chosen.to_dict(), ensure_ascii=False))
        if candidates is not None:
            assignments.append("candidates_json = ?")
            params.append(json.dumps([_candidate_to_json(c) for c in candidates],
                                     ensure_ascii=False))
        if score is not None:
            assignments.append("score = ?")
            params.append(float(score))
        assignments.append("last_error = ?")
        params.append(last_error)
        if increment_attempts:
            assignments.append("attempts = attempts + 1")
        if destination_playlist_id is not None:
            assignments.append("destination_playlist_id = ?")
            params.append(destination_playlist_id)
        params.extend([job_id, idx])
        with self._lock:
            self._conn.execute(
                f"UPDATE items SET {', '.join(assignments)} WHERE job_id = ? AND idx = ?",
                params,
            )
            self._conn.commit()

    def _row_to_record(self, row: sqlite3.Row) -> ItemRecord:
        track = Track.from_dict(json.loads(row["track_json"]))
        chosen = Track.from_dict(json.loads(row["chosen_json"])) if row["chosen_json"] else None
        candidates: tuple[MatchCandidate, ...] = ()
        if row["candidates_json"]:
            raw = json.loads(row["candidates_json"])
            if isinstance(raw, list):
                candidates = tuple(MatchCandidate.from_dict(c) for c in raw if isinstance(c, dict))
        return ItemRecord(
            idx=int(row["idx"]),
            track=track,
            status=ItemStatus(str(row["status"])),
            chosen=chosen,
            candidates=candidates,
            score=float(row["score"]) if row["score"] is not None else None,
            attempts=int(row["attempts"] or 0),
            last_error=row["last_error"],
            write_key=str(row["write_key"]),
            destination_playlist_id=row["destination_playlist_id"],
        )

    def list_items(self, job_id: int) -> list[ItemRecord]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM items WHERE job_id = ? ORDER BY idx", (job_id,)
            ).fetchall()
        return [self._row_to_record(row) for row in rows]

    def get_item(self, job_id: int, idx: int) -> ItemRecord | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM items WHERE job_id = ? AND idx = ?", (job_id, idx)
            ).fetchone()
        return self._row_to_record(row) if row is not None else None

    def pending_items(self, job_id: int) -> list[ItemRecord]:
        """Элементы, ещё не доведённые до written/skipped — для возобновления."""
        remaining = {status.value for status in _WORK_REMAINING}
        return [item for item in self.list_items(job_id) if item.status.value in remaining]

    # -- кэш матчера -------------------------------------------------------------
    @staticmethod
    def _stored_key(key: str, dest_service: str) -> str:
        return f"{dest_service}{key}" if dest_service else key

    def set_cache(
        self,
        key: str,
        dest_service: str = "",
        chosen: Track | dict[str, Any] | None = None,
        *,
        status: str | None = None,
        score: float | None = None,
    ) -> None:
        chosen_dict: dict[str, Any] | None = None
        if isinstance(chosen, Track):
            chosen_dict = chosen.to_dict()
        elif isinstance(chosen, dict):
            chosen_dict = chosen.get("chosen") if isinstance(chosen.get("chosen"), dict) \
                else chosen
            if status is None and isinstance(chosen.get("status"), str):
                status = chosen["status"]
            if score is None and chosen.get("score") is not None:
                score = float(chosen["score"])
        payload = {
            "chosen": chosen_dict,
            "status": status or ("auto" if chosen_dict else "not_found"),
            "score": score,
        }
        stored = self._stored_key(key, dest_service)
        with self._lock:
            self._conn.execute(
                "INSERT INTO match_cache (key, dest_service, chosen_json, updated_at)"
                " VALUES (?, ?, ?, ?)"
                " ON CONFLICT(key) DO UPDATE SET dest_service = excluded.dest_service,"
                " chosen_json = excluded.chosen_json, updated_at = excluded.updated_at",
                (stored, dest_service, json.dumps(payload, ensure_ascii=False), _now_iso()),
            )
            self._conn.commit()

    def get_cache(self, key: str, dest_service: str = "") -> dict[str, Any] | None:
        stored = self._stored_key(key, dest_service)
        with self._lock:
            row = self._conn.execute(
                "SELECT chosen_json FROM match_cache WHERE key = ?", (stored,)
            ).fetchone()
        if row is None or row[0] is None:
            return None
        try:
            payload = json.loads(row[0])
        except (json.JSONDecodeError, TypeError):
            return None
        if not isinstance(payload, dict):
            return None
        return payload

    def get_cached_track(self, key: str, dest_service: str = "") -> Track | None:
        payload = self.get_cache(key, dest_service)
        if payload is None:
            return None
        chosen = payload.get("chosen")
        return Track.from_dict(chosen) if isinstance(chosen, dict) else None

    # Алиасы под разные вызывающие места.
    get_match_cache = get_cache
    set_match_cache = set_cache
    cache_get = get_cache
    cache_set = set_cache

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def __enter__(self) -> Journal:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()
