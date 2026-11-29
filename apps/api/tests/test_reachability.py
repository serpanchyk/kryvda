"""Tests for the temporary Telegram reachability probe."""

from typing import Any

from telegram_monitor_api import reachability


class Writer:
    def __init__(self) -> None:
        self.closed = False

    def close(self) -> None:
        self.closed = True


async def test_probe_reports_success_and_failure_per_target() -> None:
    calls: list[tuple[str, int, bool]] = []

    async def connect(host: str, port: int, **kwargs: Any) -> tuple[None, Writer]:
        calls.append((host, port, "ssl" in kwargs))
        if host == "149.154.167.51":
            raise ConnectionRefusedError("blocked")
        return None, Writer()

    result = await reachability.probe_telegram(connect)

    assert result["telegram_dc1"]["ok"] is True  # type: ignore[index]
    assert result["telegram_dc2"] == {
        "ok": False,
        "error": "ConnectionRefusedError: blocked",
        "elapsed_ms": result["telegram_dc2"]["elapsed_ms"],  # type: ignore[index]
    }
    assert ("api.telegram.org", 443, True) in calls
    assert ("149.154.175.53", 443, False) in calls


async def test_probe_times_out(monkeypatch: Any) -> None:
    monkeypatch.setattr(reachability, "PROBE_TIMEOUT_SECONDS", 0.01)

    async def connect(host: str, port: int, **kwargs: Any) -> tuple[None, Writer]:
        import asyncio

        await asyncio.sleep(1)
        return None, Writer()

    result = await reachability.probe_target("example", 443, False, connect)

    assert result["ok"] is False
    assert str(result["error"]).startswith("TimeoutError")


class Reader:
    def __init__(self, data: bytes) -> None:
        self.data = data

    async def readexactly(self, size: int) -> bytes:
        chunk, self.data = self.data[:size], self.data[size:]
        return chunk


class EchoWriter(Writer):
    def __init__(self) -> None:
        super().__init__()
        self.sent = b""

    def write(self, data: bytes) -> None:
        self.sent += data

    async def drain(self) -> None:
        return None


async def test_mtproto_probe_accepts_a_res_pq_echoing_the_nonce() -> None:
    import struct

    writer = EchoWriter()

    async def connect(host: str, port: int, **kwargs: Any) -> tuple[Reader, EchoWriter]:
        class LazyReader(Reader):
            async def readexactly(self, size: int) -> bytes:
                if not self.data:
                    nonce = writer.sent[8 + 20 + 4 : 8 + 20 + 4 + 16]
                    body = struct.pack("<I", reachability.RES_PQ) + nonce + b"\0" * 16
                    payload = struct.pack("<qqi", 0, 1, len(body)) + body
                    self.data = reachability.full_transport_packet(payload)
                return await super().readexactly(size)

        return LazyReader(b""), writer

    result = await reachability.probe_mtproto("dc", 443, connect)

    assert result["ok"] is True
    assert writer.closed


async def test_mtproto_probe_rejects_an_unexpected_reply() -> None:
    payload = b"\0" * 20 + b"\xff\xff\xff\xff" + b"\0" * 16
    data = reachability.full_transport_packet(payload)

    async def connect(host: str, port: int, **kwargs: Any) -> tuple[Reader, EchoWriter]:
        return Reader(data), EchoWriter()

    result = await reachability.probe_mtproto("dc", 443, connect)

    assert result["ok"] is False
    assert "unexpected reply" in str(result["error"])
