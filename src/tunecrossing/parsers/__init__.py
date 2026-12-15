"""Парсеры входных списков: текст, CSV, JSON, M3U, iTunes XML.

Все парсеры возвращают ``list[Track]`` с ``source_service="file"`` и бросают
``ValueError`` с человеческим RU-сообщением на мусоре.
"""

from tunecrossing.parsers.csv_list import parse_csv
from tunecrossing.parsers.itunes_xml import parse_itunes_xml
from tunecrossing.parsers.json_list import parse_json
from tunecrossing.parsers.m3u_list import parse_m3u
from tunecrossing.parsers.text_list import parse_text_list, split_artist_title

__all__ = [
    "parse_csv",
    "parse_itunes_xml",
    "parse_json",
    "parse_m3u",
    "parse_text_list",
    "split_artist_title",
]
