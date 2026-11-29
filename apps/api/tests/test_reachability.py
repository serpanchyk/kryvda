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
