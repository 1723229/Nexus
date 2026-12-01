/**
 * Browser transport for the session websocket, /api/conversations/{id}/session. Ported from software-agent-sdk (MIT),
 * clients/typescript/src/client/conversation-event-stream.ts.
 *
 * Changed: the first frame is {type: 'auth', token} with a token read at every connect, so a refreshed access token is
 * used by the next attempt; the query is read at every connect too, so after_seq is the cursor as it is then; and the close
 * codes the server uses for a refusal (4401, 4004, 4403) end the stream instead of retrying. Owns the handshake timeout, the
 * backoff and the clean-up of a replaced socket. Call stop() when the owner unmounts.
 */
import { CLOSE_FORBIDDEN_ORIGIN, CLOSE_NOT_FOUND, CLOSE_UNAUTHORIZED } from './frames';

export interface SessionStreamState {
  isConnected: boolean;
  isReconnecting: boolean;
  attemptCount: number;
  error: Error | null;
}

export interface SessionStreamOptions {
  /** The socket URL without credentials or query. */
  url: string;
  /** The query of the next connect, for example {after_seq: '12'}. */
  getQuery?: () => Record<string, string>;
  /** The access token for the next handshake; null or empty means there is none yet. */
  getToken: () => string | null | undefined;
  /** A WebSocket constructor adapter for environments without the native API. */
  createWebSocket?: (url: string) => WebSocket;
  onOpen?: (event: Event) => void;
  onClose?: (event: CloseEvent) => void;
  onMessage?: (event: MessageEvent) => void;
  onError?: (event: Event) => void;
  onStateChange?: (state: SessionStreamState) => void;
  reconnect?: { enabled?: boolean; maxAttempts?: number };
}

/** A refusal that a new attempt cannot change: not signed in, no such conversation, an origin that is not allowed. */
const FINAL_CLOSE_CODES = new Set<number>([CLOSE_UNAUTHORIZED, CLOSE_NOT_FOUND, CLOSE_FORBIDDEN_ORIGIN]);
export const HANDSHAKE_TIMEOUT_MS = 10_000;
const MAX_DELAY_MS = 30_000;

export class SessionStream {
  private socket: WebSocket | null = null;
  private active = false;
  private retryTimer?: ReturnType<typeof setTimeout>;
  private handshakeTimer?: ReturnType<typeof setTimeout>;
  private finalCode: number | null = null;
  private state: SessionStreamState = { isConnected: false, isReconnecting: false, attemptCount: 0, error: null };

  constructor(private options: SessionStreamOptions) {}

  /** Replace the callbacks and credentials used by later handshakes, without reconnecting. */
  updateOptions(options: SessionStreamOptions): void {
    this.options = options;
  }

  get readyState(): number {
    return this.socket?.readyState ?? 3;
  }

  /** The close code that ended the stream for good, or null while it is, or may again be, connected. */
  get closedFor(): number | null {
    return this.finalCode;
  }

  start(): void {
    if (this.active) {
      return;
    }
    this.active = true;
    this.finalCode = null;
    this.update({ attemptCount: 0 });
    this.connect();
  }

  stop(): void {
    this.active = false;
    this.clearTimers();
    const socket = this.socket;
    this.socket = null;
    this.update({ isConnected: false, isReconnecting: false });
    socket?.close();
  }

  /** Connect again at once, bypassing the backoff, which can be hours stale after a frozen tab. */
  reconnect(): void {
    this.active = true;
    this.finalCode = null;
    this.clearTimers();
    const socket = this.socket;
    this.socket = null;
    // Late events of a replaced socket must not touch the new connection.
    if (socket) {
      socket.onopen = socket.onclose = socket.onerror = socket.onmessage = null;
      socket.close();
    }
    this.update({ isConnected: false, isReconnecting: true, attemptCount: 0, error: null });
    this.connect();
  }

  send(data: string): void {
    if (this.socket?.readyState !== 1) {
      throw new Error('The session socket is not open');
    }
    this.socket.send(data);
  }

  private update(patch: Partial<SessionStreamState>): void {
    this.state = { ...this.state, ...patch };
    this.options.onStateChange?.({ ...this.state });
  }

