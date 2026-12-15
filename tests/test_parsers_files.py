"""Тесты файловых парсеров: CSV, JSON-Spotify, M3U, iTunes XML."""

import plistlib

import pytest

from tunecrossing.parsers import parse_csv, parse_itunes_xml, parse_json, parse_m3u


def test_csv_with_header_semicolon_and_seconds():
    content = (
        "Исполнитель;Название;Альбом;Длительность (сек);ISRC\n"
        "Лунный Хор;Туманы над водой;Северные берега;204;DEMO26000001\n"
    )
    tracks = parse_csv(content)
    assert len(tracks) == 1
    track = tracks[0]
    assert track.title == "Туманы над водой"
    assert track.artists == ("Лунный Хор",)
    assert track.album == "Северные берега"
    assert track.duration_ms == 204_000
    assert track.isrc == "DEMO26000001"


def test_csv_header_ms_unknown_columns_to_extra():
    content = "title,artist,duration_ms,comment\nПесня,Артист,123456,пометка\n"
    tracks = parse_csv(content)
    assert tracks[0].duration_ms == 123456
    assert tracks[0].extra["comment"] == "пометка"


def test_csv_without_header_artist_first():
    # Значения не совпадают с именами колонок-синонимов, поэтому заголовка нет.
    tracks = parse_csv("Некий Автор,Какая-то композиция\nДругой Автор,Вторая вещь")
    assert tracks[0].artists == ("Некий Автор",)
    assert tracks[0].title == "Какая-то композиция"
    assert tracks[1].title == "Вторая вещь"


def test_csv_garbage_raises():
    with pytest.raises(ValueError, match="Не получилось прочитать файл"):
        parse_csv("")


def test_json_spotify_liked_songs_shape():
    content = """{
      "tracks": {"items": [
        {"track": {"name": "Туманы над водой",
                   "artists": [{"name": "Лунный Хор"}],
                   "album": {"name": "Северные берега"},
                   "duration_ms": 204000,
                   "external_ids": {"isrc": "demo-2600-0001"},
                   "id": "sp1", "uri": "spotify:track:sp1"}},
        {"track": {"name": "Каменный мост",
                   "artists": [{"name": "Эхо Вершин"}, {"name": "Гость"}],
                   "album": {"name": "Горные тропы"},
                   "duration_ms": 187000,
                   "external_ids": {"isrc": "DEMO26000002"}}}
      ]}
    }"""
    tracks = parse_json(content)
    assert [t.title for t in tracks] == ["Туманы над водой", "Каменный мост"]
    assert tracks[0].artists == ("Лунный Хор",)
    assert tracks[0].album == "Северные берега"
    assert tracks[0].duration_ms == 204000
    assert tracks[0].isrc == "DEMO26000001"
    assert tracks[1].artists == ("Эхо Вершин", "Гость")


def test_json_generic_list_and_mydata_shape():
    generic = '[{"title": "Песня", "artist": "Артист", "album": "Альбом", "duration_ms": 1000}]'
    tracks = parse_json(generic)
    assert tracks[0].title == "Песня"
    assert tracks[0].artists == ("Артист",)

    mydata = '{"tracks": [{"name": "Трек", "artists": [{"name": "А"}], "duration_ms": 5000}]}'
    tracks2 = parse_json(mydata)
    assert tracks2[0].title == "Трек"


def test_json_garbage_raises():
    with pytest.raises(ValueError, match="Не получилось прочитать файл"):
        parse_json("{not json")
    with pytest.raises(ValueError, match="Не получилось прочитать файл"):
        parse_json('{"unrelated": 1}')


def test_m3u_extinf_and_extalb():
    content = (
        "#EXTM3U\n"
        "#EXTINF:204,Лунный Хор - Туманы над водой\n"
        "C:\\music\\mist.mp3\n"
        "#EXTALB:Горные тропы\n"
        "#EXTINF:187,Эхо Вершин — Каменный мост\n"
        "bridge.mp3\n"
    )
    tracks = parse_m3u(content)
    assert [t.title for t in tracks] == ["Туманы над водой", "Каменный мост"]
    assert tracks[0].artists == ("Лунный Хор",)
    assert tracks[0].duration_ms == 204_000
    assert tracks[1].album == "Горные тропы"
    assert tracks[0].extra["path"].endswith("mist.mp3")


def test_m3u_file_lines_fallback_and_garbage():
    tracks = parse_m3u("#EXTM3U\nmusic/Лунный Хор - Туманы над водой.mp3\n")
    assert tracks[0].title == "Туманы над водой"
    assert tracks[0].artists == ("Лунный Хор",)
    with pytest.raises(ValueError, match="Не получилось прочитать файл"):
        parse_m3u("#EXTM3U\n")


def test_itunes_xml_via_plistlib():
    payload = {
        "Tracks": {
            "A1": {"Name": "Туманы над водой", "Artist": "Лунный Хор",
                   "Album": "Северные берега", "Total Time": 204000,
                   "Persistent ID": "PID1"},
            "A2": {"Name": "Каменный мост", "Artist": "Эхо Вершин",
                   "Album": "Горные тропы", "Total Time": 187000,
                   "Persistent ID": "PID2"},
        }
    }
    content = plistlib.dumps(payload)
    tracks = parse_itunes_xml(content)
    assert [t.title for t in tracks] == ["Туманы над водой", "Каменный мост"]
    assert tracks[0].duration_ms == 204000
    assert tracks[0].extra["persistent_id"] == "PID1"
    with pytest.raises(ValueError, match="Не получилось прочитать файл"):
        parse_itunes_xml(b"not a plist at all")
