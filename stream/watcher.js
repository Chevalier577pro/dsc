/**
 * Visionneuse de go live — adapté de lawerth/discord-streamer (MIT).
 *
 * Le 2e compte reste dans le vocal et s'abonne réellement au flux
 * (op 20 STREAM_WATCH + socket RTC du stream) : Discord voit un vrai
 * spectateur, pas seulement une présence dans le salon.
 */

import WebSocket from "ws";
import { Streamer } from "@dank074/discord-video-stream";

const VoiceOpCodes = {
  IDENTIFY: 0,
  READY: 2,
  HEARTBEAT: 3,
  HELLO: 8,
};

export class StreamWatchSession {
  constructor({
    streamKey,
    endpoint,
    token,
    rtcServerId,
    userId,
    sessionId,
    onReady,
    onClose,
  }) {
    this.streamKey = streamKey;
    this.endpoint = endpoint.replace(":443", "");
    this.token = token;
    this.rtcServerId = rtcServerId;
    this.userId = userId;
    this.sessionId = sessionId;
    this.onReady = onReady;
    this.onClose = onClose;

    this.ws = null;
    this.heartbeatTimer = null;
    this.isReady = false;
    this.isClosed = false;
  }

  start() {
    if (this.isClosed) return;
    try {
      this.ws = new WebSocket(`wss://${this.endpoint}/?v=8`);

      this.ws.on("message", (raw) => {
        try {
          this.handlePacket(JSON.parse(raw.toString("utf-8")));
        } catch {
          /* paquet illisible */
        }
      });

      this.ws.on("error", () => {
        /* géré par close */
      });

      this.ws.on("close", () => {
        this.cleanup();
        this.onClose?.(this.streamKey);
      });
    } catch {
      this.cleanup();
      this.onClose?.(this.streamKey);
    }
  }

  handlePacket(packet) {
    const { op, d } = packet;

    if (op === VoiceOpCodes.HELLO) {
      const interval = d.heartbeat_interval || 30000;
      this.startHeartbeat(interval);
      this.send({
        op: VoiceOpCodes.IDENTIFY,
        d: {
          server_id: this.rtcServerId,
          user_id: this.userId,
          session_id: this.sessionId,
          token: this.token,
          video: true,
          streams: [{ type: "video", rid: "100", quality: 100 }],
        },
      });
    } else if (op === VoiceOpCodes.READY) {
      this.isReady = true;
      this.onReady?.(this.streamKey);
    }
  }

  send(data) {
    if (this.ws && this.ws.readyState === WebSocket.OPEN) {
      this.ws.send(JSON.stringify(data));
    }
  }

  startHeartbeat(interval) {
    if (this.heartbeatTimer) clearInterval(this.heartbeatTimer);
    this.heartbeatTimer = setInterval(() => {
      this.send({ op: VoiceOpCodes.HEARTBEAT, d: Date.now() });
    }, interval * 0.9);
  }

  cleanup() {
    this.isReady = false;
    if (this.heartbeatTimer) {
      clearInterval(this.heartbeatTimer);
      this.heartbeatTimer = null;
    }
  }

  stop() {
    this.isClosed = true;
    this.cleanup();
    if (this.ws) {
      try {
        this.ws.close();
      } catch {
        /* déjà fermé */
      }
      this.ws = null;
    }
  }
}

export class WatcherManager {
  constructor({ client, guildId, channelId, streamerId, log }) {
    this.client = client;
    this.guildId = guildId;
    this.channelId = channelId;
    this.streamerId = streamerId || null;
    this.log = log ?? console.log;

    this.streamer = new Streamer(client);
    this.streamKey = this.streamerId
      ? `guild:${guildId}:${channelId}:${this.streamerId}`
      : null;

    this.sessionId = null;
    this.rtcServerId = null;
    this.endpoint = null;
    this.token = null;
    this.session = null;

    this.running = false;
    this.joining = false;
    this.watchTimer = null;
    this.retryTimer = null;
  }

  async start() {
    this.running = true;
    await this.join();
    if (this.watchTimer) clearInterval(this.watchTimer);
    this.watchTimer = setInterval(() => this.watch(), 10000);
    this.watch();
  }

