"""Санитайзер диагностики и человеческие сообщения ошибок."""

from tunecrossing.core.errors import (
    AuthExpiredError,
    RateLimitedError,
    UnsupportedAction,
    message_for,
    sanitize_diagnostics,
)


def test_sanitize_strips_bearer_and_authorization():
    text = "GET /x Authorization: Bearer abcdefgh12345678 failed"
    cleaned = sanitize_diagnostics(text)
    assert "abcdefgh12345678" not in cleaned
    assert "Bearer ***" not in cleaned  # Authorization поглощает bearer целиком
    assert "***" in cleaned


def test_sanitize_strips_access_token_and_sp_dc():
    text = "redirect #access_token=supersecretvalue&expires_in=3600 sp_dc=cookievalue123"
    cleaned = sanitize_diagnostics(text)
    assert "supersecretvalue" not in cleaned
    assert "cookievalue123" not in cleaned
    assert "access_token=***" in cleaned
    assert "sp_dc=***" in cleaned


def test_sanitize_strips_jwt_and_cookies():
    jwt = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c"
    text = f"token {jwt} Cookie: session=abc123; theme=dark\nnext line stays"
    cleaned = sanitize_diagnostics(text)
    assert jwt not in cleaned
    assert "session=abc123" not in cleaned
    assert "theme=dark" not in cleaned
    assert "next line stays" in cleaned


def test_sanitize_keeps_plain_text_and_redacts_user_path():
    text = "ошибка сети в C:\\Users\\someuser\\tunecrossing\\log.txt код 451"
    cleaned = sanitize_diagnostics(text)
    assert "someuser" not in cleaned
    assert "C:\\Users\\***" in cleaned
    assert "код 451" in cleaned
    assert sanitize_diagnostics("") == ""


def test_human_messages_ru_en_and_hint():
    error = AuthExpiredError()
    assert error.message_ru
    assert error.message_en
    assert error.hint
    assert AuthExpiredError().to_human("en") == error.message_en
    assert message_for("auth_expired", "ru") == error.message_ru
    assert message_for("nope_code", "ru")
    unsupported = UnsupportedAction()
    assert unsupported.code == "unsupported_action"
    assert "не поддерживается" in unsupported.message_ru
    rate = RateLimitedError(retry_after=12.5)
    assert rate.retry_after == 12.5
