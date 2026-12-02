#!/usr/bin/env python3
"""AFK vocal Discord — maintient un compte dans un salon vocal via le gateway.

Dépendance : pip install websocket-client

Le script envoie un voice state update (op 4) et le réaffirme toutes les
30 secondes. Aucun flux audio n'est établi : tu apparais dans le salon,
self-mute et self-deaf, sans transmettre ni recevoir de son.

Option stream : self_stream sur l'op 4 + présence type 1 (streaming).
L'état live est posé côté Discord ; aucune frame vidéo n'est encodée.
"""

import json
import random
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

try:
    import websocket  # websocket-client
except ImportError:
    print("websocket-client manquant — pip install websocket-client")
    sys.exit(1)

GATEWAY_URL = "wss://gateway.discord.gg/?v=9&encoding=json"
API = "https://discord.com/api/v9"
CONFIG_PATH = Path(__file__).resolve().with_name("afk_config.json")
VOICE_TYPES = (2, 13)
DEFAULT_STREAM_NAME = "Black Screen"
DEFAULT_STREAM_URL = "https://www.twitch.tv/blackscreen"


def load_config() -> dict:
    if CONFIG_PATH.exists():
        try:
            data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            return {
                "token": str(data.get("token", "")),
                "guild_id": str(data.get("guild_id", "")),
                "channel_id": str(data.get("channel_id", "")),
                "self_mute": bool(data.get("self_mute", True)),
                "self_deaf": bool(data.get("self_deaf", True)),
                "stream": bool(data.get("stream", False)),
                "stream_name": str(data.get("stream_name") or DEFAULT_STREAM_NAME),
                "stream_url": str(data.get("stream_url") or DEFAULT_STREAM_URL),
                "reassert": float(data.get("reassert", 30.0)),
            }
        except (json.JSONDecodeError, OSError, ValueError):
            pass
    return {
        "token": "",
        "guild_id": "",
        "channel_id": "",
        "self_mute": True,
        "self_deaf": True,
        "stream": False,
        "stream_name": DEFAULT_STREAM_NAME,
        "stream_url": DEFAULT_STREAM_URL,
        "reassert": 30.0,
    }


def save_config(cfg: dict) -> None:
    CONFIG_PATH.write_text(json.dumps(cfg, indent=2), encoding="utf-8")


def api_get(token: str, path: str):
    req = urllib.request.Request(API + path)
    req.add_header("Authorization", token)
    req.add_header("User-Agent", "Mozilla/5.0 (Windows NT 10.0; Win64; x64)")
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            body = resp.read()
            return resp.status, (json.loads(body) if body else None)
    except urllib.error.HTTPError as exc:
        return exc.code, None
    except (urllib.error.URLError, TimeoutError):
        return 0, None


def parse_link(raw: str):
    """Retourne (guild_id, channel_id) depuis un lien ou des ids."""
    raw = raw.strip()
    if "/channels/" in raw:
        tail = raw.split("/channels/", 1)[1]
        parts = [p for p in tail.replace("/", " ").split() if p.isdigit()]
        if len(parts) >= 2:
            return parts[0], parts[1]
        if len(parts) == 1:
            return "", parts[0]
        return "", ""
    digits = [p for p in raw.replace("/", " ").replace(":", " ").split() if p.isdigit()]
    if len(digits) >= 2:
        return digits[0], digits[1]
    if len(digits) == 1:
        return "", digits[0]
    return "", ""


