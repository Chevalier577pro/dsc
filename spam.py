#!/usr/bin/env python3
"""Menu-driven Discord channel repeater.

Settings live in spam_config.json next to this file.
Python 3.8+, standard library only.
"""

import json
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

API = "https://discord.com/api/v9"
CONFIG_PATH = Path(__file__).resolve().with_name("spam_config.json")
MAX_MESSAGE = 2000


def load_config() -> dict:
    if CONFIG_PATH.exists():
        try:
            data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            return {
                "token": str(data.get("token", "")),
                "channel": str(data.get("channel", "")),
                "message": str(data.get("message", "")),
                "delay": float(data.get("delay", 1.0)),
                "count": int(data.get("count", 0)),
            }
        except (json.JSONDecodeError, OSError, ValueError):
            pass
    return {"token": "", "channel": "", "message": "", "delay": 1.0, "count": 0}


def save_config(cfg: dict) -> None:
    CONFIG_PATH.write_text(json.dumps(cfg, indent=2), encoding="utf-8")


def parse_channel(raw: str) -> str:
    raw = raw.strip()
    if "/channels/" in raw:
        raw = raw.rsplit("/", 1)[-1]
    return "".join(ch for ch in raw if ch.isdigit())


def api_call(token: str, method: str, path: str, payload=None):
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(API + path, data=data, method=method)
    req.add_header("Authorization", token)
    req.add_header("Content-Type", "application/json")
    req.add_header("User-Agent", "Mozilla/5.0 (Windows NT 10.0; Win64; x64)")
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            body = resp.read()
            return resp.status, (json.loads(body) if body else None)
    except urllib.error.HTTPError as exc:
        body = exc.read()
        try:
            parsed = json.loads(body) if body else None
        except json.JSONDecodeError:
            parsed = None
        return exc.code, parsed
    except (urllib.error.URLError, TimeoutError) as exc:
        return 0, {"error": str(exc)}


class Spammer(threading.Thread):
    def __init__(self, token: str, channel: str, message: str,
                 delay: float, count: int):
        super().__init__(daemon=True)
        self.token = token
        self.channel = channel
        self.message = message
        self.delay = delay
        self.count = count
        self.stop_event = threading.Event()
        self.sent = 0
        self.failed = 0

    def run(self) -> None:
        while not self.stop_event.is_set():
            if self.count and self.sent >= self.count:
                print(f"\n[=] terminé — {self.sent} envoyés, {self.failed} échecs")
                return

            status, body = api_call(
                self.token, "POST",
                f"/channels/{self.channel}/messages",
                {"content": self.message},
            )
            stamp = time.strftime("%H:%M:%S")

            if status in (200, 201):
                self.sent += 1
                print(f"[{stamp}] envoyé #{self.sent}")
            elif status == 429:
                retry = float((body or {}).get("retry_after", 5.0))
                print(f"[{stamp}] rate limited — pause {retry:.1f}s")
                self.stop_event.wait(retry + 0.25)
                continue
            elif status in (401, 403):
                print(f"[{stamp}] HTTP {status} — token refusé ou pas la permission")
                return
            elif status == 0:
                self.failed += 1
                err = (body or {}).get("error", "inconnu")
                print(f"[{stamp}] erreur réseau: {err}")
                self.stop_event.wait(3)
                continue
            else:
                self.failed += 1
                detail = (body or {}).get("message", "inconnu")
                print(f"[{stamp}] HTTP {status}: {detail}")
                if status >= 500:
                    self.stop_event.wait(3)
                    continue
                return

            self.stop_event.wait(self.delay)

    def stop(self) -> None:
        self.stop_event.set()


def masked(token: str) -> str:
    if not token:
        return "manquant"
    return token[:10] + "…"


def read_message() -> str:
    print(r"message sur une ligne (tape \n pour un retour à la ligne, vide = annuler):")
    line = input("msg> ")
    if not line.strip():
        return ""
    return line.replace("\\n", "\n")


def show_menu(cfg: dict, running: bool) -> None:
    state = "EN COURS" if running else "au repos"
    print()
    print(f"--- discord repeater [{state}] ---")
    print(f"  1  token     {masked(cfg['token'])}")
    print(f"  2  salon     {cfg['channel'] or 'manquant'}")
    preview = cfg["message"].replace("\n", "\\n")
    print(f"  3  message   {preview[:40] + '…' if len(preview) > 40 else preview or 'manquant'}")
    print(f"  4  délai     {cfg['delay']}s")
    print(f"  5  nombre    {'infini' if cfg['count'] == 0 else cfg['count']}")
    print("  6  démarrer")
    print("  7  arrêter")
    print("  8  quitter")


def main() -> int:
    cfg = load_config()
    worker = None
    print("discord repeater — config:", CONFIG_PATH)

    while True:
        running = worker is not None and worker.is_alive()
        show_menu(cfg, running)
        try:
            choice = input("> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break

        if choice == "1":
            raw = input("token: ").strip()
            if raw:
                status, body = api_call(raw, "GET", "/users/@me")
                if status == 200 and body:
                    print(f"ok — connecté en {body.get('username')}#{body.get('discriminator', '0')}")
                    cfg["token"] = raw
                    save_config(cfg)
                else:
                    print(f"token refusé (HTTP {status})")
        elif choice == "2":
            raw = input("id ou lien du salon: ").strip()
            channel = parse_channel(raw)
            if channel:
                cfg["channel"] = channel
                save_config(cfg)
                print(f"salon réglé sur {channel}")
            else:
                print("aucun chiffre là-dedans")
        elif choice == "3":
            text = read_message()
            if not text.strip():
                print("annulé — rien d'enregistré")
            elif len(text) > MAX_MESSAGE:
                print(f"trop long — {len(text)} caractères, discord plafonne à {MAX_MESSAGE}")
            else:
                cfg["message"] = text
                save_config(cfg)
                print(f"message enregistré ({len(text)} caractères):")
                print("  " + text.replace("\n", "\n  "))
        elif choice == "4":
            raw = input(f"délai en secondes [{cfg['delay']}]: ").strip()
            if raw:
                try:
                    value = float(raw)
                    if value < 0:
                        raise ValueError
                    cfg["delay"] = value
                    save_config(cfg)
                except ValueError:
                    print("il faut un nombre >= 0")
        elif choice == "5":
            raw = input(f"nombre, 0 = infini [{cfg['count']}]: ").strip()
            if raw:
                try:
                    cfg["count"] = max(0, int(raw))
                    save_config(cfg)
                except ValueError:
                    print("il faut un nombre entier")
        elif choice == "6":
            if running:
                print("déjà en cours — arrête d'abord")
                continue
            if not (cfg["token"] and cfg["channel"] and cfg["message"]):
                print("token, salon et message doivent être réglés")
                continue
            status, me = api_call(cfg["token"], "GET", "/users/@me")
            if status != 200:
                print(f"vérification du token échouée (HTTP {status})")
                continue
            worker = Spammer(cfg["token"], cfg["channel"], cfg["message"],
                             cfg["delay"], cfg["count"])
            worker.start()
            print(f"lancé en {me.get('username')} — menu 7 pour arrêter")
        elif choice == "7":
            if running:
                worker.stop()
                worker.join(timeout=30)
                print(f"arrêté — {worker.sent} envoyés, {worker.failed} échecs")
            else:
                print("rien en cours")
        elif choice == "8":
            if running:
                worker.stop()
                worker.join(timeout=30)
            break
        else:
            print("1-8")

    return 0


if __name__ == "__main__":
    sys.exit(main())