"""amp-search как основной поиск Apple (живой тест 2026-12-16): парсинг ответа,
сторфронт аккаунта кэшируется, сервис предпочитает amp фолбэку iTunes.
"""

from __future__ import annotations

import httpx

from tunecrossing.core.models import Track
from tunecrossing.services.apple import AppleAmpClient, AppleMusicService, ITunesSearchClient

SONG = {
    "id": "1655651489",
    "type": "songs",
    "attributes": {
        "name": "MAYBACH",
        "artistName": "SODA LUV",
        "albumName": "НИЧЕГО ЛИЧНОГО 2",
        "durationInMillis": 144896,
        "isrc": "FRX762200001",
    },
}


def make_amp(calls: list[str], sleeps: list[float]) -> AppleAmpClient:
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if request.url.path.endswith("/me/storefront"):
            return httpx.Response(200, json={"data": [{"id": "ru"}]})
        assert request.url.path.endswith("/catalog/ru/search")
        assert request.url.params.get("term")
        return httpx.Response(
            200, json={"results": {"songs": {"data": [SONG]}}})

    return AppleAmpClient(
        bearer="bearer-test",
        music_user_token="mut-test",
        transport=httpx.MockTransport(handler),
        sleeper=sleeps.append,
        pacing=0.5,
    )


def test_amp_search_catalog_parses_and_caches_storefront():
    calls: list[str] = []
    sleeps: list[float] = []
    amp = make_amp(calls, sleeps)
    tracks = amp.search_catalog(Track(title="MAYBACH", artists=("SODA LUV",)))
    assert len(tracks) == 1
    assert tracks[0].title == "MAYBACH"
    assert tracks[0].artists == ("SODA LUV",)
    assert tracks[0].source_id == "1655651489"
    assert tracks[0].duration_ms == 144896
    assert tracks[0].isrc == "FRX762200001"
    # второй поиск: сторфронт не запрашивается повторно, пейсинг сработал
    amp.search_catalog("SODA LUV MAYBACH")
    assert calls.count("/v1/me/storefront") == 1
    assert sleeps, "второй amp-поиск должен был подождать по пейсингу"


def test_query_variants_clean_title_and_artist_prefix():
    track = Track(
        title="Промо (Prod. by Wex)",
        artists=("CMW - Compton's Most Wanted", "Heronwater"),
    )
    variants = AppleMusicService._query_variants(track)
    assert variants[0] == "CMW - Compton's Most Wanted Heronwater Промо (Prod. by Wex)"
    assert "Compton's Most Wanted Heronwater Промо" in variants


def test_service_search_retries_cleaned_variant_when_empty():
    seen: list[str] = []

    class FakeAmp:
        def search_catalog(self, variant):
            seen.append(variant)
            if "(Prod." in variant:
                return []
            return [Track(title="Промо", artists=("Heronwater",), source_id="1")]

    empty_itunes = ITunesSearchClient(
        transport=httpx.MockTransport(
            lambda r: httpx.Response(200, json={"results": []})))
    service = AppleMusicService(amp_client=FakeAmp(), itunes_client=empty_itunes)
    found = service.search_catalog(
        Track(title="Промо (Prod. by Wex)", artists=("Heronwater",)))
    assert [t.source_id for t in found] == ["1"]
    assert len(seen) >= 2  # второй вариант сработал


def test_service_prefers_amp_search_over_itunes():
    calls: list[str] = []
    amp = make_amp(calls, [])

    class ExplodingItunes:
        def search_catalog(self, query):  # pragma: no cover
            raise AssertionError("iTunes не должен вызываться при живой amp-сессии")

    service = AppleMusicService(amp_client=amp, itunes_client=ExplodingItunes())
    found = service.search_catalog(Track(title="MAYBACH", artists=("SODA LUV",)))
    assert [t.source_id for t in found] == ["1655651489"]
