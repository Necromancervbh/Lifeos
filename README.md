# LifeOS 💛

An AI relationship and social coach that lives in Telegram. It remembers you and the people in your life, reads chat screenshots, suggests replies, and makes shareable cards and AI art.

> **You stay in control.** LifeOS suggests; you read, edit and send every message yourself. It's built to help you be honest and confident, never to manipulate anyone.

## Features

| | |
|---|---|
| 🧠 **Advisor** | Talk through any situation: crush, fight with a friend, what to do next |
| 💬 **Reply Helper** | Send a message or screenshot and get 3 replies in different tones that sound like *you* |
| 🔍 **Chat Analyzer** | Send screenshots and get an honest read on interest level, balance and next move |
| 🗂️ **Memory** | Automatically remembers facts about you and each person ("ask how her exam went") |
| 💕 **Compatibility card** | `/card Priya` gives you a shareable image card |
| 🎨 **AI art** | `/art my week as a painting`: Claude writes the prompt and Cloudflare Workers AI (Flux) paints it |

## How it works

```
Telegram ─▶ bot.py ─▶ brain.py ──▶ Claude API (chat, screenshots, memory extraction)
                │          └────▶ images.py ─▶ Cloudflare Workers AI (Flux)
                ├─▶ db.py (SQLite memory: you, people, facts, chat history)
                └─▶ cards.py (Pillow-drawn shareable cards)
```

After every reply, a small background Claude call extracts durable facts from the conversation (structured JSON output) and saves them. Those memories go into the system prompt on future messages.

## Setup

1. **Telegram bot:** message [@BotFather](https://t.me/BotFather), run `/newbot`, and copy the token.
2. **Claude API key:** [console.anthropic.com](https://console.anthropic.com).
3. **Cloudflare (optional, for `/art`):** Dashboard → *AI* → *Workers AI* → *Use REST API*. Copy your Account ID and create an API token with *Workers AI* permission.
4. **Your Telegram user ID:** message [@userinfobot](https://t.me/userinfobot). Put it in `ALLOWED_USER_IDS` so only you can use (and spend credits on) the bot.

```bash
git clone https://github.com/Necromancervbh/lifeos && cd lifeos
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env    # then fill in the values
python main.py
```

Open your bot in Telegram and send `/start`.

## Commands

```
/advisor  /reply  /analyze      switch mode
/people   /me                    see what LifeOS remembers
/forget <name>   /forgetme       delete memories
/reset                           clear recent chat (keeps memory)
/card <name>                     compatibility card
/art <idea>                      AI artwork
```

## Configuration

| Variable | Default | |
|---|---|---|
| `CLAUDE_MODEL` | `claude-opus-5-5` | Any Claude model ID |
| `CLAUDE_EFFORT` | `medium` | `low` is cheaper and faster, `high` is more thoughtful |
| `CF_IMAGE_MODEL` | `@cf/black-forest-labs/flux-1-schnell` | Any Workers AI text-to-image model |
| `DB_PATH` | `lifeos.db` | SQLite file |

## Development

```bash
pip install -r requirements-dev.txt
pytest
```

The tests mock the Claude and Cloudflare APIs, so they cost nothing to run.

## Privacy

Everything is stored in a local SQLite file you control. Chat text and screenshots are sent to the Claude API to generate replies; art prompts are sent to Cloudflare. `/forgetme` wipes everything stored about you.

## Roadmap

- [ ] Roleplay Coach: practise hard conversations with scoring
- [ ] Friendship Keeper: birthday and "haven't talked in a while" nudges
- [ ] Mood Mirror journal with weekly mood charts
- [ ] "Sound like me" style learning from your own messages
- [ ] Web dashboard
