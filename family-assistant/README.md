# Family Assistant

A voice/chat hub for your home, powered by OpenRouter, meant to run on a Raspberry Pi
and be used from any phone or laptop on your WiFi. Talk to it, ask it questions, set
shared kitchen timers — no app installs needed, just a browser.

Everyone on your WiFi gets the plain chat page. Only you get into **Settings**
(`/admin`), which is locked behind a password you set the first time you run it.

## 1. Install

On the Pi (Raspberry Pi OS, Python 3.9+):

```bash
cd family-assistant
pip install -r requirements.txt --break-system-packages
```

## 2. Get a free OpenRouter API key

Sign up at **https://openrouter.ai/keys** (no credit card needed) and copy your key.
You'll paste it in during setup, or later from Settings — either works.

## 3. Run it

```bash
python3 app.py
```

The first time, it'll ask you in the terminal to:
- set an **admin password** (this is the "special password only you know" that
  guards `/admin`)
- optionally paste your OpenRouter API key (or skip and add it later from Settings)

After that it prints something like:

```
Family chat:  http://192.168.1.42:5000
Settings:     http://192.168.1.42:5000/admin
```

Open the first link on any device on the same WiFi — that's the family hub.
Open the second link yourself to configure it.

## About the default model

Free model availability on OpenRouter rotates fairly often — providers add and
remove `:free` models without much notice. So by default this uses
`openrouter/free`, OpenRouter's own auto-router, which picks whichever free model
is currently available rather than a single ID that might disappear. If you'd
rather pin a specific model (e.g. for a particular personality or capability),
go to Settings → OpenRouter → Model → Custom, and check
**openrouter.ai/models** (filter by Price: Free) for what's currently live.

Free models are rate-limited (roughly 20 requests/minute, and a daily cap that's
higher once you've ever added $10 in credits) — plenty for normal family chatting,
but heavy simultaneous use could occasionally hit a limit.

## Features

- **Chat**, typed or spoken (tap the dial to talk — voice input uses your
  browser's built-in speech recognition, best supported in Chrome/Chromium;
  typing always works everywhere).
- **Replies read aloud**, optional, toggle on the page.
- **Shared timers** — anyone can set one from any device; everyone sees it count
  down and hears a beep when it's done.
- **Settings panel** (`/admin`) — password protected. Change the assistant's name,
  personality/system prompt, OpenRouter API key, model, and the admin password
  itself.

## Running it on boot (optional)

So it survives reboots without you needing to SSH in and re-run it, create
`/etc/systemd/system/family-assistant.service`:

```ini
[Unit]
Description=Family Assistant
After=network.target

[Service]
Type=simple
User=pi
WorkingDirectory=/home/pi/family-assistant
ExecStart=/usr/bin/python3 /home/pi/family-assistant/app.py
Restart=on-failure

[Install]
WantedBy=multi-user.target
```

Then:

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now family-assistant
```

Note: the first-run password/key prompts happen in the terminal, so run
`python3 app.py` manually once first to complete setup — *then* switch it over to
the systemd service.

## Security notes

- The admin password only protects the **Settings** page — the chat page itself
  is open to anyone on your network, by design (that's the point, for the family).
- This is built for trusted home-network use. Don't port-forward it to the public
  internet; if you want remote access, put it behind a VPN (e.g. Tailscale) instead.
- Your OpenRouter API key is stored in plain text in `config.json` next to `app.py`.
  Keep that file private (it already isn't committed anywhere).