class VoiceAfk(threading.Thread):
    def __init__(self, cfg: dict):
        super().__init__(daemon=True)
        self.token = cfg["token"]
        self.guild_id = cfg["guild_id"]
        self.channel_id = cfg["channel_id"]
        self.self_mute = cfg["self_mute"]
        self.self_deaf = cfg["self_deaf"]
        self.stream = bool(cfg.get("stream", False))
        self.stream_name = cfg.get("stream_name") or DEFAULT_STREAM_NAME
        self.stream_url = cfg.get("stream_url") or DEFAULT_STREAM_URL
        self.reassert = max(10.0, cfg["reassert"])

        self.stop_event = threading.Event()
        self.connected = threading.Event()
        self.ws = None
        self.seq = None
        self.user_id = None
        self.heartbeat_interval = 41.25
        self.awaiting_ack = False
        self.joined = False

    def send(self, payload: dict) -> None:
        if self.ws is not None:
            self.ws.send(json.dumps(payload))

    def voice_join(self) -> None:
        state = {
            "guild_id": self.guild_id,
            "channel_id": self.channel_id,
            "self_mute": self.self_mute,
            "self_deaf": self.self_deaf,
        }
        if self.stream:
            state["self_stream"] = True
        self.send({"op": 4, "d": state})

    def set_presence(self) -> None:
        if not self.stream:
            return
        self.send({
            "op": 3,
            "d": {
                "since": 0,
                "activities": [{
                    "name": self.stream_name,
                    "type": 1,
                    "url": self.stream_url,
                }],
                "status": "online",
                "afk": False,
            },
        })

    def run(self) -> None:
        backoff = 2.0
        while not self.stop_event.is_set():
            try:
                self.session()
                backoff = 2.0
            except Exception as exc:
                print(f"[gateway] {exc}")
            self.connected.clear()
            self.joined = False
            if self.stop_event.wait(backoff):
                break
            backoff = min(backoff * 2, 60)
            print(f"[gateway] reconnexion dans {backoff:.0f}s")

    def session(self) -> None:
        ws = websocket.create_connection(GATEWAY_URL, timeout=15)
        self.ws = ws
        ws.settimeout(1.0)
        try:
            hello = json.loads(ws.recv())
            if hello.get("op") != 10:
                raise RuntimeError("hello attendu, reçu autre chose")
            self.heartbeat_interval = hello["d"]["heartbeat_interval"] / 1000.0

            self.send({
                "op": 2,
                "d": {
                    "token": self.token,
                    "capabilities": 0,
                    "properties": {
                        "os": "Windows",
                        "browser": "Chrome",
                        "device": "",
                    },
                    "compress": False,
                    "intents": 0,
                },
            })

            next_heartbeat = time.time() + self.heartbeat_interval * random.random()
            last_reassert = 0.0
            self.awaiting_ack = False

            while not self.stop_event.is_set():
                now = time.time()
                if now >= next_heartbeat:
                    if self.awaiting_ack:
                        raise RuntimeError("heartbeat sans ack")
                    self.send({"op": 1, "d": self.seq})
                    self.awaiting_ack = True
                    next_heartbeat = now + self.heartbeat_interval

                if self.joined and now - last_reassert >= self.reassert:
                    self.voice_join()
                    last_reassert = now

                try:
                    message = ws.recv()
                except websocket.WebSocketTimeoutException:
                    continue
                except websocket.WebSocketConnectionClosedException as exc:
                    raise RuntimeError("connexion fermée") from exc

                if not message:
                    raise RuntimeError("connexion fermée")
                self.handle(json.loads(message))
        finally:
            try:
                ws.close()
            except Exception:
                pass
            self.ws = None

    def handle(self, payload: dict) -> None:
        op = payload.get("op")
        event = payload.get("t")
        data = payload.get("d")
        if payload.get("s") is not None:
            self.seq = payload["s"]

        if op == 11:
            self.awaiting_ack = False
            return
        if op == 1:
            self.send({"op": 1, "d": self.seq})
            return
        if op == 7:
            raise RuntimeError("reconnect demandé")
        if op == 9:
            raise RuntimeError("session invalidée — token refusé ?")
        if op != 0 or not isinstance(data, dict):
            return

        if event == "READY":
            user = data.get("user") or {}
            self.user_id = user.get("id")
            self.connected.set()
            print(f"[gateway] connecté en {user.get('username')}")
            self.set_presence()
            self.voice_join()
            return

        if event == "VOICE_STATE_UPDATE":
            if data.get("user_id") != self.user_id:
                return
            channel = data.get("channel_id")
            if channel == self.channel_id:
                if not self.joined:
                    print(f"[voice] dans le salon {self.channel_id}")
                self.joined = True
            else:
                print(f"[voice] salon perdu ({channel}) — retour")
                self.joined = False
                self.voice_join()
            return

        if event == "VOICE_SERVER_UPDATE":
            return

    def stop(self) -> None:
        self.stop_event.set()
        ws = self.ws
        if ws is not None:
            try:
                ws.close()
            except Exception:
                pass


def masked(token: str) -> str:
    return token[:10] + "…" if token else "manquant"


