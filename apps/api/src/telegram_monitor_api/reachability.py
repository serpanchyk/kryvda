"""Temporary probe: can the cluster network open connections to Telegram?

The department server cannot reach Telegram, so the gateway runs on Vercel. This probe checks
whether the Kubernetes cluster network is restricted the same way, without any Telegram
credentials. Remove it once the gateway hosting decision is made.
"""

import asyncio
import os
import ssl
import struct
import time
import zlib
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

REQ_PQ_MULTI = 0xBE7E8EF1
RES_PQ = 0x05162463


def full_transport_packet(payload: bytes, seq_no: int = 0) -> bytes:
    """Frame a payload in MTProto's full TCP transport, Telethon's default."""
    header = struct.pack("<ii", len(payload) + 12, seq_no) + payload
    return header + struct.pack("<I", zlib.crc32(header))


def req_pq_multi(nonce: bytes, now: float) -> bytes:
    """Build the unencrypted first key-exchange message; it needs no account or credentials."""
    message_id = int(now * 2**32) & ~3
    body = struct.pack("<I", REQ_PQ_MULTI) + nonce
    return struct.pack("<qqi", 0, message_id, len(body)) + body


async def probe_mtproto(
    host: str, port: int, connect: Connector = asyncio.open_connection
) -> dict[str, object]:
    """Send ``req_pq_multi`` and check that the reply is a ``resPQ`` echoing our nonce.

    A filter that lets TCP through but drops Telegram traffic fails here, not at connect time.

    Args:
        host: Telegram data-centre address.
        port: TCP port.
        connect: Connection factory, replaceable in tests.

    Returns:
        Outcome with elapsed milliseconds and, on failure, the reason.
    """
    started = time.monotonic()
    nonce = os.urandom(16)
    writer: Any = None
    try:
        async with asyncio.timeout(PROBE_TIMEOUT_SECONDS):
            reader, writer = await connect(host, port)
            writer.write(full_transport_packet(req_pq_multi(nonce, time.time())))
            await writer.drain()
            (length,) = struct.unpack("<i", await reader.readexactly(4))
            if not 12 < length < 4096:
                raise ValueError(f"unexpected packet length {length}")
            packet = await reader.readexactly(length - 4)
        payload = packet[4:-4]
        (constructor,) = struct.unpack("<I", payload[20:24])
        if constructor != RES_PQ or payload[24:40] != nonce:
            raise ValueError(f"unexpected reply constructor {constructor:#010x}")
        result: dict[str, object] = {"ok": True}
    except Exception as error:
        result = {"ok": False, "error": f"{type(error).__name__}: {error}"[:200]}
    finally:
        if writer is not None:
            writer.close()
    result["elapsed_ms"] = round((time.monotonic() - started) * 1000)
    return result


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
    result: dict[str, object] = {
        label: outcome for (label, *_), outcome in zip(TARGETS, outcomes, strict=True)
    }
    mtproto = [(label, host, port) for label, host, port, tls in TARGETS if not tls]
    handshakes = await asyncio.gather(
        *(probe_mtproto(host, port, connect) for _, host, port in mtproto)
    )
    for (label, *_), outcome in zip(mtproto, handshakes, strict=True):
        result[f"{label}_mtproto"] = outcome
    return result
