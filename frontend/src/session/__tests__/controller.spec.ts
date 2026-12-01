import { SessionController } from '../controller';
import { createSessionStore } from '../store';
import type { DeltaFlushScheduler } from '../batcher';
import type { SessionEventRecord } from '../frames';
import type { HistoryPage } from '../history';

class FakeSocket {
  static all: FakeSocket[] = [];
  readyState = 0;
  sent: string[] = [];
  onopen: ((event: Event) => void) | null = null;
  onmessage: ((event: MessageEvent) => void) | null = null;
  onerror: ((event: Event) => void) | null = null;
  onclose: ((event: CloseEvent) => void) | null = null;

  constructor(public url: string) {
    FakeSocket.all.push(this);
  }

  send(data: string) {
    this.sent.push(data);
  }

  close() {
    this.readyState = 3;
  }

  open() {
    this.readyState = 1;
    this.onopen?.(new Event('open'));
  }

  message(frame: object) {
    this.onmessage?.({ data: JSON.stringify(frame) } as MessageEvent);
  }

  closeWith(code: number) {
    this.readyState = 3;
    this.onclose?.({ code, reason: '' } as CloseEvent);
  }
}

const record = (
  seq: number,
  event_type: string,
  item_id: string | null = null,
  payload: Record<string, unknown> = {},
): SessionEventRecord => ({
  seq,
  event_id: 'e' + seq,
  event_type,
  turn_id: 1,
  attempt_number: 1,
  item_id,
  item_kind: item_id && event_type.startsWith('assistant') ? 'text' : null,
  schema_version: 1,
  payload,
  created_at: null,
});

const page = (events: SessionEventRecord[], afterSeq: number): HistoryPage => ({
  events,
  beforeSeq: events.length ? events[0].seq : null,
  afterSeq,
  hasMore: false,
});

const afterSeqOf = (socket: FakeSocket) => new URL(socket.url).searchParams.get('after_seq');

function setup(history: HistoryPage | Error) {
  FakeSocket.all = [];
  const store = createSessionStore();
  const pending: { run: (() => void) | null } = { run: null };
  const scheduler: DeltaFlushScheduler = {
    schedule: (callback) => {
      pending.run = callback;
      return 1;
    },
    cancel: () => {
      pending.run = null;
    },
  };
  const onAck = jest.fn();
  const onError = jest.fn();
  const onClose = jest.fn();
  const controller = new SessionController({
    socketUrl: 'ws://localhost/api/conversations/7/session',
    store,
    getToken: () => 'tok',
    loadHistory: () => (history instanceof Error ? Promise.reject(history) : Promise.resolve(history)),
    createWebSocket: (url) => new FakeSocket(url) as unknown as WebSocket,
    scheduler,
    onAck,
    onError,
    onClose,
  });
  return { store, controller, onAck, onError, onClose, tick: () => pending.run?.() };
}

beforeEach(() => {
  jest.useFakeTimers();
});

afterEach(() => {
  jest.useRealTimers();
});

