"""Матчер: auto/review/not_found, ISRC, транслитерация, кэш."""

from tunecrossing.core.matcher import Matcher
from tunecrossing.core.models import MatchConfidence, Track


def make_track(title="Туманы над водой", artists=("Лунный Хор",), duration_ms=204_000,
               isrc=None, album="Северные берега", source_id="src-1"):
    return Track(title=title, artists=artists, album=album, duration_ms=duration_ms,
                 isrc=isrc, source_service="file", source_id=source_id)


def test_auto_via_title_and_duration():
    candidate = Track(title="Туманы над водой", artists=("Лунный Хор",),
                      album="Северные берега", duration_ms=203_000,
                      source_service="demo", source_id="cat-1")
    matcher = Matcher(search=lambda q: [candidate], dest_service="demo")
    result = matcher.match(make_track())
    assert result.status is MatchConfidence.AUTO
    assert result.chosen is not None and result.chosen.source_id == "cat-1"
    assert result.score >= 85


def test_review_on_duration_clash():
    candidate = Track(title="Туманы над водой", artists=("Лунный Хор",),
                      duration_ms=300_000, source_service="demo", source_id="cat-long")
    matcher = Matcher(search=lambda q: [candidate], dest_service="demo")
    result = matcher.match(make_track(duration_ms=180_000))
    assert result.status is MatchConfidence.REVIEW
    assert result.reason_code == "duration_mismatch"
    assert result.candidates and result.candidates[0].track.source_id == "cat-long"


def test_not_found_on_low_score_and_empty():
    weird = Track(title="Совсем другая песня", artists=("Незнакомый Артист",),
                  duration_ms=100_000, source_service="demo", source_id="cat-x")
    matcher = Matcher(search=lambda q: [weird], dest_service="demo")
    result = matcher.match(make_track())
    assert result.status is MatchConfidence.NOT_FOUND

    empty = Matcher(search=lambda q: [], dest_service="demo")
    result_empty = empty.match(make_track(source_id="src-empty"))
    assert result_empty.status is MatchConfidence.NOT_FOUND
    assert result_empty.reason_code == "no_candidates"


def test_isrc_exact_even_with_text_noise():
    candidate = Track(title="Completely Different Words", artists=("Someone Else",),
                      duration_ms=204_500, isrc="DEMO-2600-0001",
                      source_service="demo", source_id="cat-isrc")
    matcher = Matcher(search=lambda q: [candidate], dest_service="demo")
    result = matcher.match(make_track(isrc="DEMO26000001"))
    assert result.status is MatchConfidence.AUTO
    assert result.reason_code == "isrc_exact"
    assert result.chosen is not None and result.chosen.source_id == "cat-isrc"


def test_transliteration_match():
    candidate = Track(title="Tumany nad vodoy", artists=("Lunniy Hor",),
                      duration_ms=204_000, source_service="demo", source_id="cat-lat")
    matcher = Matcher(search=lambda q: [candidate], dest_service="demo")
    result = matcher.match(make_track())
    assert result.status is MatchConfidence.AUTO
    assert result.chosen is not None and result.chosen.source_id == "cat-lat"


def test_cache_hit_avoids_second_search():
    calls = {"count": 0}
    candidate = Track(title="Туманы над водой", artists=("Лунный Хор",),
                      duration_ms=204_000, source_service="demo", source_id="cat-1")

    def search(query):
        calls["count"] += 1
        return [candidate]

    cache: dict = {}
    matcher = Matcher(search=search, cache=cache, dest_service="demo")
    track = make_track()
    first = matcher.match(track)
    second = matcher.match(track)
    assert first.status is MatchConfidence.AUTO
    assert second.status is MatchConfidence.AUTO
    assert second.reason_code == "cache"
    assert calls["count"] == 1


def test_auto_with_unknown_duration():
    candidate = Track(title="Туманы над водой", artists=("Лунный Хор",),
                      duration_ms=None, source_service="demo", source_id="cat-1")
    matcher = Matcher(search=lambda q: [candidate], dest_service="demo")
    result = matcher.match(make_track(duration_ms=None))
    assert result.status is MatchConfidence.AUTO


def test_top5_candidates_sorted():
    candidates = []
    for i in range(7):
        candidates.append(Track(
            title=f"Туманы над водой часть {i}" if i else "Туманы над водой",
            artists=("Лунный Хор",), duration_ms=204_000,
            source_service="demo", source_id=f"cat-{i}",
        ))
    matcher = Matcher(search=lambda q: candidates, dest_service="demo")
    result = matcher.match(make_track())
    assert len(result.candidates) == 5
    scores = [c.score for c in result.candidates]
    assert scores == sorted(scores, reverse=True)
    assert result.candidates[0].track.source_id == "cat-0"
