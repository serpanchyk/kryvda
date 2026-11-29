"""Temporary probe: can the cluster network open connections to Telegram?

The department server cannot reach Telegram, so the gateway runs on Vercel. This probe checks
whether the Kubernetes cluster network is restricted the same way, without any Telegram
credentials. Remove it once the gateway hosting decision is made.
"""

import asyncio
import ssl
import time
from collections.abc import Awaitable, Callable
from typing import Any

PROBE_TIMEOUT_SECONDS = 5.0
# (label, host, port, use TLS). MTProto data centres speak their own protocol on 443, so only
# the TCP connection is checked there; the Bot API host is checked through a full TLS handshake.
TARGETS: tuple[tuple[str, str, int, bool], ...] = (
    ("telegram_dc1", "149.154.175.53", 443, False),
    ("telegram_dc2", "149.154.167.51", 443, False),
    ("telegram_dc4", "149.154.167.91", 443, False),
    ("telegram_dc5", "91.108.56.130", 443, False),
    ("api.telegram.org_tls", "api.telegram.org", 443, True),
    ("control_vercel_tls", "telegram-gateway-ten.vercel.app", 443, True),
)

Connector = Callable[..., Awaitable[tuple[Any, Any]]]


async def probe_target(
    host: str, port: int, use_tls: bool, connect: Connector = asyncio.open_connection
) -> dict[str, object]:
    """Open one connection and report whether it succeeded.

    Args:
        host: Host name or IP address.
        port: TCP port.
        use_tls: Whether to complete a TLS handshake with server-name verification.
        connect: Connection factory, replaceable in tests.

    Returns:
        Outcome with elapsed milliseconds and, on failure, the error class and message.
    """
    started = time.monotonic()
    try:
        kwargs: dict[str, object] = {"ssl": ssl.create_default_context()} if use_tls else {}
        _, writer = await asyncio.wait_for(
            connect(host, port, **kwargs), timeout=PROBE_TIMEOUT_SECONDS
        )
        writer.close()
        result: dict[str, object] = {"ok": True}
    except Exception as error:
        result = {"ok": False, "error": f"{type(error).__name__}: {error}"[:200]}
    result["elapsed_ms"] = round((time.monotonic() - started) * 1000)
    return result


async def probe_telegram(connect: Connector = asyncio.open_connection) -> dict[str, object]:
    """Probe every target concurrently.

    Args:
        connect: Connection factory, replaceable in tests.

    Returns:
        Per-target outcomes keyed by label.
    """
    outcomes = await asyncio.gather(
        *(probe_target(host, port, tls, connect) for _, host, port, tls in TARGETS)
    )
    return {label: outcome for (label, *_), outcome in zip(TARGETS, outcomes, strict=True)}
