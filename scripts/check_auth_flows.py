#!/usr/bin/env python3
"""Офлайн-проверка поток авторизации: демо/фейки, без сети и без браузера.

Запуск: python scripts/check_auth_flows.py
Печатает строки PASS по каждому подшагу; ненулевой код выхода — при провале.
Сеть запрещена перехватом socket: любая попытка реального соединения падает.
"""

from __future__ import annotations

import base64
import hashlib
import json
import socket
import sys
import time


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _fake_jwt(payload: dict) -> str:
    header = {"alg": "none", "typ": "JWT"}
    return ".".join(
        [
            _b64url(json.dumps(header, separators=(",", ":")).encode()),
            _b64url(json.dumps(payload, separators=(",", ":")).encode()),
            _b64url(b"synthetic-signature-for-offline-check"),
        ]
    )


def _block_network() -> None:
    def _boom(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("Сеть запрещена в офлайн-проверке auth-потоков")

    socket.socket.connect = _boom  # type: ignore[method-assign]
    socket.create_connection = _boom  # type: ignore[misc]


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    except Exception:
        pass
    _block_network()
    # src/ layout: запуск без установки пакета
    sys.path.insert(0, str(__file__).rsplit("scripts", 1)[0] + "src")

    failures: list[str] = []

    def check(label: str, fn) -> None:
        try:
            fn()
            print(f"PASS: {label}")
        except Exception as exc:  # noqa: BLE001 — отчёт, не проброс
            failures.append(label)
            print(f"FAIL: {label}: {exc!r}")

    def _imports() -> None:
        import tunecrossing.services.apple  # noqa: F401
        import tunecrossing.services.demo  # noqa: F401
        import tunecrossing.services.spotify  # noqa: F401
        import tunecrossing.services.yandex  # noqa: F401

    check("import всех сервисов", _imports)

    def _demo_login() -> None:
        from tunecrossing.services.demo import DemoService

        svc = DemoService()
        name = svc.auth.login() if svc.auth else None
        assert svc.auth is not None and svc.auth.is_signed_in
        assert name == "Демо-пользователь"
        assert svc.list_playlists()
        assert svc.search_catalog(svc.read_liked_tracks()[0])

    check("DemoService: фейковый вход и каталог", _demo_login)

    def _yandex_restore() -> None:
        from tunecrossing.services.yandex import InMemoryTokenStore, YandexAuthStrategy

        store = InMemoryTokenStore()
        store.save("synthetic-token-for-offline-check", expires_at=time.time() + 3600)
        seen: list[str] = []

        def verifier(token: str) -> str | None:
            seen.append(token)
            return "Synthetic Account" if token.startswith("synthetic-") else None

        auth = YandexAuthStrategy(store=store, verifier=verifier)
        assert auth.restore() is True, "restore() должен вернуть True при живом фейковом токене"
        assert auth.is_signed_in
        assert auth.display_name == "Synthetic Account"
        assert seen and seen[0].startswith("synthetic-")
        auth.logout()
        assert not auth.is_signed_in

    check("Yandex: in-memory token-store + fake verifier restore", _yandex_restore)

    def _spotify_harvest() -> None:
        from tunecrossing.services.spotify import harvest_hashes

        digest = hashlib.sha256(b"synthetic-persisted-query").hexdigest()
        js = f'{{"getPlaylist":{{"sha256Hash":"{digest}"}}}}'
        found = harvest_hashes([js])
        assert found.get("getPlaylist", "").lower() == digest, found
        # триплетная форма бандла
        digest2 = hashlib.sha256(b"synthetic-2").hexdigest()
        js2 = f'"searchCatalog","query","{digest2}"'
        found2 = harvest_hashes([js2])
        assert digest2 in {v.lower() for v in found2.values()}, found2

    check("Spotify: harvest persisted-хэшей на синтетическом JS", _spotify_harvest)

    def _apple_bearer() -> None:
        from tunecrossing.services.apple import extract_amp_bearer

        now = int(time.time())
        token = _fake_jwt(
            {"iss": "AMPWebPlay", "exp": now + 3600, "aud": "synthetic"}
        )
        js = f'const x = "{token}";'
        found = extract_amp_bearer([js])
        assert found == token, found

    check("Apple: извлечение анонимного bearer из синтетического JS", _apple_bearer)

    def _no_network() -> None:
        # Любая попытка соединения должна падать AssertionError из блока выше.
        try:
            socket.create_connection(("example.invalid", 443), timeout=1)
        except AssertionError:
            return
        raise AssertionError("Сеть не была заблокирована")

    check("сеть заблокирована (assert NO network)", _no_network)

    if failures:
        print(f"FAIL: провалено подшагов: {len(failures)}")
        return 1
    print("PASS: все офлайн auth-потоки работают")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
