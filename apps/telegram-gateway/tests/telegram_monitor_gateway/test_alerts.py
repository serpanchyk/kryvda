"""Tests for the operator alert sent when the Telegram session stops working."""

import json
import logging
from typing import Any

import pytest
from telegram_monitor_gateway import alerts
from telegram_monitor_gateway.alerts import ALERT_COOLDOWN_SECONDS, SessionAlerter
from telegram_monitor_gateway.settings import GatewaySettings

LOGGER = logging.getLogger("test")


def settings(**overrides: Any) -> GatewaySettings:
    values: dict[str, Any] = {
        "telegram_api_id": 1,
        "telegram_api_hash": "hash",
        "telegram_session_string": "session",
        "telegram_gateway_token": "t" * 32,
    }
    return GatewaySettings(**(values | overrides))


class Recorder:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.texts: list[str] = []

    async def __call__(self, text: str) -> None:
        if self.error is not None:
            raise self.error
        self.texts.append(text)


async def test_alert_repeats_only_after_the_cooldown() -> None:
    now = [0.0]
    send = Recorder()
    alerter = SessionAlerter(send, LOGGER, clock=lambda: now[0])

    await alerter.notify("first")
    now[0] = ALERT_COOLDOWN_SECONDS - 1
    await alerter.notify("suppressed")
    now[0] = ALERT_COOLDOWN_SECONDS
    await alerter.notify("second")

    assert len(send.texts) == 2
    assert "first" in send.texts[0]
    assert "second" in send.texts[1]
    assert "TELEGRAM_SESSION_STRING" in send.texts[0]


async def test_failed_delivery_is_logged_and_retried_next_time(
    caplog: pytest.LogCaptureFixture,
) -> None:
    send = Recorder(OSError("network down"))
    alerter = SessionAlerter(send, LOGGER)

    await alerter.notify("reason")
    send.error = None
    await alerter.notify("reason")

    assert "session alert failed" in caplog.text
    assert len(send.texts) == 1


async def test_alerts_are_disabled_without_bot_settings() -> None:
    alerter = SessionAlerter.from_settings(settings(telegram_alert_chat_id="42"), LOGGER)

    await alerter.notify("reason")

    assert alerter._send is None


async def test_configured_alert_posts_to_the_bot_api(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, dict[str, Any], float]] = []

    class Response:
        def __enter__(self) -> "Response":
            return self

        def __exit__(self, *_: object) -> None:
            return None

        def read(self) -> bytes:
            return b"{}"

    def urlopen(request: Any, timeout: float) -> Response:
        calls.append((request.full_url, json.loads(request.data), timeout))
        return Response()

    monkeypatch.setattr(alerts.urllib.request, "urlopen", urlopen)
    alerter = SessionAlerter.from_settings(
        settings(telegram_alert_bot_token="123:abc", telegram_alert_chat_id="42"), LOGGER
    )

    await alerter.notify("(AUTH_KEY_UNREGISTERED)")

    url, body, timeout = calls[0]
    assert url == "https://api.telegram.org/bot123:abc/sendMessage"
    assert body["chat_id"] == "42"
    assert "AUTH_KEY_UNREGISTERED" in body["text"]
    assert timeout == alerts.SEND_TIMEOUT_SECONDS
