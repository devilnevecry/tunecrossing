"""Общие помощники парсеров входных списков."""

from __future__ import annotations

import re

RU_PARSE_ERROR = (
    "Не получилось прочитать файл: не найдено ни одного трека. "
    "Проверьте, что это файл списка треков: текст (.txt), таблица (.csv), "
    "JSON (.json), список воспроизведения (.m3u/.m3u8) или библиотека iTunes (.xml)."
)


def decode_content(content: str | bytes) -> str:
    if isinstance(content, bytes):
        return content.decode("utf-8-sig", errors="replace")
    return content.lstrip("﻿")


def parse_duration_value(value: object, *, seconds: bool = False) -> int | None:
    """Длительность из значения ячейки/поля в миллисекунды (или None)."""
    if value is None or value == "":
        return None
    if isinstance(value, int | float):
        number = float(value)
        return int(round(number * 1000)) if seconds else int(round(number))
    text = str(value).strip().replace(",", ".")
    if not text:
        return None
    if ":" in text:  # mm:ss или hh:mm:ss
        parts = text.split(":")
        try:
            total = 0.0
            for part in parts:
                total = total * 60 + float(part)
        except ValueError:
            return None
        return int(round(total * 1000))
    match = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(ms|мс|s|sec|сек)?", text.casefold())
    if not match:
        return None
    number = float(match.group(1))
    unit = match.group(2) or ""
    if seconds or unit in {"s", "sec", "сек"}:
        return int(round(number * 1000))
    return int(round(number))