  async join() {
    if (this.joining) return;
    this.joining = true;
    try {
      if (this.streamer.voiceConnection) {
        try {
          this.streamer.leaveVoice();
        } catch {
          /* pas connecté */
        }
      }

      const timeout = new Promise((_, reject) =>
        setTimeout(() => reject(new Error("connexion vocale expirée")), 20000),
      );
      await Promise.race([
        this.streamer.joinVoice(this.guildId, this.channelId),
        timeout,
      ]);

      this.sessionId =
        this.streamer.voiceConnection?.session_id ?? this.sessionId;
      this.rtcServerId =
        this.streamer.voiceConnection?.streamConnection?.serverId ??
        this.rtcServerId;

      // Le 2e compte reste muet et casque coupé : il n'émet aucun son.
      this.client.ws.broadcast({
        op: 4,
        d: {
          guild_id: this.guildId,
          channel_id: this.channelId,
          self_mute: true,
          self_deaf: true,
          self_video: false,
        },
      });

      this.log(`[viewer] dans le vocal ${this.channelId}`);
    } finally {
      this.joining = false;
    }
  }

  matchesKey(key) {
    if (!key) return false;
    const prefix = `guild:${this.guildId}:${this.channelId}:`;
    if (!key.startsWith(prefix)) return false;
    return !this.streamerId || key === `${prefix}${this.streamerId}`;
  }

  watch() {
    if (!this.running) return;
    if (!this.streamer.voiceConnection) return;
    if (!this.streamKey) return;
    if (this.session?.isReady) return;
    this.client.ws.broadcast({
      op: 20,
      d: { stream_key: this.streamKey },
    });
  }

  onRaw(packet) {
    if (!this.running) return;

    if (packet.t === "VOICE_STATE_UPDATE") {
      const d = packet.d;
      if (!d) return;
      if (d.user_id === this.client.user?.id) {
        if (d.session_id) this.sessionId = d.session_id;
        return;
      }
      // Le streamer passe self_stream à true : on en déduit son identifiant
      // et la clé du flux sans avoir à la configurer.
      if (d.channel_id === this.channelId && d.self_stream && d.user_id) {
        this.streamerId = d.user_id;
        this.streamKey = `guild:${this.guildId}:${this.channelId}:${d.user_id}`;
      }
      return;
    }

    if (packet.t === "STREAM_CREATE") {
      if (!this.matchesKey(packet.d?.stream_key)) return;
      this.adoptKey(packet.d.stream_key);
      this.rtcServerId = packet.d.rtc_server_id ?? this.rtcServerId;
      this.maybeConnect();
      return;
    }

    if (packet.t === "STREAM_SERVER_UPDATE") {
      if (!this.matchesKey(packet.d?.stream_key)) return;
      this.adoptKey(packet.d.stream_key);
      this.endpoint = packet.d.endpoint ?? this.endpoint;
      this.token = packet.d.token ?? this.token;
      this.rtcServerId = packet.d.rtc_server_id ?? this.rtcServerId;
      this.maybeConnect();
      return;
    }

    if (packet.t === "STREAM_DELETE") {
      if (!this.matchesKey(packet.d?.stream_key)) return;
      this.stopSession();
    }
  }

  adoptKey(key) {
    if (!key) return;
    if (!this.streamKey) {
      this.streamKey = key;
      this.streamerId = key.split(":").pop();
      this.log(`[viewer] flux détecté (${this.streamerId})`);
    }
  }

  maybeConnect() {
    if (!this.running) return;
    if (this.session) return;
    if (!this.endpoint || !this.token) return;
    if (!this.sessionId || !this.client.user) return;

    const rtcServerId =
      this.rtcServerId ||
      this.streamer.voiceConnection?.streamConnection?.serverId ||
      this.guildId;

    this.session = new StreamWatchSession({
      streamKey: this.streamKey,
      endpoint: this.endpoint,
      token: this.token,
      rtcServerId,
      userId: this.client.user.id,
      sessionId: this.sessionId,
      onReady: () => {
        this.log("[viewer] regarde le stream (RTC connecté)");
      },
      onClose: () => {
        this.session = null;
        if (this.retryTimer) clearTimeout(this.retryTimer);
        this.retryTimer = setTimeout(() => {
          this.retryTimer = null;
          this.watch();
        }, 5000);
      },
    });
    this.session.start();
  }

  stopSession() {
    if (this.session) {
      this.session.stop();
      this.session = null;
    }
    this.endpoint = null;
    this.token = null;
  }

  get watching() {
    return Boolean(this.session?.isReady);
  }

  get connected() {
    const conn = this.streamer.voiceConnection;
    return Boolean(
      conn &&
        conn.channelId === this.channelId &&
        conn.status?.started &&
        !conn.status?.resuming,
    );
  }

  stop() {
    this.running = false;
    if (this.watchTimer) {
      clearInterval(this.watchTimer);
      this.watchTimer = null;
    }
    if (this.retryTimer) {
      clearTimeout(this.retryTimer);
      this.retryTimer = null;
    }
    this.stopSession();
    try {
      this.streamer.leaveVoice();
    } catch {
      /* pas connecté */
    }
  }
}
