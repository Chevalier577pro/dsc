#!/usr/bin/env node
/**
 * Sidecar visionneuse — 2e compte dans le vocal pendant le go live.
 *
 * Le badge Streaming de Discord ne compte le temps de partage que s'il y a
 * un vrai spectateur. Ce processus connecte le 2e compte, muet et casque
 * coupé, puis s'abonne réellement au flux (op 20 + socket RTC) pour que
 * Discord enregistre une session de visionnage.
 *
 * Variables : DISCORD_TOKEN_2, AFK_GUILD, AFK_CHANNEL
 *              STREAMER_ID (optionnelle : sinon détecté tout seul)
 */

import { Client } from "@lng2004/discord.js-selfbot-v13";
import { WatcherManager } from "./watcher.js";

const TOKEN = process.env.DISCORD_TOKEN_2;
const GUILD = process.env.AFK_GUILD;
const CHANNEL = process.env.AFK_CHANNEL;
const STREAMER_ID = process.env.STREAMER_ID || "";

if (!TOKEN || !GUILD || !CHANNEL) {
  console.error("DISCORD_TOKEN_2, AFK_GUILD et AFK_CHANNEL sont requis");
  process.exit(1);
}

const client = new Client({ checkUpdate: false });
const watcher = new WatcherManager({
  client,
  guildId: GUILD,
  channelId: CHANNEL,
  streamerId: STREAMER_ID,
  log: (message) => console.log(message),
});

let stopping = false;
let rejoinTimer = null;
let lastConnected = Date.now();

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

function scheduleRejoin(reason, delay = 5000, force = false) {
  if (stopping || rejoinTimer || watcher.joining) return;
  console.log(`[viewer] ${reason} — réjoin dans ${Math.round(delay / 1000)}s`);
  rejoinTimer = setTimeout(async () => {
    rejoinTimer = null;
    if (stopping) return;
    if (!force && watcher.connected) {
      lastConnected = Date.now();
      return;
    }
    try {
      watcher.stopSession();
      await watcher.join();
      lastConnected = Date.now();
      console.log(`[viewer] de retour dans le vocal ${CHANNEL}`);
    } catch (err) {
      console.error(`[viewer] réjoin échoué: ${err?.message ?? err}`);
      scheduleRejoin("nouvel essai", 10000);
    }
  }, delay);
}

client.on("raw", (packet) => {
  watcher.onRaw(packet);

  if (packet.t !== "VOICE_STATE_UPDATE") return;
  const d = packet.d;
  if (d?.user_id !== client.user?.id) return;

  if (!d.channel_id) {
    scheduleRejoin("sorti du vocal", 3000, true);
  } else if (d.channel_id !== CHANNEL) {
    scheduleRejoin("déplacé hors du salon", 3000, true);
  }
});

async function main() {
  await client.login(TOKEN);
  console.log(`[viewer] connecté en ${client.user?.tag ?? "inconnu"}`);
  await watcher.start();
  console.log(`[viewer] présent dans le vocal ${CHANNEL} (muet, casque coupé)`);

  while (!stopping) {
    await sleep(15000);
    if (stopping) break;

    if (watcher.connected) {
      lastConnected = Date.now();
      continue;
    }

    // Laisse à la lib le temps de reprendre la connexion (resume RTC).
    if (Date.now() - lastConnected < 45000) continue;
    scheduleRejoin("connexion vocale absente", 1000);
  }
}

function shutdown(code = 0) {
  if (stopping) return;
  stopping = true;
  if (rejoinTimer) {
    clearTimeout(rejoinTimer);
    rejoinTimer = null;
  }
  watcher.stop();
  try {
    client.destroy();
  } catch {
    /* client déjà fermé */
  }
  setTimeout(() => process.exit(code), 500).unref();
}

client.on("invalidated", () => {
  console.error("[viewer] session invalidée par Discord — token révoqué");
  shutdown(2);
});

process.on("SIGTERM", () => shutdown(0));
process.on("SIGINT", () => shutdown(0));

main().catch((err) => {
  const message = err?.message ?? String(err);
  console.error(`[viewer] fatal: ${message}`);
  shutdown(/invalid token|401|unauthorized/i.test(message) ? 2 : 1);
});
