"""Device identity that every connection of the collection session presents to Telegram."""

# Telethon otherwise reports the current host's kernel release and architecture, so a session
# authorized on a workstation looked like a different device once the gateway host used it.
# Telegram's anti-abuse checks may treat such a change on one authorization key as a takeover and
# terminate the session, so the authorizing CLI and the gateway present the same identity.
CLIENT_IDENTITY: dict[str, str] = {
    "device_model": "Kryvda Gateway",
    "system_version": "Linux",
    "app_version": "1.0",
    "lang_code": "uk",
    "system_lang_code": "uk",
}
