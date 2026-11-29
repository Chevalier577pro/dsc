# dsc

Spam d'un salon texte et présence AFK dans un salon vocal, pilotés depuis
GitHub Actions.

## Secrets du repo

| nom | contenu |
|---|---|
| `DISCORD_TOKEN` | token du compte |
| `SPAM_CHANNEL` | id du salon texte |
| `SPAM_MESSAGE` | texte répété |
| `SPAM_DELAY` | secondes entre deux envois, `1` minimum |
| `SPAM_COUNT` | `0` = infini |
| `AFK_GUILD` | id du serveur |
| `AFK_CHANNEL` | id du salon vocal |

## Fonctionnement

Le workflow tourne toutes les heures, exécute `ci_runner.py` pendant
55 minutes puis sort proprement. Un chevauchement de quelques minutes
entre deux runs est normal.

## Local

```powershell
python all.py
```

`all.py` lance les deux scripts avec leurs menus et leurs fichiers de
config locaux (`spam_config.json`, `afk_config.json`), ignorés par git.
