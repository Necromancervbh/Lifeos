# Running LifeOS 24/7

Reminders, check-ins and the Sunday recap only fire while the bot is running, so host it somewhere that stays on. LifeOS uses long polling, so it needs **no public URL or domain**. Just keep **one** copy running: two copies with the same bot token fight over messages.

The SQLite database must live on **persistent storage**, or LifeOS forgets everything on each redeploy. Every option below mounts a volume at `/data`.

## Option 1: Railway (easiest)

1. Go to [railway.app](https://railway.app) → **New Project** → **Deploy from GitHub repo** → pick `lifeos`. It detects the `Dockerfile`.
2. **Variables**: add everything from `.env.example` (at least `TELEGRAM_BOT_TOKEN`, `ANTHROPIC_API_KEY`, `ALLOWED_USER_IDS`).
3. Right-click the service → **Attach volume** → mount path `/data`.
4. Deploy. Check the logs for `Application started`.

## Option 2: Fly.io

```bash
fly launch --no-deploy            # accept the Dockerfile; say no to databases
fly volumes create lifeos_data --size 1
```
Add this to the generated `fly.toml`:
```toml
[mounts]
  source = "lifeos_data"
  destination = "/data"
```
Then:
```bash
fly secrets set TELEGRAM_BOT_TOKEN=... ANTHROPIC_API_KEY=... ALLOWED_USER_IDS=...
fly scale count 1
fly deploy
```
Remove any `[http_service]` section: the bot doesn't serve HTTP.

## Option 3: Any VPS or old laptop (Docker)

```bash
git clone https://github.com/Necromancervbh/lifeos && cd lifeos
cp .env.example .env              # fill it in
docker compose up -d --build
docker compose logs -f
```
`restart: unless-stopped` brings it back after reboots. Update with `git pull && docker compose up -d --build`.

## Adding Cloudflare later

Add `CF_ACCOUNT_ID` and `CF_API_TOKEN` to your host's variables and restart. AI art (cards, weekly recap, date ideas, `/art`) and voice notes switch on with no code changes.

## Backups

Your memories live in a single file, `/data/lifeos.db`. Copy it out now and then, e.g. with Docker:
```bash
docker compose cp lifeos:/data/lifeos.db ./lifeos-backup.db
```
Users can also download their own data any time with `/export`.
