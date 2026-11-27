# LifeOS 💛

[![tests](https://github.com/Necromancervbh/lifeos/actions/workflows/tests.yml/badge.svg)](https://github.com/Necromancervbh/lifeos/actions/workflows/tests.yml)

An AI relationship and social coach that lives in Telegram. It remembers you and the people in your life, reads chat screenshots, suggests replies, and makes shareable cards and AI art.

> **You stay in control.** LifeOS suggests; you read, edit and send every message yourself. It's built to help you be honest and confident, never to manipulate anyone.

## Features

| | |
|---|---|
| 🧠 **Advisor** | Talk through any situation: crush, fight with a friend, what to do next |
| 💬 **Reply Helper** | Send a message or screenshot and get 3 replies in different tones that sound like *you* |
| 🔍 **Chat Analyzer** | Send screenshots and get an honest read on interest level, balance and next move |
| 🎭 **Roleplay Coach** | `/practice asking Priya out`: LifeOS plays the other person, then `/done` gives you a score and feedback |
| ✍️ **Sounds like you** | `/style` + a few of your real messages teaches it your texting style |
| 🗂️ **Memory** | Automatically remembers facts, birthdays and when you last talked to people |
| 💌 **Friendship Keeper** | Daily nudges for birthdays and people you haven't talked to in a while, with a suggested message |
| 📈 **Mood Mirror** | Journal mode logs your mood, `/mood` charts it, and `/week` (plus an automatic Sunday recap) spots patterns |
| 💕 **Compatibility card** | `/card Priya` gives you a shareable image card |
| 💡 **Date planner** | `/date Priya` suggests 3 ideas based on what you both like |
| 🎁 **Gift Genius** | `/gift Priya birthday under ₹1500` gives 5 personal gift ideas |
| 🎙️ **Voice notes** | Talk instead of type (Cloudflare Whisper) |
| 🔒 **Your data** | `/export` downloads everything as JSON; `/forgetme` deletes it |
| 🎨 **AI art** | `/art`, plus art backgrounds for cards, weekly recaps and date ideas |

### Cloudflare slots (AI art + voice)

Image generation (Flux) and voice transcription (Whisper) run on **Cloudflare Workers AI**. Until `CF_ACCOUNT_ID` and `CF_API_TOKEN` are set, every feature still works and just skips those parts:

| Feature | With Cloudflare keys | Without |
|---|---|---|
| `/card` | AI art background behind the card | Gradient background |
| `/week` | Mood chart + recap + "your week as art" | Mood chart + recap |
| `/date` | Ideas with a visual of the best one | Ideas as text |
| `/art` | Generates the artwork | Explains that art is coming soon |
| 🎙️ Voice notes | Transcribed and answered | Asks you to type instead |

Add the two keys to `.env` and restart the bot. Nothing else needs to change.

## How it works

```
Telegram ─▶ bot.py ─▶ brain.py ──▶ Claude API (chat, screenshots, memory, feedback, recaps)
                │          └────▶ images.py ─▶ Cloudflare Workers AI (Flux)   [optional]
                ├─▶ db.py (SQLite: you, people, facts, journal, chat history)
                ├─▶ voice.py ─▶ Cloudflare Workers AI (Whisper)       [optional]
                ├─▶ cards.py (Pillow-drawn cards and mood charts)
                └─▶ scheduler.py (daily nudges, evening check-ins, Sunday recap)
```

After every reply, a small background Claude call extracts durable facts from the conversation (structured JSON output): facts, birthdays, and whether you talked to someone. Those memories go into the system prompt on future messages. Roleplay conversations are never mined for facts.

## Setup

1. **Telegram bot:** message [@BotFather](https://t.me/BotFather), run `/newbot`, and copy the token.
2. **Claude API key:** [console.anthropic.com](https://console.anthropic.com).
3. **Cloudflare (optional, for AI art; add it any time later):** Dashboard → *AI* → *Workers AI* → *Use REST API*. Copy your Account ID and create an API token with *Workers AI* permission.
4. **Your Telegram user ID:** message [@userinfobot](https://t.me/userinfobot). Put it in `ALLOWED_USER_IDS` so only you can use (and spend credits on) the bot.

```bash
git clone https://github.com/Necromancervbh/lifeos && cd lifeos
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env    # then fill in the values
python main.py
```

Open your bot in Telegram and send `/start`.

**Run it 24/7:** see [DEPLOY.md](DEPLOY.md) for Railway, Fly.io or Docker on any server.

## Commands

```
/advisor  /reply  /analyze  /journal [entry]   switch mode
/practice <scenario>   /done                    roleplay practice + feedback
/people   /me                                    see what LifeOS remembers
/style <your messages>                           learn your texting style
/birthday <name> <DD-MM>   /talked <name>        Friendship Keeper
/nudges on|off   /checkin on|off                 reminders and evening check-ins
/mood   /week                                    Mood Mirror chart and recap
/card <name>   /date <name>   /art <idea>        fun stuff
/gift <name> [occasion, budget]                  gift ideas
/export   /forget <name>   /forgetme   /reset    privacy
```

## Configuration

| Variable | Default | |
|---|---|---|
| `CLAUDE_MODEL` | `claude-opus-5-5` | Any Claude model ID |
| `CLAUDE_EFFORT` | `medium` | `low` is cheaper and faster, `high` is more thoughtful |
| `CF_IMAGE_MODEL` | `@cf/black-forest-labs/flux-1-schnell` | Any Workers AI text-to-image model |
| `DB_PATH` | `lifeos.db` | SQLite file |
| `TIMEZONE` | `Asia/Kolkata` | Used for reminders and journal dates |
| `NUDGE_HOUR` / `CHECKIN_HOUR` | `11` / `21` | When daily nudges and check-ins go out |
| `NUDGE_AFTER_DAYS` | `14` | Days of silence before a keep-in-touch nudge |
| `DAILY_LIMIT` | `150` | Max Claude-powered actions per user per day (`0` = unlimited) |
| `CF_STT_MODEL` | `@cf/openai/whisper-large-v3-turbo` | Workers AI speech-to-text model |

## Development

```bash
pip install -r requirements-dev.txt
pytest
```

The tests mock the Claude and Cloudflare APIs, so they cost nothing to run.

## Privacy

Everything (memories, journal, chat) is stored in a local SQLite file you control. Chat text and screenshots are sent to the Claude API to generate replies; art prompts are sent to Cloudflare. `/forgetme` wipes everything stored about you, including your journal.

## Roadmap

- [ ] Web dashboard for memories and mood history
- [ ] Voice replies (LifeOS talks back)
- [ ] Group-chat summarizer
