#!/usr/bin/env python3
"""Сканировать репозиторий на случайно попавшие секреты (офлайн, без сети).

Имя файла с подчёркиваниями (scripts/check_no_secrets.py) — запускаемое;
в ARCHITECTURE/CI также встречается написание check-no-secrets.py.

Сканируются каталоги src/, docs/, .github/, packaging/ и README-файлы корня.
Исключены: tests/ (синтетические фикстуры там генерируют фейковые JWT),
бинарные ассеты, кэши и сам этот скрипт (в нём живут сами паттерны).

Паттерны (имена, но не значения секретов!):
- блок приватного ключа (BEGIN ... PRIVATE KEY);
- присваивание секрета приложения с литеральным значением в кавычках длиной > 8;
- захардкоженный Bearer с JWT-началом eyJ...;
- литерал куки сессии Spotify (имя куки + значение);
- литерал пароля в коде.

Запуск: python scripts/check_no_secrets.py [корень]
Выход: 0 — чисто, 1 — есть находки (печатаются путь:строка и имя паттерна,
значение секрета НЕ печатается).
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

# Имена паттернов строятся по частям, чтобы сам скрипт не срабатывал на себя.
_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "private-key-block",
        re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    ),
    (
        "app-secret-literal",
        re.compile(r"""client""" + r"""_secret\s*[:=]\s*['"][^'"]{9,}['"]"""),
    ),
    (
        "hardcoded-bearer-jwt",
        re.compile(r"Bearer\s+eyJ[A-Za-z0-9_-]{20,}"),
    ),
    (
        "session-cookie-literal",
        re.compile(
            r"""sp""" + r"""_dc\s*[:=]\s*['"][^'"]{4,}['"]|"""
            + r"""sp""" + r"""_dc=[A-Za-z0-9._-]{8,}"""
        ),
    ),
    (
        "password-literal",
        re.compile(r"""pass""" + r"""word\s*[:=]\s*['"][^'"]{4,}['"]""", re.IGNORECASE),
    ),
]

_SKIP_DIRS = {
    "__pycache__",
    ".git",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    ".playwright-mcp",
    "build",
    "dist",
    "node_modules",
    "tests",
}
_SKIP_SUFFIXES = {
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".ico",
    ".zip",
    ".pyc",
    ".pyo",
    ".db",
    ".exe",
    ".dll",
    ".so",
    ".dylib",
}
_TEXT_SUFFIXES = {".py", ".md", ".yml", ".yaml", ".toml", ".html", ".css", ".js", ".txt", ""}

_SCAN_DIRS = ("src", "docs", ".github", "packaging")
_SCAN_ROOT_FILES = ("README.md", "README.en.md", "CHANGELOG.md", "SECURITY.md")


def iter_files(root: Path) -> list[Path]:
    files: list[Path] = []
    self_path = Path(__file__).resolve()
    for dirname in _SCAN_DIRS:
        base = root / dirname
        if not base.is_dir():
            continue
        for path in base.rglob("*"):
            if not path.is_file():
                continue
            if any(part in _SKIP_DIRS for part in path.parts):
                continue
            if path.suffix.lower() in _SKIP_SUFFIXES:
                continue
            if path.suffix.lower() not in _TEXT_SUFFIXES and path.name not in (".gitignore",):
                # пропускаем неизвестные бинарные расширения, но .md/.py и т.п. берём всегда
                if path.suffix:
                    continue
            try:
                if path.resolve() == self_path:
                    continue
            except OSError:
                pass
            files.append(path)
    for name in _SCAN_ROOT_FILES:
        candidate = root / name
        if candidate.is_file():
            files.append(candidate)
    return sorted(files)


def scan_file(path: Path) -> list[tuple[int, str]]:
    findings: list[tuple[int, str]] = []
    try:
        text = path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return findings
    for lineno, line in enumerate(text.splitlines(), start=1):
        for name, pattern in _PATTERNS:
            if pattern.search(line):
                findings.append((lineno, name))
    return findings


def main(argv: list[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    except Exception:
        pass
    args = list(sys.argv[1:] if argv is None else argv)
    root = Path(args[0]).resolve() if args else Path(__file__).resolve().parent.parent
    files = iter_files(root)
    total = 0
    for path in files:
        for lineno, name in scan_file(path):
            try:
                shown = path.resolve().relative_to(root)
            except ValueError:
                shown = path
            print(f"{shown}:{lineno}: pattern={name}")
            total += 1
    if total:
        print(f"FAIL: найдено подозрительных литералов: {total} (значения не печатаются)")
        return 1
    print(f"PASS: секретов не найдено (проверено файлов: {len(files)})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
