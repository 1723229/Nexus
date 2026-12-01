/**
 * Connects the socket of one conversation to its event store: the stored history first, then the live frames.
 *
 * The routing of frames follows OpenHands (MIT), src/contexts/conversation-websocket-context.tsx, cut down to what this
 * protocol needs. Deltas are batched to one commit per animation frame, and every other frame flushes them first, so nothing
 * overtakes text that was streamed ahead of it. Open slots are dropped when the socket opens and when it closes, because
 * progress frames are not replayed: what they stood for arrives as a stored event after the cursor. The cursor is read at every
 * connect, so a reconnect asks for exactly what is missing. No React in here, so it can be tested with a fake socket.
 */
import { createDeltaBatcher } from './batcher';
import type { DeltaBatcher, DeltaFlushScheduler } from './batcher';
import { createSeqCursor } from './cursor';
import type { SeqCursor } from './cursor';
import { asSessionFrame } from './frames';
import type { AckFrame, ErrorFrame, SessionCommand } from './frames';
import type { HistoryPage } from './history';
import { SessionStream } from './stream';
import type { SessionStreamState } from './stream';
import type { SessionState } from './store';

/** A command the server refused, with the code of the error frame that said so. */
export class CommandError extends Error {
  constructor(
    readonly code: string,
    message: string,
  ) {
    super(message);
  }
}

interface PendingRequest {
  resolve: (frame: AckFrame) => void;
  reject: (error: Error) => void;
  timer: ReturnType<typeof setTimeout>;
}

export const REQUEST_TIMEOUT_MS = 15_000;

export interface SessionControllerOptions {
  socketUrl: string;
  store: { getState: () => SessionState };
  getToken: () => string | null | undefined;
  loadHistory: () => Promise<HistoryPage>;
  createWebSocket?: (url: string) => WebSocket;
  scheduler?: DeltaFlushScheduler;
  onAck?: (frame: AckFrame) => void;
  onError?: (frame: ErrorFrame) => void;
  onStateChange?: (state: SessionStreamState) => void;
  /** Called with the close code of every socket that closes; 4401, 4004 and 4403 are final. */
  onClose?: (code: number) => void;
}

export class SessionController {
  private readonly cursor: SeqCursor = createSeqCursor();
  private readonly batcher: DeltaBatcher;
  private readonly stream: SessionStream;
  private loading = false;
  private running = false;
  private readonly requests = new Map<string, PendingRequest>();

  constructor(private readonly options: SessionControllerOptions) {
    this.batcher = createDeltaBatcher((frames) => options.store.getState().appendDeltas(frames), options.scheduler);
    this.stream = new SessionStream({
      url: options.socketUrl,
      getToken: options.getToken,
      createWebSocket: options.createWebSocket,
      getQuery: () => ({ after_seq: String(this.cursor.value ?? 0) }),
      onOpen: () => this.opened(),
      onMessage: (event) => this.receive(event),
      onClose: (event) => this.closed(event),
      onStateChange: options.onStateChange,
      reconnect: { enabled: true },
    });
  }

  /** Read the stored tail, show it, and connect after its last seq. A history that cannot be read costs only the head start: the socket then replays everything. */
  async start(): Promise<void> {
    this.loading = true;
    let base = 0;
    try {
      const page = await this.options.loadHistory();
      if (!this.loading) {
        return;
      }
      this.options.store.getState().addEvents(page.events);
      base = page.afterSeq;
    } catch {
      if (!this.loading) {
        return;
      }
    }
    this.loading = false;
    this.running = true;
    this.cursor.start(base);
    this.stream.start();
  }

  /** End for good: the owner is gone, or the conversation changed. */
  stop(): void {
    this.loading = false;
    this.running = false;
    this.batcher.reset();
    this.rejectAll('The session was stopped');
    this.stream.stop();
  }

  /** Close the socket cleanly but stay ready to connect again, for a page that is going to the background. */
  disconnect(): void {
    this.batcher.reset();
    this.stream.stop();
  }

  /** Connect again at once when the socket is not open, bypassing the backoff; a refusal that cannot change is left alone. */
  reconnectIfStale(): void {
    const state = this.stream.readyState;
    if (!this.running || state === 0 || state === 1 || this.stream.closedFor !== null) {
      return;
    }
    this.stream.reconnect();
  }

  send(command: SessionCommand): void {
    this.stream.send(JSON.stringify(command));
  }

  /** Send a command and wait for the server's answer to it: its ack, or the error that refuses it. */
  request(command: SessionCommand, timeoutMs = REQUEST_TIMEOUT_MS): Promise<AckFrame> {
    return new Promise<AckFrame>((resolve, reject) => {
      const id = command.client_request_id;
      const timer = setTimeout(() => {
        this.requests.delete(id);
        reject(new Error('The server did not answer the command in time'));
      }, timeoutMs);
      this.requests.set(id, { resolve, reject, timer });
      try {
        this.send(command);
      } catch (error) {
        clearTimeout(timer);
        this.requests.delete(id);
        reject(error instanceof Error ? error : new Error(String(error)));
      }
    });
  }

  private settle(id: string | null, outcome: { ack: AckFrame } | { error: Error }): void {
    const pending = id ? this.requests.get(id) : undefined;
    if (!pending || !id) {
      return;
    }
    clearTimeout(pending.timer);
    this.requests.delete(id);
    if ('ack' in outcome) {
      pending.resolve(outcome.ack);
    } else {
      pending.reject(outcome.error);
    }
  }

  private rejectAll(reason: string): void {
    for (const id of [...this.requests.keys()]) {
      this.settle(id, { error: new Error(reason) });
    }
  }

  private opened(): void {
    this.batcher.reset();
    this.options.store.getState().clearSlots();
    this.cursor.start(this.cursor.value ?? 0);
  }

  private closed(event: CloseEvent): void {
    this.batcher.reset();
    this.options.store.getState().clearSlots();
    this.rejectAll('The session socket closed before the server answered');
    this.options.onClose?.(event.code);
  }

  private receive(event: MessageEvent): void {
    let value: unknown;
    try {
      value = JSON.parse(String(event.data));
    } catch {
      return;
    }
    const frame = asSessionFrame(value);
    if (frame === null) {
      return;
    }
    if (frame.type === 'delta') {
      this.batcher.enqueue(frame);
      return;
    }
    this.batcher.flush();
    const store = this.options.store.getState();
    switch (frame.type) {
      case 'durable':
        store.addEvents([frame.event]);
        this.cursor.observe(frame.event.seq);
        break;
      case 'item_started':
        store.openSlot(frame);
        break;
      case 'item_aborted':
        store.abortSlot(frame.item_id, frame.attempt);
        break;
      case 'ack':
        this.settle(frame.client_request_id, { ack: frame });
        this.options.onAck?.(frame);
        break;
      case 'error':
        this.settle(frame.client_request_id, { error: new CommandError(frame.code, frame.message) });
        this.options.onError?.(frame);
        break;
      default:
        break;
    }
  }
}
