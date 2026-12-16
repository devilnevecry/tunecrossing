"""Регрессия живого теста 2026-12-16: iTunes 429 ронял весь preview.

1) Движок: падение поиска назначения на одном треке не останавливает остальные.
2) iTunes-клиент: 429 -> повтор после паузы (Retry-After), а не исключение наружу.
"""

import httpx

from tunecrossing.core.models import Track
from tunecrossing.services.apple import ITunesSearchClient
from tunecrossing.services.demo import DemoService, demo_source_playlists
from tunecrossing.storage.db import Journal
from tunecrossing.transfer.engine import TransferEngine


class FlakySearchDemo(DemoService):
    """Демо-назначение, у которого поиск падает на треках с маркером BOOM."""

    def search_catalog(self, query):
        if "BOOM" in (query.title or ""):
            raise RuntimeError("HTTP 429: too many requests")
        return super().search_catalog(query)


def test_engine_survives_search_failure_on_one_track():
    destination = FlakySearchDemo()
    journal = Journal(":memory:")
    engine = TransferEngine(destination, journal, sleep=lambda _s: None)
    job_id = journal.create_job("demo", "demo")
    playlist = demo_source_playlists()[0]
    boom = Track(title="BOOM track", artists=("Someone",), source_service="file")
    groups = [(playlist.name, [boom, *playlist.tracks])]
    report = engine.run(job_id, groups=groups, dry_run=True)  # не должно бросать
    failed_titles = [item.source.title for item in report.failed]
    assert failed_titles == ["BOOM track"]
    # Остальные треки обработаны: есть would_write/review/not_found из демо-каталога.
    assert report.would_write_count >= 1
    items = {item.idx: item for item in journal.list_items(job_id)}
    assert items[0].status.value == "failed"
    assert "429" in (items[0].last_error or "")
    assert len(items) == 1 + len(playlist.tracks)
    journal.close()


def test_itunes_client_retries_on_429_then_succeeds():
    calls = {"n": 0}
    sleeps: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(429, headers={"Retry-After": "7"}, text="rate")
        return httpx.Response(
            200,
            json={
                "resultCount": 1,
                "results": [
                    {
                        "trackId": 123,
                        "trackName": "Song",
                        "artistName": "Artist",
                        "collectionName": "Album",
                        "trackTimeMillis": 200000,
                    }
                ],
            },
        )

    client = ITunesSearchClient(
        transport=httpx.MockTransport(handler),
        sleeper=sleeps.append,
        min_interval=0.0,
    )
    results = client.search("Artist Song")
    assert calls["n"] == 2
    assert sleeps == [7.0]  # Retry-After уважён ровно один раз
    assert [t.source_id for t in results] == ["123"]
