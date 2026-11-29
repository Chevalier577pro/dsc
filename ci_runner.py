#!/usr/bin/env python3
"""Entrée CI — démarre le spam et l'afk vocal depuis les variables d'environnement.

Variables :
  DISCORD_TOKEN   obligatoire
  SPAM_CHANNEL    id du salon texte
  SPAM_MESSAGE    texte à répéter
  SPAM_DELAY      secondes entre deux envois (défaut 2)
  SPAM_COUNT      0 = infini (défaut 0)
  AFK_GUILD       id du serveur
  AFK_CHANNEL     id du salon vocal
  RUNTIME_MINUTES durée avant sortie propre (défaut 55)
"""

import os
import signal
import sys
import threading
import time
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
    runtime = max(1.0, as_float("RUNTIME_MINUTES", 55.0))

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
            "self_mute": True,
            "self_deaf": True,
            "reassert": 30.0,
        })
        worker.start()
        workers.append(("afk", worker))
        print(f"afk: serveur {afk_guild}, salon {afk_channel}", flush=True)
    else:
        print("afk: AFK_GUILD ou AFK_CHANNEL manquant — ignoré", flush=True)

    if not workers:
        print("rien à lancer — vérifie les secrets du repo", flush=True)
        return 1

    deadline = time.time() + runtime * 60
    while not stop.is_set() and time.time() < deadline:
        stop.wait(30)
        state = ", ".join(
            f"{name}={'on' if worker.is_alive() else 'off'}"
            for name, worker in workers
        )
        print(f"[{time.strftime('%H:%M:%S')}] {state}", flush=True)

    for _, worker in workers:
        worker.stop()
    for name, worker in workers:
        worker.join(timeout=15)
        print(f"{name}: arrêté", flush=True)

    print("fin propre", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
