#!/usr/bin/env node
/**
 * Sidecar go live — rejoint le vocal et pousse un écran noir en continu.
 *
 * ffmpeg fabrique une source H.264/matroska infinie (noir + silence),
 * prepareStream la transcode, playStream l'envoie en go live.
 *
 * Variables : DISCORD_TOKEN, AFK_GUILD, AFK_CHANNEL
 *              STREAM_WIDTH / STREAM_HEIGHT / STREAM_FPS (optionnelles)
 */

import { spawn } from "node:child_process";
import { Client } from "@lng2004/discord.js-selfbot-v13";
import {
  Streamer,
  prepareStream,
  playStream,
  Utils,
  Encoders,
} from "@dank074/discord-video-stream";

const TOKEN = process.env.DISCORD_TOKEN;
const GUILD = process.env.AFK_GUILD;
const CHANNEL = process.env.AFK_CHANNEL;
const WIDTH = Number(process.env.STREAM_WIDTH || 1280);
const HEIGHT = Number(process.env.STREAM_HEIGHT || 720);
const FPS = Number(process.env.STREAM_FPS || 30);

if (!TOKEN || !GUILD || !CHANNEL) {
  console.error("DISCORD_TOKEN, AFK_GUILD et AFK_CHANNEL sont requis");
  process.exit(1);
}

const client = new Client({ checkUpdate: false });
const streamer = new Streamer(client);

let source = null;
let stopping = false;
let joined = false;

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

function blackSource() {
  const args = [
    "-loglevel", "error",
    "-re",
    "-f", "lavfi", "-i", `color=c=black:s=${WIDTH}x${HEIGHT}:r=${FPS}`,
    "-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000",
    "-c:v", "libx264", "-preset", "ultrafast", "-tune", "zerolatency",
    "-pix_fmt", "yuv420p", "-g", String(FPS * 2),
    "-c:a", "aac", "-b:a", "96k",
    "-f", "matroska", "pipe:1",
  ];
  const proc = spawn("ffmpeg", args, { stdio: ["ignore", "pipe", "inherit"] });
  proc.on("exit", (code) => {
    if (!stopping) console.error(`[ffmpeg] source terminée (${code})`);
  });
  return proc;
}

async function playOnce() {
  source = blackSource();
  const { output, promise } = await prepareStream(source.stdout, {
    encoder: Encoders.software({ x264: { preset: "superfast" } }),
    height: HEIGHT,
    frameRate: FPS,
    bitrateVideo: 1200,
    bitrateVideoMax: 1800,
    videoCodec: Utils.normalizeVideoCodec("H264"),
  });
  promise.catch((err) => console.error(`[transcode] ${err.message}`));

  try {
    await playStream(output, streamer, { type: "go-live" });
  } finally {
    if (source && !source.killed) source.kill("SIGKILL");
    source = null;
  }
}

async function main() {
  await client.login(TOKEN);
  console.log(`[stream] connecté en ${client.user?.tag ?? "inconnu"}`);

  let backoff = 3000;
  while (!stopping) {
    try {
      if (!joined) {
        await streamer.joinVoice(GUILD, CHANNEL);
        joined = true;
        console.log(`[stream] vocal ${CHANNEL} — go live écran noir`);
      }
      await playOnce();
      backoff = 3000;
    } catch (err) {
      console.error(`[stream] ${err?.message ?? err}`);
      joined = false;
      try {
        streamer.leaveVoice();
      } catch {
        /* déjà sorti */
      }
      if (stopping) break;
      await sleep(backoff);
      backoff = Math.min(backoff * 2, 30000);
    }
  }
}

function shutdown() {
  if (stopping) return;
  stopping = true;
  if (source && !source.killed) source.kill("SIGKILL");
  try {
    streamer.stopStream?.();
  } catch {
    /* pas de flux actif */
  }
  try {
    streamer.leaveVoice?.();
  } catch {
    /* pas connecté */
  }
  try {
    client.destroy();
  } catch {
    /* client déjà fermé */
  }
  setTimeout(() => process.exit(0), 500).unref();
}

process.on("SIGTERM", shutdown);
process.on("SIGINT", shutdown);

main().catch((err) => {
  console.error(`[stream] fatal: ${err?.message ?? err}`);
  shutdown();
  setTimeout(() => process.exit(1), 600).unref();
});
