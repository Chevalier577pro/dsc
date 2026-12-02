#!/usr/bin/env node
/**
 * Sidecar présence — garde un 2e compte dans le vocal pendant le go live.
 *
 * Le badge Streaming de Discord ne compte le temps de partage que s'il y a
 * au moins une autre personne dans l'appel. Ce processus connecte ce 2e
 * compte, muet et casque coupé, et le maintient dans le salon.
 *
 * Variables : DISCORD_TOKEN_2, AFK_GUILD, AFK_CHANNEL
 */

import { Client } from "@lng2004/discord.js-selfbot-v13";

const TOKEN = process.env.DISCORD_TOKEN_2;
const GUILD = process.env.AFK_GUILD;
const CHANNEL = process.env.AFK_CHANNEL;

if (!TOKEN || !GUILD || !CHANNEL) {
  console.error("DISCORD_TOKEN_2, AFK_GUILD et AFK_CHANNEL sont requis");
  process.exit(1);
}

const client = new Client({ checkUpdate: false });
let stopping = false;

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

async function joinVoice() {
  const channel = await client.channels.fetch(CHANNEL);
  if (!channel) throw new Error(`salon ${CHANNEL} introuvable`);
  const connection = await client.voice.joinChannel(channel, {
    selfMute: true,
    selfDeaf: true,
  });
  connection.on("disconnect", () => {
    if (!stopping) console.error("[viewer] connexion vocale perdue");
  });
  return connection;
}

async function main() {
  await client.login(TOKEN);
  console.log(`[viewer] connecté en ${client.user?.tag ?? "inconnu"}`);
  await joinVoice();
  console.log(`[viewer] présent dans le vocal ${CHANNEL} (muet, casque coupé)`);

  let lastConnected = Date.now();
  while (!stopping) {
    await sleep(15000);
    if (stopping) break;

    const connection = client.voice.connection;
    if (connection?.status === 0 && connection.channel?.id === CHANNEL) {
      lastConnected = Date.now();
      continue;
    }
    // Laisse une chance à la reconnexion automatique (statuts 1 à 3).
    if (
      connection &&
      connection.status !== 4 &&
      Date.now() - lastConnected < 60000
    ) {
      continue;
    }

    console.log("[viewer] connexion vocale absente — je rejoins");
    try {
      connection?.disconnect();
    } catch {
      /* déjà déconnecté */
    }
    try {
      await joinVoice();
      lastConnected = Date.now();
      console.log(`[viewer] de retour dans le vocal ${CHANNEL}`);
    } catch (err) {
      console.error(`[viewer] réjoin échoué: ${err?.message ?? err}`);
    }
  }
}

function shutdown(code = 0) {
  if (stopping) return;
  stopping = true;
  try {
    client.voice.connection?.disconnect();
  } catch {
    /* déjà déconnecté */
  }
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
