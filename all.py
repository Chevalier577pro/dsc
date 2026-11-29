#!/usr/bin/env python3
"""Lanceur — spam + afk vocal depuis un seul menu.

Les réglages restent dans spam_config.json et afk_config.json.
Les options 1 et 2 ouvrent le script d'origine dans sa propre console
pour éditer la config ; ce lanceur lit les fichiers au démarrage.

Dépendances : pip install websocket-client   (pour l'afk)
"""

import subprocess
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))

import spam

try:
    import afk
except SystemExit:
    afk = None


def open_editor(script: str) -> None:
    if not (BASE / script).exists():
        print(f"{script} introuvable dans {BASE}")
        return
    subprocess.Popen(
        [sys.executable, str(BASE / script)],
        cwd=str(BASE),
        creationflags=subprocess.CREATE_NEW_CONSOLE,
    )
    print(f"{script} ouvert dans une nouvelle console — ferme-la quand c'est réglé.")


def start_both(state: dict) -> None:
    spam_cfg = spam.load_config()
    afk_cfg = afk.load_config() if afk else None

    missing = []
    if not (spam_cfg["token"] and spam_cfg["channel"] and spam_cfg["message"]):
        missing.append("spam: token, salon ou message manquant (option 1)")
    if afk and not (afk_cfg["token"] and afk_cfg["guild_id"] and afk_cfg["channel_id"]):
        missing.append("afk: token, serveur ou salon manquant (option 2)")
    if missing:
        for line in missing:
            print("  -", line)
        return

    if state["spam"] is None or not state["spam"].is_alive():
        worker = spam.Spammer(
            spam_cfg["token"], spam_cfg["channel"], spam_cfg["message"],
            spam_cfg["delay"], spam_cfg["count"],
        )
        worker.start()
        state["spam"] = worker
        print(f"spam  : lancé dans #{spam_cfg['channel']}")
    else:
        print("spam  : déjà en cours")

    if afk is None:
        print("afk   : module indisponible — pip install websocket-client")
        return

    if state["afk"] is None or not state["afk"].is_alive():
        worker = afk.VoiceAfk(afk_cfg)
        worker.start()
        state["afk"] = worker
        if worker.connected.wait(timeout=20):
            print("afk   : connecté")
        else:
            print("afk   : pas de confirmation — regarde les lignes [gateway]")
    else:
        print("afk   : déjà en cours")


def stop_both(state: dict) -> None:
    for key in ("spam", "afk"):
        worker = state[key]
        if worker is None or not worker.is_alive():
            continue
        worker.stop()
        worker.join(timeout=15)
        print(f"{key}  : arrêté")
        state[key] = None


def status(state: dict) -> None:
    sp = state["spam"]
    if sp is not None and sp.is_alive():
        print(f"spam  : en cours — {sp.sent} envoyés, {sp.failed} échecs")
    else:
        print("spam  : arrêté")

    ak = state["afk"]
    if ak is not None and ak.is_alive():
        place = "dans le salon" if ak.joined else "connexion"
        print(f"afk   : {place} — {ak.channel_id}")
    else:
        print("afk   : arrêté")


def show_menu(state: dict) -> None:
    sp = state["spam"] is not None and state["spam"].is_alive()
    ak = state["afk"] is not None and state["afk"].is_alive()
    print()
    print(f"--- lanceur [spam {'on' if sp else 'off'} / afk {'on' if ak else 'off'}] ---")
    print("  1  régler le spam (console)")
    print("  2  régler l'afk (console)")
    print("  3  démarrer les deux")
    print("  4  arrêter les deux")
    print("  5  état")
    print("  6  quitter")


def main() -> int:
    state = {"spam": None, "afk": None}
    print("lanceur — dossier:", BASE)
    if afk is None:
        print("afk.py indisponible : pip install websocket-client")

    while True:
        show_menu(state)
        try:
            choice = input("> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break

        if choice == "1":
            open_editor("spam.py")
        elif choice == "2":
            open_editor("afk.py")
        elif choice == "3":
            start_both(state)
        elif choice == "4":
            stop_both(state)
        elif choice == "5":
            status(state)
        elif choice == "6":
            stop_both(state)
            break
        else:
            print("1-6")

    return 0


if __name__ == "__main__":
    sys.exit(main())
