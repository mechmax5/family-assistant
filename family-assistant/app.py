#!/usr/bin/env python3
"""
Family Assistant — a voice/chat hub for your home, powered by OpenRouter.

Run it with:  python3 app.py
Then open the printed URL from any phone/laptop on the same WiFi.

Settings (API key, model, assistant name, admin password) live behind a
password-protected panel at /admin — only whoever set that password can
change them.
"""
import os
import json
import time
import socket
import secrets
import getpass
import threading
import itertools

import requests
from flask import Flask, request, jsonify, session, redirect, url_for, render_template, Response
from werkzeug.security import generate_password_hash, check_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"

DEFAULT_SYSTEM_PROMPT = (
    "You are {assistant_name}, a warm and helpful voice assistant living on a "
    "shared home hub for {family_name}. You're talked to by people of all ages, "
    "including kids, so keep language simple, friendly, and age-appropriate. "
    "Keep answers concise and conversational since they're often read aloud. "
    "You can help with homework, trivia, recipes, general knowledge, quick "
    "calculations, and everyday questions. You cannot set timers yourself — "
    "if asked, tell them to use the Timers panel on the page."
)

config_lock = threading.Lock()
timers = {}
timer_lock = threading.Lock()
timer_ids = itertools.count(1)


# ---------------------------------------------------------------------------
# Config helpers
# ---------------------------------------------------------------------------

def load_config():
    with config_lock:
        if not os.path.exists(CONFIG_PATH):
            return {}
        with open(CONFIG_PATH, "r") as f:
            return json.load(f)


def save_config(cfg):
    with config_lock:
        tmp_path = CONFIG_PATH + ".tmp"
        with open(tmp_path, "w") as f:
            json.dump(cfg, f, indent=2)
        os.replace(tmp_path, CONFIG_PATH)


def build_system_prompt(cfg):
    custom = (cfg.get("system_prompt") or "").strip()
    if custom:
        return custom
    return DEFAULT_SYSTEM_PROMPT.format(
        assistant_name=cfg.get("assistant_name", "Nova"),
        family_name=cfg.get("family_name") or "the family",
    )


def get_local_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"
    finally:
        s.close()


def sse(obj):
    return f"data: {json.dumps(obj)}\n\n"


# ---------------------------------------------------------------------------
# First-run setup (runs once, in the terminal)
# ---------------------------------------------------------------------------

def first_run_setup():
    cfg = load_config()
    changed = False

    if "secret_key" not in cfg:
        cfg["secret_key"] = secrets.token_hex(32)
        changed = True

    if "admin_password_hash" not in cfg:
        print("\n=== First-time setup ===")
        print("Set a password for the Settings panel. Only share this with yourself —")
        print("anyone with it can change the API key, model, and assistant behavior.\n")
        while True:
            pw = getpass.getpass("Admin password: ")
            pw2 = getpass.getpass("Confirm password: ")
            if pw != pw2:
                print("Those didn't match — try again.\n")
                continue
            if len(pw) < 6:
                print("Please use at least 6 characters.\n")
                continue
            break
        cfg["admin_password_hash"] = generate_password_hash(pw)
        changed = True
        print("Password set.\n")

    if "openrouter_api_key" not in cfg:
        print("Optional: paste an OpenRouter API key now, or press Enter to skip")
        print("and add it later from the Settings page instead.")
        print("Get a free key at https://openrouter.ai/keys\n")
        key = input("OpenRouter API key: ").strip()
        cfg["openrouter_api_key"] = key
        changed = True

    cfg.setdefault("model", "openrouter/free")
    cfg.setdefault("assistant_name", "Nova")
    cfg.setdefault("family_name", "")
    cfg.setdefault("system_prompt", "")
    cfg.setdefault("tts_enabled_default", True)

    if changed:
        save_config(cfg)
    return cfg


# ---------------------------------------------------------------------------
# Flask app
# ---------------------------------------------------------------------------

app = Flask(__name__)
_startup_cfg = load_config()
app.secret_key = _startup_cfg.get("secret_key") or secrets.token_hex(32)
app.permanent_session_lifetime = __import__("datetime").timedelta(days=30)


def is_admin():
    return session.get("is_admin") is True


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/status")
def api_status():
    cfg = load_config()
    return jsonify({
        "assistant_name": cfg.get("assistant_name", "Nova"),
        "has_key": bool(cfg.get("openrouter_api_key")),
        "tts_default": cfg.get("tts_enabled_default", True),
    })


@app.route("/api/chat", methods=["POST"])
def api_chat():
    data = request.get_json(force=True, silent=True) or {}
    user_message = (data.get("message") or "").strip()
    history = data.get("history") or []

    def generate():
        if not user_message:
            yield sse({"error": "Say something first!"})
            return

        cfg = load_config()
        api_key = cfg.get("openrouter_api_key")
        if not api_key:
            yield sse({"error": "no_api_key"})
            return

        messages = [{"role": "system", "content": build_system_prompt(cfg)}]
        for m in history[-12:]:
            role = m.get("role")
            content = m.get("content")
            if role in ("user", "assistant") and content:
                messages.append({"role": role, "content": content})
        messages.append({"role": "user", "content": user_message})

        try:
            with requests.post(
                OPENROUTER_URL,
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                    "HTTP-Referer": "https://family-assistant.local",
                    "X-Title": "Family Assistant",
                },
                json={
                    "model": cfg.get("model", "openrouter/free"),
                    "messages": messages,
                    "stream": True,
                },
                stream=True,
                timeout=60,
            ) as r:
                if r.status_code != 200:
                    detail = r.text[:200]
                    yield sse({"error": f"OpenRouter returned an error ({r.status_code}). "
                                         f"Check the API key/model in Settings. Details: {detail}"})
                    return
                for line in r.iter_lines(decode_unicode=True):
                    if not line or not line.startswith("data: "):
                        continue
                    payload = line[6:]
                    if payload.strip() == "[DONE]":
                        break
                    yield f"data: {payload}\n\n"
        except requests.exceptions.RequestException as e:
            yield sse({"error": f"Couldn't reach OpenRouter: {e}"})

    return Response(generate(), mimetype="text/event-stream")


