"""Журнал: идемпотентное добавление, статусы, resume, кэш."""

from tunecrossing.core.models import Track
from tunecrossing.storage.db import ItemStatus, Journal


def sample_tracks():
    return [
        Track(title="Песня один", artists=("Артист",), duration_ms=100_000,
              source_service="file", source_id="t1"),
        Track(title="Песня два", artists=("Артист",), duration_ms=110_000,
              source_service="file", source_id="t2"),
        Track(title="Песня три", artists=("Артист",), duration_ms=120_000,
              source_service="file", source_id="t3"),
    ]


def test_create_and_idempotent_add_items():
    journal = Journal(":memory:")
    job_id = journal.create_job("demo", "demo")
    tracks = sample_tracks()
    assert journal.add_items(job_id, tracks) == 3
    # Повторное добавление тех же элементов не плодит дубли (write_key UNIQUE).
    assert journal.add_items(job_id, tracks) == 0
    items = journal.list_items(job_id)
    assert len(items) == 3
    assert [item.idx for item in items] == [0, 1, 2]
    assert all(item.status is ItemStatus.PENDING for item in items)
    journal.close()


def test_update_status_and_pending_resume():
    journal = Journal(":memory:")
    job_id = journal.create_job("demo", "mock")
    tracks = sample_tracks()
    journal.add_items(job_id, tracks)
    chosen = Track(title="Песня один (нашлась)", artists=("Артист",),
                   source_service="mock", source_id="m1")
    journal.update_item_status(job_id, 0, ItemStatus.WRITTEN, chosen=chosen, score=97.0)
    journal.update_item_status(job_id, 1, ItemStatus.FAILED,
                               last_error="сбой", increment_attempts=True)
    item0 = journal.get_item(job_id, 0)
    assert item0 is not None and item0.status is ItemStatus.WRITTEN
    assert item0.chosen is not None and item0.chosen.source_id == "m1"
    assert item0.score == 97.0
    item1 = journal.get_item(job_id, 1)
    assert item1 is not None and item1.attempts == 1 and item1.last_error == "сбой"

    pending = journal.pending_items(job_id)
    # Resume: written не возвращается, failed тоже уже обработан.
    assert [item.idx for item in pending] == [2]
    journal.close()


def test_match_cache_roundtrip():
    journal = Journal(":memory:")
    track = Track(title="Песня", artists=("Артист",), source_service="mock", source_id="m9")
    journal.set_cache("isrc:ABC123", "mock", track, status="auto", score=100.0)
    payload = journal.get_cache("isrc:ABC123", "mock")
    assert payload is not None
    assert payload["status"] == "auto"
    cached = journal.get_cached_track("isrc:ABC123", "mock")
    assert cached is not None and cached.source_id == "m9"
    # Чужой сервис назначения не видит чужой кэш.
    assert journal.get_cache("isrc:ABC123", "demo") is None
    journal.close()


def test_destination_playlist_recording():
    journal = Journal(":memory:")
    job_id = journal.create_job("demo", "mock")
    journal.set_destination_playlist(job_id, "Вечер", "pl-42")
    assert journal.get_destination_playlist(job_id, "Вечер") == "pl-42"
    assert journal.get_destination_playlist(job_id, "Дорога") is None
    journal.close()
