#!/usr/bin/env python3
"""Entrée CI — démarre le spam et l'afk vocal depuis les variables d'environnement.

Variables :
  DISCORD_TOKEN   obligatoire
  DISCORD_TOKEN_2 token du 2e compte qui reste dans le vocal (badge Streaming)
  GH_PAT          token qui relance le workflow en fin de run (optionnel)
  SPAM_CHANNEL    id du salon texte
  SPAM_MESSAGE    texte à répéter
  SPAM_DELAY      secondes entre deux envois (défaut 2)
  SPAM_COUNT      0 = infini (défaut 0)
  AFK_GUILD       id du serveur
  AFK_CHANNEL     id du salon vocal
  STREAM          1 = go live écran noir via le sidecar Node (défaut 0)
  RUNTIME_MINUTES durée avant sortie propre (défaut 340)
"""

import json
import os
import signal
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))

import afk
import spam

STREAM_DIR = BASE / "stream"
STREAM_SCRIPT = STREAM_DIR / "index.js"
VIEWER_SCRIPT = STREAM_DIR / "viewer.js"
MAX_STREAM_RESTARTS = 5
MAX_VIEWER_RESTARTS = 5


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


def start_stream(token: str, guild: str, channel: str):
    """Lance le sidecar Node qui pousse un vrai go live dans le vocal."""
    if not STREAM_SCRIPT.exists():
        print("stream: stream/index.js introuvable — ignoré", flush=True)
        return None

    proc_env = os.environ.copy()
    proc_env.update({
        "DISCORD_TOKEN": token,
        "AFK_GUILD": guild,
        "AFK_CHANNEL": channel,
    })
    try:
        return subprocess.Popen(
            ["node", str(STREAM_SCRIPT)],
            cwd=str(STREAM_DIR),
            env=proc_env,
        )
    except FileNotFoundError:
        print("stream: node introuvable — ignoré", flush=True)
        return None


def start_viewer(token: str, guild: str, channel: str, streamer_id: str = ""):
    """Lance un 2e compte qui reste dans le vocal (condition du badge Streaming)."""
    if not VIEWER_SCRIPT.exists():
        print("viewer: stream/viewer.js introuvable — ignoré", flush=True)
        return None

    proc_env = os.environ.copy()
    proc_env.update({
        "DISCORD_TOKEN_2": token,
        "AFK_GUILD": guild,
        "AFK_CHANNEL": channel,
        "STREAMER_ID": streamer_id,
    })
    try:
        return subprocess.Popen(
            ["node", str(VIEWER_SCRIPT)],
            cwd=str(STREAM_DIR),
            env=proc_env,
        )
    except FileNotFoundError:
        print("viewer: node introuvable — ignoré", flush=True)
        return None


