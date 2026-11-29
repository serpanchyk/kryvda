# Deploy the Telegram gateway to Vercel

The department server cannot reach Telegram. `apps/telegram-gateway` holds the Telegram session
and runs on Vercel's free Hobby plan; the department scraper calls it over HTTPS once an hour.
The gateway has no database and no state. See [the server guide](../../DEPLOY.md) for the other
half of the deployment.

## 1. Telegram credentials

1. Use a dedicated Telegram account, not a personal one. It must be a member of every private
   monitored channel.
2. Create an application at <https://my.telegram.org> and note `api_id` and `api_hash`.
3. Put `TELEGRAM_API_ID`, `TELEGRAM_API_HASH`, and `TELEGRAM_PHONE_NUMBER` in the ignored root
   `.env` and run once:

   ```bash
   uv run telegram-monitor-authorize
   ```

   If Telegram does not deliver the code, run `uv run telegram-monitor-authorize --qr` instead and
   scan the QR code in the official app signed in to this account (Settings → Devices → Link
   Desktop Device). Copy the printed `TELEGRAM_SESSION_STRING` value. From now on this session belongs to Vercel
   only: Telegram revokes a session (`AUTH_KEY_DUPLICATED`) used from two places at once. Local
   development must use a different session.
4. Generate the shared gateway token: `openssl rand -hex 32`.

## 2. Vercel project

1. In Vercel, **Add New → Project** and import this Git repository.
2. Set **Root Directory** to `apps/telegram-gateway`. Vercel detects FastAPI from `pyproject.toml`
   and loads `app` from `app.py`. Python 3.12, region `fra1`, and the 300-second limit come from
   `.python-version` and `vercel.json`.
3. Under **Environment Variables**, add these for the **Production** environment only:

   | Name | Value |
   | --- | --- |
   | `TELEGRAM_API_ID` | from my.telegram.org |
   | `TELEGRAM_API_HASH` | from my.telegram.org |
   | `TELEGRAM_SESSION_STRING` | from `telegram-monitor-authorize` |
   | `TELEGRAM_GATEWAY_TOKEN` | the generated token |
   | `TELEGRAM_ALERT_BOT_TOKEN` | optional: bot token from @BotFather |
   | `TELEGRAM_ALERT_CHAT_ID` | optional: your user ID, the chat that receives the alert |

   Production-only is essential: preview deployments must not receive the session, or a preview
   could use it concurrently. Previews therefore fail at startup, which is expected.
4. Deploy. Pushes to the production branch redeploy the gateway only when
   `apps/telegram-gateway` or `uv.lock` changed (`ignoreCommand` in `vercel.json`).
   A manual **Redeploy** of the deployed commit is built anyway, so a changed environment
   variable reaches a new deployment; before 2026-11-29 such a redeploy was cancelled.

Keep Vercel **Deployment Protection** off for the production domain (the Hobby default): the
scraper authenticates with the gateway token, and Vercel's login wall would answer it with 401.

Both alert variables enable a message from that bot as soon as Telegram rejects the session (any
503 below); it repeats at most once per 30 minutes, so in practice once per hourly run, until the
session is replaced. Create the bot in @BotFather, send it any message from your own account, and
read your user ID as `message.from.id` in
`https://api.telegram.org/bot<bot-token>/getUpdates`. The bot is a separate Bot API identity and
keeps working when the collection session is lost.

## 3. Verify

```bash
curl https://<project>.vercel.app/health
curl -X POST https://<project>.vercel.app/v1/channels/fetch \
  -H "Authorization: Bearer <token>" -H "Content-Type: application/json" \
  -d '{"channel": {"configured_reference": "insiderUKR", "access_kind": "public"},
       "include_avatar": false}'
```

The second call returns the channel identity and `head_message_id`. Then give the department
administrator `TELEGRAM_GATEWAY_URL=https://<project>.vercel.app` and the token through a private
channel.

## Operations

- **Revoked session** (scraper reports `returned 503`; every UI page shows «Нові дописи не
  надходять з …» once no channel has been polled for three hours): the 503 detail names
  Telegram's code. `AUTH_KEY_UNREGISTERED` or `SESSION_REVOKED`: the session was terminated
  (from *Settings → Devices*, by a new login that ended other sessions, or by Telegram); generate
  a new session, replace `TELEGRAM_SESSION_STRING` in Vercel, and redeploy, because environment
  changes apply only to new deployments. `AUTH_KEY_DUPLICATED`: the same, and make sure nothing
  else uses the new string. `USER_DEACTIVATED_BAN`: the account is banned and a new session will
  not help. The scraper's live cursor pages through every post missed during the outage.
- **Rotating the token**: change `TELEGRAM_GATEWAY_TOKEN` in Vercel, redeploy, then update the
  department `.env` and run `docker compose up -d`.
- **Logs**: Vercel project → *Logs*. Each fetch logs the channel, page sizes, and duration.
- **Build cannot resolve the uv workspace**: the gateway has no workspace dependencies, so in
  *Settings → Build and Deployment* disable *Include files outside the root directory*; Vercel then
  installs from `apps/telegram-gateway/pyproject.toml` alone.

- **Device identity**: the authorizing CLI and the gateway present the same fixed device model,
  system version, and app version (`identity.py`). Telethon otherwise reports each host's own
  kernel, so a session created on a workstation looked like a different device on Vercel, which
  Telegram's anti-abuse checks may treat as a takeover. Sessions created before 2026-11-19 carry
  the old identity; replace them rather than reuse them.

## Limits that shape the design

- Vercel Hobby: 300-second function duration, 4.5 MB response, dynamic outbound IPs, personal and
  non-commercial use. A request returns at most 500 posts per direction (200 by default).
- Each request opens and closes its own Telegram connection, and an instance serves one request
  at a time; the scraper also calls the gateway strictly sequentially.
- Telegram flood waits up to 20 seconds are slept through; longer ones return HTTP 429 and the
  scraper stops that collection run.
