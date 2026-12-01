import playwrightTest from 'playwright/test';
import type { Page } from 'playwright';

const { test, expect } = playwrightTest;

/**
 * The chat on the session socket, in a real browser against the real API. The agent is the scripted one, so the text is
 * known: `chunks a|b` answers "ab", one piece at a time. Each case looks at three places, the page, the frames that crossed
 * the socket, and the requests the browser made, because the text alone cannot say how it got there.
 */
const credentials = { email: 'e2e-admin@example.com', password: 'E2e-Passw0rd-Strong!9' };
const REMOVED_ROUTES = /\/api\/(agents\/chat(?!\/active)|runs|messages\/[^/]+\/(regenerate|continue))/;

interface Seen {
  frames: Array<Record<string, unknown>>;
  requests: string[];
  sockets: string[];
}

function watch(page: Page): Seen {
  const seen: Seen = { frames: [], requests: [], sockets: [] };
  page.on('request', (request) => seen.requests.push(request.method() + ' ' + new URL(request.url()).pathname));
  page.on('websocket', (socket) => {
    seen.sockets.push(new URL(socket.url()).pathname);
    socket.on('framereceived', (frame) => {
      try {
        seen.frames.push(JSON.parse(String(frame.payload)));
      } catch {
        // not a frame of ours
      }
    });
  });
  return seen;
}

async function login(page: Page) {
  await page.goto('/login');
  await page.locator('input').nth(0).fill(credentials.email);
  await page.locator('input').nth(1).fill(credentials.password);
  await page.getByRole('button', { name: 'Continue' }).click();
  await page.waitForURL('**/c/new');
}

async function send(page: Page, text: string) {
  const composer = page.locator('textarea[aria-label="Message input"]');
  await composer.fill(text);
  await page.getByRole('button', { name: 'Send message' }).click();
}

/** The review panel collects a choice per tool call; nothing is sent until its Continue is pressed. */
async function submitReview(page: Page) {
  await expect(page.getByText('1 of 1 decisions selected')).toBeVisible();
  await page.getByRole('button', { name: 'Continue', exact: true }).click();
}

const durable = (seen: Seen, eventType: string) =>
  seen.frames.filter(
    (frame) => frame.type === 'durable' && (frame.event as { event_type: string }).event_type === eventType,
  );

const finishedStatus = (seen: Seen): string | undefined => {
  const last = durable(seen, 'turn_finished').pop();
  return (last?.event as { payload?: { status?: string } } | undefined)?.payload?.status;
};

