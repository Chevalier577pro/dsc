#!/usr/bin/env python3
"""Entrée CI — démarre le spam et l'afk vocal depuis les variables d'environnement.

Variables :
  DISCORD_TOKEN   obligatoire
  GH_PAT          token qui relance le workflow en fin de run (optionnel)
  SPAM_CHANNEL    id du salon texte
  SPAM_MESSAGE    texte à répéter
  SPAM_DELAY      secondes entre deux envois (défaut 2)
  SPAM_COUNT      0 = infini (défaut 0)
  AFK_GUILD       id du serveur
  AFK_CHANNEL     id du salon vocal
  STREAM          1 = état live + self_stream (défaut 0)
  STREAM_NAME     nom affiché du stream (défaut Black Screen)
  STREAM_URL      url de l'activité streaming (défaut twitch)
  RUNTIME_MINUTES durée avant sortie propre (défaut 340)
"""

import json
import os
import signal
import sys
import threading
import time
import urllib.request
from pathlib import Path

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))

import afk
import spam


def env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


def as_float(name: str, default: float) -> float:
    try:
        return float(env(name) or default)
    except ValueError:
        return default


def as_int(name: str, default: int) -> int:
    try:
        return int(env(name) or default)
    except ValueError:
        return default


def dispatch_next(token: str) -> None:
    """Relance le workflow avant de sortir, pour ne pas dépendre du cron."""
    repo = env("GITHUB_REPOSITORY")
    ref = env("GITHUB_REF_NAME", "main")
    if not token or not repo:
        print("relance: GH_PAT ou repo absent — le cron prendra le relais", flush=True)
        return

    body = json.dumps({"ref": ref}).encode()
    req = urllib.request.Request(
        f"https://api.github.com/repos/{repo}/actions/workflows/keepalive.yml/dispatches",
        data=body,
        method="POST",
    )
    req.add_header("Authorization", "token " + token)
    req.add_header("Accept", "application/vnd.github+json")
    req.add_header("User-Agent", "dsc-keepalive")
    req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            print(f"relance: dispatch {resp.status}", flush=True)
    except Exception as exc:
        print(f"relance: échec {exc}", flush=True)


def main() -> int:
    token = env("DISCORD_TOKEN")
    if not token:
        print("DISCORD_TOKEN manquant", flush=True)
        return 1

    spam_channel = env("SPAM_CHANNEL")
    spam_message = env("SPAM_MESSAGE")
    spam_delay = max(1.0, as_float("SPAM_DELAY", 2.0))
    spam_count = max(0, as_int("SPAM_COUNT", 0))

    afk_guild = env("AFK_GUILD")
    afk_channel = env("AFK_CHANNEL")
    stream = env("STREAM") == "1"
    runtime = max(1.0, as_float("RUNTIME_MINUTES", 340.0))

    stop = threading.Event()

    def handle_signal(signum, frame):
        stop.set()

    signal.signal(signal.SIGTERM, handle_signal)
    signal.signal(signal.SIGINT, handle_signal)

    workers = []

    if spam_channel and spam_message:
        worker = spam.Spammer(token, spam_channel, spam_message, spam_delay, spam_count)
        worker.start()
        workers.append(("spam", worker))
        label = "infini" if spam_count == 0 else str(spam_count)
        print(f"spam: salon {spam_channel}, délai {spam_delay}s, nombre {label}", flush=True)
    else:
        print("spam: SPAM_CHANNEL ou SPAM_MESSAGE manquant — ignoré", flush=True)

    if afk_guild and afk_channel:
        worker = afk.VoiceAfk({
            "token": token,
            "guild_id": afk_guild,
            "channel_id": afk_channel,
            "self_mute": env("AFK_MUTE", "0") == "1",
            "self_deaf": env("AFK_DEAF", "0") == "1",
            "stream": stream,
            "stream_name": env("STREAM_NAME") or afk.DEFAULT_STREAM_NAME,
            "stream_url": env("STREAM_URL") or afk.DEFAULT_STREAM_URL,
            "reassert": 30.0,
        })
        worker.start()
        workers.append(("afk", worker))
        print(f"afk: serveur {afk_guild}, salon {afk_channel}, stream {'on' if stream else 'off'}", flush=True)
    else:
        print("afk: AFK_GUILD ou AFK_CHANNEL manquant — ignoré", flush=True)

    if not workers:
        print("rien à lancer — vérifie les variables du repo", flush=True)
        return 1

    deadline = time.time() + runtime * 60
    while not stop.is_set() and time.time() < deadline:
        stop.wait(30)
        state = ", ".join(
            f"{name}={'on' if worker.is_alive() else 'off'}"
            for name, worker in workers
        )
        print(f"[{time.strftime('%H:%M:%S')}] {state}", flush=True)

    dispatch_next(env("GH_PAT"))

    for _, worker in workers:
        worker.stop()
    for name, worker in workers:
        worker.join(timeout=15)
        print(f"{name}: arrêté", flush=True)

    print("fin propre", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