  private clearTimers(): void {
    clearTimeout(this.retryTimer);
    clearTimeout(this.handshakeTimer);
    this.retryTimer = this.handshakeTimer = undefined;
  }

  private connect(): void {
    if (!this.active) {
      return;
    }
    try {
      const token = this.options.getToken();
      if (!token) {
        throw new Error('No access token for the session socket');
      }
      const url = new URL(this.options.url);
      for (const [key, value] of Object.entries(this.options.getQuery?.() ?? {})) {
        url.searchParams.set(key, value);
      }
      if (url.username || url.password || url.searchParams.has('token')) {
        throw new Error('Credentials belong in the first frame, not in the URL');
      }
      const socket = this.options.createWebSocket
        ? this.options.createWebSocket(url.toString())
        : new WebSocket(url.toString());
      this.socket = socket;
      let opened = false;
      let failed = false;
      // Every terminal outcome of an attempt ends here once.
      const settle = (error: Error | null): boolean => {
        if (this.socket !== socket) {
          return false;
        }
        clearTimeout(this.handshakeTimer);
        this.socket = null;
        this.update({ isConnected: false, ...(error ? { error } : {}) });
        return true;
      };
      const failHandshake = (error: Error, event: Event): void => {
        if (!settle(error)) {
          return;
        }
        failed = true;
        this.options.onError?.(event);
        this.scheduleReconnect();
      };
      this.handshakeTimer = setTimeout(() => {
        if (opened || this.socket !== socket) {
          return;
        }
        failHandshake(new Error('The session socket handshake timed out'), new Event('error'));
        socket.close();
      }, HANDSHAKE_TIMEOUT_MS);
      socket.onopen = (event) => {
        if (this.socket !== socket || !this.active) {
          return;
        }
        opened = true;
        clearTimeout(this.handshakeTimer);
        socket.send(JSON.stringify({ type: 'auth', token }));
        this.update({ isConnected: true, isReconnecting: false, attemptCount: 0, error: null });
        this.options.onOpen?.(event);
      };
      socket.onmessage = (event) => {
        if (this.socket === socket && this.active) {
          this.options.onMessage?.(event);
        }
      };
      socket.onerror = (event) => {
        if (this.socket !== socket || !this.active) {
          return;
        }
        if (!opened) {
          failHandshake(new Error('The session socket connection failed'), event);
          return;
        }
        this.update({ isConnected: false });
        this.options.onError?.(event);
      };
      socket.onclose = (event) => {
        if (this.socket !== socket) {
          // A failed attempt, or a stopped stream, still reports its own close.
          if (failed || (!this.active && this.socket === null)) {
            this.options.onClose?.(event);
          }
          return;
        }
        const refused = FINAL_CLOSE_CODES.has(event.code);
        settle(
          event.code !== 1000
            ? new Error(`The session socket closed with code ${event.code}: ${event.reason || 'closed unexpectedly'}`)
            : null,
        );
        if (event.code !== 1000) {
          this.options.onError?.(event);
        }
        this.options.onClose?.(event);
        if (refused) {
          this.finalCode = event.code;
          this.active = false;
          this.update({ isReconnecting: false });
          return;
        }
        this.scheduleReconnect();
      };
    } catch (error) {
      this.update({ isConnected: false, error: error instanceof Error ? error : new Error(String(error)) });
      this.options.onError?.(new Event('error'));
      this.scheduleReconnect();
    }
  }

  private scheduleReconnect(): void {
    if (
      !this.active ||
      !this.options.reconnect?.enabled ||
      this.state.attemptCount >= (this.options.reconnect.maxAttempts ?? Infinity)
    ) {
      this.update({ isReconnecting: false });
      return;
    }
    const attemptCount = this.state.attemptCount + 1;
    this.update({ isReconnecting: true, attemptCount });
    const delay = Math.min(1_000 * 2 ** (attemptCount - 1), MAX_DELAY_MS);
    this.retryTimer = setTimeout(
      () => {
        this.retryTimer = undefined;
        this.connect();
      },
      delay + Math.random() * delay * 0.3,
    );
  }
}
