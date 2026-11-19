"""Operator alert sent through a Telegram bot when the collection session stops working."""

import asyncio
import json
import logging
import time
import urllib.request
from collections.abc import Awaitable, Callable

from telegram_monitor_gateway.settings import GatewaySettings

BOT_API_URL = "https://api.telegram.org/bot{token}/sendMessage"
# The scraper asks for every channel within one minute; one alert per collection run is enough,
# and a cold start or the next hourly run repeats it until the session is replaced.
ALERT_COOLDOWN_SECONDS = 30 * 60
SEND_TIMEOUT_SECONDS = 10

Sender = Callable[[str], Awaitable[None]]


def alert_text(reason: str) -> str:
    """Compose the Ukrainian alert shown to the operator.

    Args:
        reason: Gateway error naming Telegram's code and remedy.

    Returns:
        Message text for the bot.
    """
    return (
        "Кривда: збір дописів із Telegram зупинено.\n"
        f"{reason}\n\n"
        "Що робити: `uv run telegram-monitor-authorize --qr` → замінити TELEGRAM_SESSION_STRING "
        "у Vercel (лише Production) → Redeploy. Нагадування повторюватиметься щогодини."
    )


class SessionAlerter:
    """Notify the operator once per cooldown window; delivery failures are only logged.

    Args:
        send: Delivers one message text; ``None`` disables alerts.
        logger: Gateway logger for delivery outcomes.
        clock: Monotonic time source.
    """

    def __init__(
        self,
        send: Sender | None,
        logger: logging.Logger,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._send = send
        self._logger = logger
        self._clock = clock
        self._last_sent: float | None = None

    @classmethod
    def from_settings(cls, settings: GatewaySettings, logger: logging.Logger) -> "SessionAlerter":
        """Build an alerter that posts through the Bot API when a bot and chat are configured.

        Args:
            settings: Gateway runtime settings.
            logger: Gateway logger.

        Returns:
            Enabled alerter, or a disabled one when either setting is missing.
        """
        if settings.telegram_alert_bot_token is None or settings.telegram_alert_chat_id is None:
            return cls(None, logger)
        url = BOT_API_URL.format(token=settings.telegram_alert_bot_token.get_secret_value())
        chat_id = settings.telegram_alert_chat_id

        def post(text: str) -> None:
            body = json.dumps({"chat_id": chat_id, "text": text}).encode()
            request = urllib.request.Request(
                url, data=body, headers={"Content-Type": "application/json"}, method="POST"
            )
            with urllib.request.urlopen(request, timeout=SEND_TIMEOUT_SECONDS) as response:
                response.read()

        async def send(text: str) -> None:
            await asyncio.to_thread(post, text)

        return cls(send, logger)

    async def notify(self, reason: str) -> None:
        """Send the alert unless alerts are disabled or one was sent within the cooldown.

        Args:
            reason: Gateway error naming Telegram's code and remedy.
        """
        if self._send is None:
            return
        now = self._clock()
        if self._last_sent is not None and now - self._last_sent < ALERT_COOLDOWN_SECONDS:
            return
        try:
            await self._send(alert_text(reason))
        except Exception as error:
            # The bot token is part of the URL, so only the error class is logged.
            self._logger.error("session alert failed", extra={"error": type(error).__name__})
            return
        self._last_sent = now
        self._logger.info("session alert sent")