def fetch_user_id(token: str) -> str:
    """Récupère l'id du compte principal (clé du flux pour la visionneuse)."""
    req = urllib.request.Request("https://discord.com/api/v9/users/@me")
    req.add_header("Authorization", token)
    req.add_header("User-Agent", "dsc-stream")
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.load(resp)
        return str(data.get("id") or "")
    except Exception as exc:
        print(f"viewer: id du compte principal illisible ({exc})", flush=True)
        return ""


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
    viewer_token = env("DISCORD_TOKEN_2")
    stream = env("STREAM") == "1"
    runtime = max(1.0, as_float("RUNTIME_MINUTES", 340.0))

    stop = threading.Event()

    def handle_signal(signum, frame):
        stop.set()

    signal.signal(signal.SIGTERM, handle_signal)
    signal.signal(signal.SIGINT, handle_signal)

    workers = []
    stream_proc = None
    stream_restarts = 0
    viewer_proc = None
    viewer_restarts = 0
    streamer_id = ""

    if spam_channel and spam_message:
        worker = spam.Spammer(token, spam_channel, spam_message, spam_delay, spam_count)
        worker.start()
        workers.append(("spam", worker))
        label = "infini" if spam_count == 0 else str(spam_count)
        print(f"spam: salon {spam_channel}, délai {spam_delay}s, nombre {label}", flush=True)
    else:
        print("spam: SPAM_CHANNEL ou SPAM_MESSAGE manquant — ignoré", flush=True)

    if afk_guild and afk_channel:
        if stream:
            stream_proc = start_stream(token, afk_guild, afk_channel)
            if stream_proc is not None:
                print(f"afk: go live — serveur {afk_guild}, salon {afk_channel}", flush=True)
                if viewer_token:
                    streamer_id = fetch_user_id(token)
                    viewer_proc = start_viewer(viewer_token, afk_guild, afk_channel, streamer_id)
                    if viewer_proc is not None:
                        print(f"viewer: 2e compte dans le salon {afk_channel}", flush=True)
                else:
                    print("viewer: DISCORD_TOKEN_2 absent — badge Streaming non assisté", flush=True)
        else:
            worker = afk.VoiceAfk({
                "token": token,
                "guild_id": afk_guild,
                "channel_id": afk_channel,
                "self_mute": env("AFK_MUTE", "0") == "1",
                "self_deaf": env("AFK_DEAF", "0") == "1",
                "reassert": 30.0,
            })
            worker.start()
            workers.append(("afk", worker))
            print(f"afk: serveur {afk_guild}, salon {afk_channel}", flush=True)
    else:
        print("afk: AFK_GUILD ou AFK_CHANNEL manquant — ignoré", flush=True)

    if not workers and stream_proc is None:
        print("rien à lancer — vérifie les variables du repo", flush=True)
        return 1

    deadline = time.time() + runtime * 60
    while not stop.is_set() and time.time() < deadline:
        stop.wait(30)

        if stream_proc is not None and stream_proc.poll() is not None:
            if stream_restarts < MAX_STREAM_RESTARTS:
                stream_restarts += 1
                print(f"stream: sortie {stream_proc.returncode} — relance {stream_restarts}/{MAX_STREAM_RESTARTS}", flush=True)
                stream_proc = start_stream(token, afk_guild, afk_channel)
            else:
                print("stream: relances épuisées — arrêté", flush=True)
                stream_proc = None

        if viewer_proc is not None and viewer_proc.poll() is not None:
            code = viewer_proc.returncode
            if code == 2:
                print("viewer: token révoqué — arrêté (ajoute un nouveau DISCORD_TOKEN_2)", flush=True)
                viewer_proc = None
            elif viewer_restarts < MAX_VIEWER_RESTARTS:
                viewer_restarts += 1
                print(f"viewer: sortie {code} — relance {viewer_restarts}/{MAX_VIEWER_RESTARTS}", flush=True)
                viewer_proc = start_viewer(viewer_token, afk_guild, afk_channel, streamer_id)
            else:
                print("viewer: relances épuisées — arrêté", flush=True)
                viewer_proc = None

        state = ", ".join(
            f"{name}={'on' if worker.is_alive() else 'off'}"
            for name, worker in workers
        )
        if stream_proc is not None:
            label = "on" if stream_proc.poll() is None else "off"
            state = f"{state}, stream={label}" if state else f"stream={label}"
        if viewer_proc is not None:
            label = "on" if viewer_proc.poll() is None else "off"
            state = f"{state}, viewer={label}" if state else f"viewer={label}"
        print(f"[{time.strftime('%H:%M:%S')}] {state}", flush=True)

    dispatch_next(env("GH_PAT"))

    for _, worker in workers:
        worker.stop()
    for name, worker in workers:
        worker.join(timeout=15)
        print(f"{name}: arrêté", flush=True)

    if stream_proc is not None and stream_proc.poll() is None:
        stream_proc.terminate()
        try:
            stream_proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            stream_proc.kill()
        print("stream: arrêté", flush=True)

    if viewer_proc is not None and viewer_proc.poll() is None:
        viewer_proc.terminate()
        try:
            viewer_proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            viewer_proc.kill()
        print("viewer: arrêté", flush=True)

    print("fin propre", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
