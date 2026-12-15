"""Демо-перенос: dry-run, реальная запись, resume без дублей, ручной выбор."""

from tunecrossing.core.matcher import Matcher
from tunecrossing.core.models import Track
from tunecrossing.services.demo import DemoService, demo_source_playlists
from tunecrossing.storage.db import Journal
from tunecrossing.transfer.engine import TransferEngine
from tunecrossing.transfer.report import report_to_csv


def make_engine(destination, journal):
    matcher = Matcher(service=destination, cache=journal,
                      dest_service=getattr(destination, "name", "demo"))
    return TransferEngine(destination, journal, matcher, sleep=lambda _s: None)


def evening_group():
    playlist = demo_source_playlists()[0]
    return [(playlist.name, list(playlist.tracks))]


def find_track(tracks, title_fragment):
    return next(t for t in tracks if title_fragment in t.title)


def test_demo_service_basics():
    demo = DemoService()
    assert demo.account_name() == "Демо-пользователь"
    assert demo.auth is not None and demo.auth.is_signed_in
    assert demo.capabilities.search and demo.capabilities.write_playlists
    refs = demo.list_playlists()
    assert any(ref.name == "Вечер у реки" for ref in refs)
    liked = demo.read_liked_tracks()
    assert liked and liked[0].title == "Туманы над водой"
    public = demo.read_public_link("demo://playlist/demo-pl-road")
    assert public.name == "Дорога и туман"
    # Транслитерационная пара находится поиском.
    cyrillic = Track(title="Туманы над водой", artists=("Лунный Хор",),
                     duration_ms=204_000, source_service="file")
    found_ids = {t.source_id for t in demo.search_catalog(cyrillic)}
    assert "demo-cat-mist-lat" in found_ids


def test_dry_run_writes_nothing():
    destination = DemoService()
    journal = Journal(":memory:")
    engine = make_engine(destination, journal)
    job_id = journal.create_job("demo", "demo")
    report = engine.run(job_id, groups=evening_group(), dry_run=True)
    assert destination.created_playlists == {}
    assert destination.destination_liked == []
    assert report.dry_run
    assert report.written == []
    # Авто-матчи (туманы, мост) посчитаны как would-write; дорога — review, призрак — not_found.
    assert report.would_write_count == 2
    assert len(report.skipped_review) == 1
    assert len(report.not_found) == 1
    assert report.created_playlist_ids == {}
    journal.close()


def test_real_run_writes_matched_only():
    destination = DemoService()
    journal = Journal(":memory:")
    engine = make_engine(destination, journal)
    job_id = journal.create_job("demo", "demo")
    report = engine.run(job_id, groups=evening_group(), dry_run=False)
    assert len(report.written) == 2
    assert len(report.skipped_review) == 1
    assert len(report.not_found) == 1
    assert report.created_playlist_ids["Вечер у реки"]
    playlist = destination.destination_playlist_by_name("Вечер у реки (Tunecrossing)")
    assert playlist is not None
    titles = {t.title for t in playlist.tracks}
    assert "Туманы над водой" in titles
    assert "Каменный мост" in titles
    assert "Песнь о дороге" not in titles
    journal.close()


def test_second_run_resume_no_duplicates():
    destination = DemoService()
    journal = Journal(":memory:")
    engine = make_engine(destination, journal)
    job_id = journal.create_job("demo", "demo")
    first = engine.run(job_id, groups=evening_group(), dry_run=False)
    playlist_id = first.created_playlist_ids["Вечер у реки"]
    count_after_first = len(destination.destination_playlist_tracks(playlist_id))

    second = engine.run(job_id, groups=evening_group(), dry_run=False)
    count_after_second = len(destination.destination_playlist_tracks(playlist_id))
    assert count_after_second == count_after_first == 2
    # Плейлист не пересоздаётся: тот же id переиспользован из журнала.
    assert len(destination.created_playlists) == 1
    assert second.target_playlist_ids["Вечер у реки"] == playlist_id
    titles = [t.title for t in destination.destination_playlist_tracks(playlist_id)]
    assert len(titles) == len(set(titles))
    journal.close()


def test_review_skipped_unless_manual_choice():
    destination = DemoService()
    journal = Journal(":memory:")
    engine = make_engine(destination, journal)
    job_id = journal.create_job("demo", "demo")
    groups = evening_group()
    road_idx = next(i for i, t in enumerate(groups[0][1]) if "Песнь о дороге" in t.title)
    road_candidate = next(
        t for t in destination.search_catalog(groups[0][1][road_idx])
        if t.source_id == "demo-cat-road-long"
    )
    report = engine.run(
        job_id, groups=groups, dry_run=False,
        manual_choices={road_idx: road_candidate},
    )
    # Ручной выбор перевёл review-трек в записанные.
    assert any("Песнь о дороге" in item.source.title for item in report.written)
    assert report.skipped_review == []
    playlist = destination.destination_playlist_by_name("Вечер у реки (Tunecrossing)")
    assert playlist is not None
    assert any(t.source_id == "demo-cat-road-long" for t in playlist.tracks)
    journal.close()


def test_likes_group_and_csv_report():
    destination = DemoService()
    journal = Journal(":memory:")
    engine = make_engine(destination, journal)
    job_id = journal.create_job("demo", "demo")
    liked = destination.read_liked_tracks()
    report = engine.run(
        job_id, dry_run=False, write_likes=True,
        groups=[("Любимые треки", liked)],
    )
    assert len(report.written) == len(liked)
    assert len(destination.destination_liked) == len(liked)
    csv_text = report_to_csv(report)
    header = csv_text.splitlines()[0]
    assert header.startswith("title,artists,album,status,matched_title")
    assert "Туманы над водой" in csv_text
    assert "written" in csv_text
    journal.close()


def test_progress_and_pause_check():
    destination = DemoService()
    journal = Journal(":memory:")
    engine = make_engine(destination, journal)
    events: list[dict] = []
    pause_calls = {"n": 0}

    def pause_check():
        pause_calls["n"] += 1
        return pause_calls["n"] <= 1  # один раз «на паузе», затем продолжается

    job_id = journal.create_job("demo", "demo")
    report = engine.run(
        job_id, groups=evening_group(), dry_run=True,
        pause_check=pause_check, progress=events.append,
    )
    assert report.total == 4
    assert events and events[-1]["done"] == report.total
    assert any(e.get("current") for e in events[:-1])
    journal.close()