def show_menu(cfg: dict, running: bool) -> None:
    state = "EN COURS" if running else "au repos"
    print()
    print(f"--- afk vocal [{state}] ---")
    print(f"  1  token        {masked(cfg['token'])}")
    print(f"  2  serveur      {cfg['guild_id'] or 'manquant'}")
    print(f"  3  salon vocal  {cfg['channel_id'] or 'manquant'}")
    print(f"  4  self mute    {'oui' if cfg['self_mute'] else 'non'}")
    print(f"  5  self deaf    {'oui' if cfg['self_deaf'] else 'non'}")
    print(f"  6  stream       {'oui' if cfg['stream'] else 'non'}")
    print(f"  7  stream nom   {cfg['stream_name']} — {cfg['stream_url']}")
    print(f"  8  rappel       {cfg['reassert']}s")
    print("  9  démarrer")
    print(" 10  arrêter")
    print(" 11  quitter")


def main() -> int:
    cfg = load_config()
    worker = None
    print("afk vocal — config:", CONFIG_PATH)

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
                status, me = api_get(raw, "/users/@me")
                if status == 200 and me:
                    print(f"ok — {me.get('username')}#{me.get('discriminator', '0')}")
                    cfg["token"] = raw
                    save_config(cfg)
                else:
                    print(f"token refusé (HTTP {status})")
        elif choice == "2":
            raw = input("id du serveur: ").strip()
            digits = "".join(c for c in raw if c.isdigit())
            if digits:
                cfg["guild_id"] = digits
                save_config(cfg)
                print("serveur:", digits)
        elif choice == "3":
            raw = input("id ou lien du salon vocal: ").strip()
            guild, channel = parse_link(raw)
            if not channel:
                print("aucun id là-dedans")
                continue
            status, info = api_get(cfg["token"], f"/channels/{channel}") if cfg["token"] else (0, None)
            if status == 200 and info:
                if info.get("type") not in VOICE_TYPES:
                    print(f"ce salon n'est pas vocal (type {info.get('type')})")
                    continue
                print(f"salon « {info.get('name')} » type {info.get('type')}")
                cfg["channel_id"] = channel
                cfg["guild_id"] = info.get("guild_id") or guild or cfg["guild_id"]
                save_config(cfg)
            else:
                cfg["channel_id"] = channel
                if guild:
                    cfg["guild_id"] = guild
                save_config(cfg)
                print(f"salon {channel} — pas pu vérifier (HTTP {status}), gardé quand même")
        elif choice == "4":
            cfg["self_mute"] = not cfg["self_mute"]
            save_config(cfg)
            print("self mute:", cfg["self_mute"])
        elif choice == "5":
            cfg["self_deaf"] = not cfg["self_deaf"]
            save_config(cfg)
            print("self deaf:", cfg["self_deaf"])
        elif choice == "6":
            cfg["stream"] = not cfg["stream"]
            save_config(cfg)
            print("stream:", cfg["stream"])
        elif choice == "7":
            name = input(f"nom affiché [{cfg['stream_name']}]: ").strip()
            if name:
                cfg["stream_name"] = name
            url = input(f"url [{cfg['stream_url']}]: ").strip()
            if url:
                cfg["stream_url"] = url
            save_config(cfg)
            print(f"stream: {cfg['stream_name']} — {cfg['stream_url']}")
        elif choice == "8":
            raw = input(f"rappel en secondes [{cfg['reassert']}]: ").strip()
            if raw:
                try:
                    cfg["reassert"] = max(10.0, float(raw))
                    save_config(cfg)
                except ValueError:
                    print("il faut un nombre")
        elif choice == "9":
            if running:
                print("déjà en cours")
                continue
            if not (cfg["token"] and cfg["guild_id"] and cfg["channel_id"]):
                print("token, serveur et salon requis")
                continue
            status, me = api_get(cfg["token"], "/users/@me")
            if status != 200:
                print(f"token refusé (HTTP {status})")
                continue
            worker = VoiceAfk(cfg)
            worker.start()
            if worker.connected.wait(timeout=30):
                print("connecté — la place est tenue")
                if cfg["stream"]:
                    print("stream: état live posé")
            else:
                print("pas de confirmation — regarde les lignes du gateway")
        elif choice == "10":
            if running:
                worker.stop()
                worker.join(timeout=15)
                print("arrêté")
            else:
                print("rien en cours")
        elif choice == "11":
            if running:
                worker.stop()
                worker.join(timeout=15)
            break
        else:
            print("1-11")

    return 0


if __name__ == "__main__":
    sys.exit(main())