describe('SessionController', () => {
  it('shows the stored history, connects after its last seq and signs in with the first frame', async () => {
    const { controller, store } = setup(page([record(1, 'turn_started'), record(2, 'note')], 2));
    await controller.start();

    expect(store.getState().entries).toHaveLength(2);
    const socket = FakeSocket.all[0];
    expect(afterSeqOf(socket)).toBe('2');
    socket.open();
    expect(JSON.parse(socket.sent[0])).toEqual({ type: 'auth', token: 'tok' });
  });

  it('asks for the whole history when the stored history cannot be read', async () => {
    const { controller } = setup(new Error('offline'));
    await controller.start();
    expect(afterSeqOf(FakeSocket.all[0])).toBe('0');
  });

  it('collects deltas in a slot and replaces it in place with the stored event of its item', async () => {
    const { controller, store, tick } = setup(page([], 0));
    await controller.start();
    const socket = FakeSocket.all[0];
    socket.open();
    socket.message({ type: 'sync', last_seq: 0, replay_from: 0 });
    socket.message({ type: 'item_started', item_id: 'i1', kind: 'text', attempt: 1 });
    socket.message({ type: 'delta', item_id: 'i1', kind: 'text', attempt: 1, order: 0, content: 'he' });
    socket.message({ type: 'delta', item_id: 'i1', kind: 'text', attempt: 1, order: 1, content: 'llo' });
    tick();
    expect(store.getState().entries[0]).toMatchObject({ type: 'slot', text: 'hello' });

    socket.message({ type: 'durable', event: record(1, 'assistant_text', 'i1', { text: 'hello' }) });

    const entries = store.getState().entries;
    expect(entries).toHaveLength(1);
    expect(entries[0]).toMatchObject({ type: 'event', key: 'item:i1' });
  });

  it('commits the buffered deltas before it handles any other frame', async () => {
    const { controller, store } = setup(page([], 0));
    await controller.start();
    const socket = FakeSocket.all[0];
    socket.open();
    socket.message({ type: 'delta', item_id: 'i1', kind: 'text', attempt: 1, order: 0, content: 'a' });
    socket.message({ type: 'item_started', item_id: 'i2', kind: 'text', attempt: 1 });

    expect(store.getState().entries).toMatchObject([
      { itemId: 'i1', text: 'a' },
      { itemId: 'i2', text: '' },
    ]);
  });

  it('ignores a frame it does not know and one that is not JSON', async () => {
    const { controller, store } = setup(page([], 0));
    await controller.start();
    const socket = FakeSocket.all[0];
    socket.open();
    socket.message({ type: 'from_the_future', anything: 1 });
    socket.onmessage?.({ data: 'not json' } as MessageEvent);
    expect(store.getState().entries).toHaveLength(0);
  });

  it('connects again after a drop from the cursor and without the open slots', async () => {
    const { controller, store } = setup(page([], 0));
    await controller.start();
    const first = FakeSocket.all[0];
    first.open();
    first.message({ type: 'durable', event: record(1, 'turn_started') });
    first.message({ type: 'durable', event: record(2, 'note') });
    first.message({ type: 'item_started', item_id: 'i9', kind: 'text', attempt: 1 });

    first.closeWith(1006);
    expect(store.getState().entries).toHaveLength(2);
    jest.advanceTimersByTime(2000);

    expect(FakeSocket.all).toHaveLength(2);
    expect(afterSeqOf(FakeSocket.all[1])).toBe('2');
  });

  it('holds at a gap and asks again from before it', async () => {
    const { controller } = setup(page([], 0));
    await controller.start();
    const first = FakeSocket.all[0];
    first.open();
    first.message({ type: 'durable', event: record(1, 'turn_started') });
    first.message({ type: 'durable', event: record(3, 'note') });
    first.closeWith(1006);
    jest.advanceTimersByTime(2000);
    expect(afterSeqOf(FakeSocket.all[1])).toBe('1');
  });

  it('does not connect again after a refusal that a new attempt cannot change', async () => {
    const { controller, onClose } = setup(page([], 0));
    await controller.start();
    FakeSocket.all[0].open();
    FakeSocket.all[0].closeWith(4401);
    jest.advanceTimersByTime(120000);

    expect(onClose).toHaveBeenCalledWith(4401);
    expect(FakeSocket.all).toHaveLength(1);
    controller.reconnectIfStale();
    expect(FakeSocket.all).toHaveLength(1);
  });

  it('reconnects at once when the page returns and the socket is gone', async () => {
    const { controller } = setup(page([], 0));
    await controller.start();
    FakeSocket.all[0].open();
    controller.disconnect();
    controller.reconnectIfStale();
    expect(FakeSocket.all).toHaveLength(2);
  });

  it('passes acks and errors to its owner and sends commands as JSON', async () => {
    const { controller, onAck, onError } = setup(page([], 0));
    await controller.start();
    const socket = FakeSocket.all[0];
    socket.open();

    controller.send({ type: 'stop', client_request_id: 'c1' });
    socket.message({ type: 'ack', client_request_id: 'c1', turn_id: 5 });
    socket.message({ type: 'error', code: 'invalid_command', message: 'no', client_request_id: 'c2' });

    expect(JSON.parse(socket.sent[1])).toEqual({ type: 'stop', client_request_id: 'c1' });
    expect(onAck).toHaveBeenCalledWith(expect.objectContaining({ client_request_id: 'c1', turn_id: 5 }));
    expect(onError).toHaveBeenCalledWith(expect.objectContaining({ code: 'invalid_command' }));
  });

  it('resolves a request with the ack that repeats its id, and rejects it with the error that does', async () => {
    const { controller } = setup(page([], 0));
    await controller.start();
    const socket = FakeSocket.all[0];
    socket.open();

    const accepted = controller.request({ type: 'stop', client_request_id: 'q1' });
    const refused = controller.request({ type: 'stop', client_request_id: 'q2' });
    socket.message({ type: 'ack', client_request_id: 'other', turn_id: 9 });
    socket.message({ type: 'ack', client_request_id: 'q1', turn_id: 5 });
    socket.message({ type: 'error', code: 'PermissionDeniedError', message: 'read only', client_request_id: 'q2' });

    await expect(accepted).resolves.toMatchObject({ turn_id: 5 });
    await expect(refused).rejects.toMatchObject({ code: 'PermissionDeniedError', message: 'read only' });
    expect(JSON.parse(socket.sent[1])).toEqual({ type: 'stop', client_request_id: 'q1' });
  });

  it('rejects a request the server does not answer in time, and one sent on a socket that is not open', async () => {
    const { controller } = setup(page([], 0));
    await controller.start();
    const socket = FakeSocket.all[0];

    await expect(controller.request({ type: 'stop', client_request_id: 'early' })).rejects.toThrow(/not open/);

    socket.open();
    const silent = controller.request({ type: 'stop', client_request_id: 'q3' }, 1000);
    jest.advanceTimersByTime(1001);
    await expect(silent).rejects.toThrow(/did not answer/);
  });

  it('rejects the requests still waiting when the socket closes or the controller stops', async () => {
    const { controller } = setup(page([], 0));
    await controller.start();
    const socket = FakeSocket.all[0];
    socket.open();

    const dropped = controller.request({ type: 'stop', client_request_id: 'q4' });
    socket.closeWith(1006);
    await expect(dropped).rejects.toThrow(/closed/);

    jest.advanceTimersByTime(2000);
    FakeSocket.all[1].open();
    const abandoned = controller.request({ type: 'stop', client_request_id: 'q5' });
    controller.stop();
    await expect(abandoned).rejects.toThrow(/stopped/);
  });

  it('does not connect when it was stopped while the history was loading', async () => {
    const { controller } = setup(page([], 0));
    const started = controller.start();
    controller.stop();
    await started;
    expect(FakeSocket.all).toHaveLength(0);
  });
});