test.describe('chat over the session socket', () => {
  test('reasoning and a tool call are stored as events and come back, with the answer, after a reload', async ({
    page,
  }) => {
    const seen = watch(page);
    await login(page);

    await send(page, 'think pondering the request\ntool call_1 write {"file_path":"a.txt"}\nchunks All done');

    await expect(page.getByText('All done', { exact: true }).last()).toBeVisible();
    await expect.poll(() => finishedStatus(seen)).toBe('succeeded');
    const tools = durable(seen, 'tool_call').map((frame) => frame.event as { item_id: string; payload: { status: string } });
    expect(tools.length).toBeGreaterThan(0);
    expect(new Set(tools.map((event) => event.item_id))).toEqual(new Set(['call_1']));
    expect(tools[tools.length - 1].payload.status).toBe('completed');
    expect(durable(seen, 'assistant_reasoning').length).toBe(1);

    await page.waitForURL(/\/c\/\d+/);
    await page.reload();
    await expect(page.getByText('All done', { exact: true }).last()).toBeVisible();
    await expect(page.getByText(/pondering the request/).first()).toBeAttached();
  });

  const ASK = 'tool-open call_9 write {"file_path":"a.txt"}\npermission call_9';

  test('approving a tool call over the socket lets the turn go on, and the answer says what was chosen', async ({
    page,
  }) => {
    const seen = watch(page);
    await login(page);

    await send(page, ASK);
    const approve = page.getByRole('button', { name: 'Approve', exact: true });
    await expect(approve).toBeVisible();
    await approve.click();
    await submitReview(page);

    await expect(page.getByText('selected:allow-once', { exact: true }).last()).toBeVisible();
    await expect.poll(() => finishedStatus(seen)).toBe('succeeded');
    const resolved = durable(seen, 'permission_resolved').map(
      (frame) => (frame.event as { payload: Record<string, unknown> }).payload,
    );
    expect(resolved).toHaveLength(1);
    expect(resolved[0]).toMatchObject({ option_id: 'allow-once', outcome: 'selected', reason: 'person' });
    // The decision travels over the socket: no request to an api route carries it (the dev server's own source files do not count).
    expect(seen.requests.filter((request) => /\/api\/.*(approval|resume|review)/.test(request))).toEqual([]);
  });

  test('rejecting a tool call gives the agent the reject option', async ({ page }) => {
    const seen = watch(page);
    await login(page);

    await send(page, ASK);
    await page.getByRole('button', { name: 'Reject', exact: true }).click();
    await submitReview(page);

    await expect(page.getByText('selected:reject-once', { exact: true }).last()).toBeVisible();
    await expect.poll(() => finishedStatus(seen)).toBe('succeeded');
  });

  test('a request still waiting after a reload is shown again and can be answered', async ({ page }) => {
    const seen = watch(page);
    await login(page);

    await send(page, ASK);
    await expect(page.getByRole('button', { name: 'Approve', exact: true })).toBeVisible();
    await page.waitForURL(/\/c\/\d+/);
    await expect.poll(() => durable(seen, 'permission_requested').length).toBe(1);
    await page.reload();

    const approve = page.getByRole('button', { name: 'Approve', exact: true });
    await expect(approve).toBeVisible();
    await approve.click();
    await submitReview(page);
    await expect(page.getByText('selected:allow-once', { exact: true }).last()).toBeVisible();
  });

  test('stop ends a running turn: the button goes away, the socket sees it cancelled and the text so far stays', async ({
    page,
  }) => {
    const seen = watch(page);
    await login(page);

    await send(page, 'chunks Started\nhang');
    await expect(page.getByText('Started', { exact: true }).last()).toBeVisible();
    const stop = page.getByRole('button', { name: 'Stop generating' });
    await expect(stop).toBeVisible();
    await stop.click();

    await expect.poll(() => finishedStatus(seen)).toBe('cancelled');
    await expect(stop).toHaveCount(0);
    await expect(page.getByText('Started', { exact: true }).last()).toBeVisible();
    await page.waitForURL(/\/c\/\d+/);
    await page.reload();
    await expect(page.getByText('Started', { exact: true }).last()).toBeVisible();
  });

  test('a first message starts a conversation, streams its answer and keeps it after a reload', async ({ page }) => {
    const seen = watch(page);
    await login(page);

    await send(page, 'chunks Hello|, |world');

    await expect(page.getByText('Hello, world', { exact: true }).last()).toBeVisible();
    await page.waitForURL(/\/c\/\d+/);
    await expect.poll(() => durable(seen, 'turn_finished').length).toBe(1);

    const kinds = seen.frames.map((frame) => frame.type);
    expect(kinds).toContain('sync');
    expect(kinds).toContain('delta');
    expect(kinds.indexOf('delta')).toBeLessThan(kinds.lastIndexOf('durable'));
    expect(seen.sockets.some((path) => /\/api\/conversations\/\d+\/session$/.test(path))).toBe(true);
    expect(seen.requests.filter((request) => REMOVED_ROUTES.test(request))).toEqual([]);
    expect(seen.requests).toContain('POST /api/turns');

    await page.reload();
    await expect(page.getByText('Hello, world', { exact: true }).last()).toBeVisible();
  });

  test('a second message in the same conversation is answered below the first', async ({ page }) => {
    await login(page);
    await send(page, 'chunks First');
    await expect(page.getByText('First', { exact: true }).last()).toBeVisible();
    await page.waitForURL(/\/c\/\d+/);
    await expect(page.getByRole('button', { name: 'Send message' })).toBeVisible();

    await send(page, 'chunks Second');

    await expect(page.getByText('Second', { exact: true }).last()).toBeVisible();
    await expect(page.getByText('First', { exact: true }).last()).toBeVisible();
  });
});

test.describe('choosing the model', () => {
  test('a model picked in the selector is sent with the prompt and the agent does not refuse it', async ({ page }) => {
    const seen = watch(page);
    const posted: Array<Record<string, unknown>> = [];
    page.on('request', (request) => {
      if (request.method() === 'POST' && new URL(request.url()).pathname === '/api/turns') {
        posted.push(JSON.parse(request.postData() ?? '{}'));
      }
    });
    await login(page);

    await page.getByRole('button', { name: /select a model/i }).first().click();
    /* The endpoint opens its models on hover; a click would choose the endpoint and close the menu. */
    await page.getByRole('option', { name: /^dsh/ }).hover();
    await page.getByRole('option', { name: /model-b/ }).click();
    await send(page, 'chunks picked');

    await expect(page.getByText('picked', { exact: true }).last()).toBeVisible();
    await expect.poll(() => durable(seen, 'turn_finished').length).toBe(1);
    expect(posted).toHaveLength(1);
    expect(posted[0].model).toBe('model-b');
    expect(durable(seen, 'config_rejected')).toEqual([]);
    expect(finishedStatus(seen)).toBe('succeeded');
  });
});