# --- Timers ----------------------------------------------------------------

@app.route("/api/timers", methods=["GET"])
def get_timers():
    now = time.time()
    out = []
    with timer_lock:
        for tid, t in timers.items():
            remaining = max(0, round(t["end_time"] - now))
            out.append({
                "id": tid,
                "label": t["label"],
                "remaining": remaining,
                "total": t["total"],
            })
    out.sort(key=lambda t: t["remaining"])
    return jsonify(out)


@app.route("/api/timers", methods=["POST"])
def add_timer():
    data = request.get_json(force=True, silent=True) or {}
    label = (data.get("label") or "Timer").strip()[:60] or "Timer"
    try:
        seconds = int(data.get("seconds") or 0)
    except (TypeError, ValueError):
        seconds = 0
    if seconds <= 0 or seconds > 6 * 3600:
        return jsonify({"error": "Enter a duration between 1 second and 6 hours."}), 400
    with timer_lock:
        tid = str(next(timer_ids))
        timers[tid] = {"label": label, "end_time": time.time() + seconds, "total": seconds}
    return jsonify({"id": tid})


@app.route("/api/timers/<tid>", methods=["DELETE"])
def delete_timer(tid):
    with timer_lock:
        timers.pop(tid, None)
    return "", 204


# --- Admin / settings --------------------------------------------------------

MODEL_CHOICES = [
    ("openrouter/free", "Auto (recommended) — routes to whichever free model is available"),
    ("meta-llama/llama-3.3-70b-instruct:free", "Llama 3.3 70B — stable, general-purpose"),
    ("custom", "Custom model ID..."),
]


@app.route("/admin", methods=["GET"])
def admin():
    cfg = load_config()
    if not is_admin():
        return render_template("login.html")
    known_models = {v for v, _ in MODEL_CHOICES}
    current_model = cfg.get("model", "openrouter/free")
    is_custom = current_model not in known_models
    return render_template(
        "admin.html",
        cfg=cfg,
        has_key=bool(cfg.get("openrouter_api_key")),
        model_choices=MODEL_CHOICES,
        is_custom_model=is_custom,
        custom_model_value=current_model if is_custom else "",
        message=request.args.get("message"),
        error=request.args.get("error"),
    )


@app.route("/admin/login", methods=["POST"])
def admin_login():
    cfg = load_config()
    pw = request.form.get("password", "")
    if cfg.get("admin_password_hash") and check_password_hash(cfg["admin_password_hash"], pw):
        session.permanent = True
        session["is_admin"] = True
        return redirect(url_for("admin"))
    return render_template("login.html", error="Incorrect password.")


@app.route("/admin/logout", methods=["POST"])
def admin_logout():
    session.pop("is_admin", None)
    return redirect(url_for("index"))


@app.route("/admin/save", methods=["POST"])
def admin_save():
    if not is_admin():
        return redirect(url_for("admin"))

    cfg = load_config()
    cfg["assistant_name"] = (request.form.get("assistant_name") or "Nova").strip()[:40] or "Nova"
    cfg["family_name"] = (request.form.get("family_name") or "").strip()[:40]

    model = (request.form.get("model") or "").strip()
    custom_model = (request.form.get("custom_model") or "").strip()
    if model == "custom" and custom_model:
        cfg["model"] = custom_model
    elif model:
        cfg["model"] = model

    system_prompt = (request.form.get("system_prompt") or "").strip()
    cfg["system_prompt"] = system_prompt  # empty string means "use default"

    new_key = (request.form.get("openrouter_api_key") or "").strip()
    if new_key:
        cfg["openrouter_api_key"] = new_key

    cfg["tts_enabled_default"] = request.form.get("tts_enabled_default") == "on"

    error = None
    message = "Settings saved."

    current_pw = request.form.get("current_password", "")
    new_pw = request.form.get("new_password", "")
    confirm_pw = request.form.get("confirm_password", "")
    if new_pw or confirm_pw or current_pw:
        if not check_password_hash(cfg.get("admin_password_hash", ""), current_pw):
            error = "Current password was incorrect — password NOT changed. Other settings were saved."
        elif new_pw != confirm_pw:
            error = "New passwords didn't match — password NOT changed. Other settings were saved."
        elif len(new_pw) < 6:
            error = "New password must be at least 6 characters — password NOT changed. Other settings were saved."
        else:
            cfg["admin_password_hash"] = generate_password_hash(new_pw)
            message = "Settings and password saved."

    save_config(cfg)
    return redirect(url_for("admin", message=None if error else message, error=error))


if __name__ == "__main__":
    startup_cfg = first_run_setup()
    app.secret_key = startup_cfg["secret_key"]
    ip = get_local_ip()
    name = startup_cfg.get("assistant_name", "Nova")
    print("\n" + "=" * 56)
    print(f"  {name} is up!")
    print("=" * 56)
    print(f"  Family chat:  http://{ip}:5000")
    print(f"  Settings:     http://{ip}:5000/admin")
    print("=" * 56 + "\n")
    app.run(host="0.0.0.0", port=5000, threaded=True)
