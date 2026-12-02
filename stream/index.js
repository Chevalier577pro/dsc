#!/usr/bin/env node
/**
 * Sidecar go live — rejoint le vocal et pousse l'écran AFK en continu.
 *
 * ffmpeg fabrique une source H.264/matroska temps réel : dégradé animé,
 * texte AFK pré-rendu une seule fois (halo compris), silence.
 * prepareStream laisse passer les paquets tels quels (noTranscoding),
 * playStream l'envoie en go live avec aperçu sur la vignette.
 *
 * Variables : DISCORD_TOKEN, AFK_GUILD, AFK_CHANNEL
 *              STREAM_WIDTH / STREAM_HEIGHT / STREAM_FPS (optionnelles)
 */

import { spawn } from "node:child_process";
import { existsSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { Client } from "@lng2004/discord.js-selfbot-v13";
import {
  Streamer,
  prepareStream,
  playStream,
} from "@dank074/discord-video-stream";

const TOKEN = process.env.DISCORD_TOKEN;
const GUILD = process.env.AFK_GUILD;
const CHANNEL = process.env.AFK_CHANNEL;
const WIDTH = Number(process.env.STREAM_WIDTH || 1280);
const HEIGHT = Number(process.env.STREAM_HEIGHT || 720);
const FPS = Number(process.env.STREAM_FPS || 30);
const FONT = process.env.STREAM_FONT || "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf";
const OVERLAY = join(tmpdir(), "afk-overlay.png");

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

function runFfmpeg(args) {
  return new Promise((resolve, reject) => {
    const proc = spawn("ffmpeg", args, {
      stdio: ["ignore", "ignore", "inherit"],
    });
    proc.on("error", reject);
    proc.on("exit", (code) =>
      code === 0 ? resolve() : reject(new Error(`ffmpeg a quitté (${code})`)),
    );
  });
}

/**
 * Le halo (gblur sigma 45) coûte très cher par image. On le rend une seule
 * fois dans un PNG transparent, puis on ne fait plus qu'un overlay par frame.
 */
async function ensureOverlay() {
  if (existsSync(OVERLAY)) return;
  const filter = [
    `drawtext=fontfile=${FONT}:text='A F K':fontsize=260:fontcolor=0x9aa8ff:x=(w-text_w)/2:y=(h-text_h)/2-30`,
    "gblur=sigma=45",
    `drawtext=fontfile=${FONT}:text='A F K':fontsize=260:fontcolor=white:x=(w-text_w)/2:y=(h-text_h)/2-30:shadowcolor=black@0.35:shadowx=0:shadowy=8`,
  ].join(",");
  await runFfmpeg([
    "-y", "-loglevel", "error",
    "-f", "lavfi", "-i", `color=c=black@0.0:s=${WIDTH}x${HEIGHT}:r=${FPS},format=rgba`,
    "-vf", filter,
    "-frames:v", "1",
    OVERLAY,
  ]);
  console.log("[stream] écran AFK prêt");
}

function afkSource() {
  const filter = [
    `[0:v]drawbox=x=(iw-320)/2:y=(ih/2)+155:w=320:h=2:color=0x9aa8ff@0.9:t=fill[bg]`,
    `[bg][1:v]overlay=x=0:y='-4+4*sin(2*PI*t/8)':format=auto,format=yuv420p[v]`,
  ].join(";");

  const args = [
    "-loglevel", "error",
    "-re",
    "-f", "lavfi", "-i", `gradients=s=${WIDTH}x${HEIGHT}:r=${FPS}:c0=0x1b2a6b:c1=0x3b1d6e:c2=0x0d1330:c3=0x2a2f8f:n=4:speed=0.01:d=7200`,
    "-loop", "1", "-framerate", String(FPS), "-i", OVERLAY,
    "-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=48000",
    "-filter_complex", filter,
    "-map", "[v]",
    "-map", "2:a",
    "-c:v", "libx264", "-preset", "ultrafast", "-tune", "zerolatency",
    "-pix_fmt", "yuv420p", "-g", String(FPS), "-bf", "0", "-crf", "26",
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
  source = afkSource();
  // La source est déjà H.264 720p30, keyframe toutes les secondes, sans
  // B-frames : inutile de la décoder puis de la réencoder une deuxième fois.
  const { output, promise } = await prepareStream(source.stdout, {
    noTranscoding: true,
  });
  promise.catch((err) => console.error(`[transcode] ${err.message}`));

  try {
    await playStream(output, streamer, {
      type: "go-live",
      streamPreview: true,
    });
  } finally {
    if (source && !source.killed) source.kill("SIGKILL");
    source = null;
  }
}

function clearDeafen() {
  client.ws.broadcast({
    op: 4,
    d: {
      guild_id: GUILD,
      channel_id: CHANNEL,
      self_mute: false,
      self_deaf: false,
      self_video: false,
    },
  });
}

async function main() {
  await client.login(TOKEN);
  console.log(`[stream] connecté en ${client.user?.tag ?? "inconnu"}`);
  await ensureOverlay();

  let backoff = 3000;
  while (!stopping) {
    try {
      if (!joined) {
        await streamer.joinVoice(GUILD, CHANNEL);
        joined = true;
        await sleep(500);
        clearDeafen();
        console.log(`[stream] vocal ${CHANNEL} — go live écran AFK`);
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
