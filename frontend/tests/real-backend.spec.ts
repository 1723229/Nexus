import playwrightTest from 'playwright/test';
import type { Page } from 'playwright';

const { test, expect } = playwrightTest;

/** The API the page talks to and the account it signs in as; both come from the environment of the run. */
const apiBaseUrl = process.env.E2E_API_URL ?? 'http://127.0.0.1:8000';
const credentials = {
  email: process.env.E2E_EMAIL ?? 'e2e-admin@example.com',
  password: process.env.E2E_PASSWORD ?? 'E2e-Passw0rd-Strong!9',
};

test.describe('real FastAPI and ACP flow', () => {
  test.setTimeout(180_000);

  async function login(page: Page) {
    await page.goto('/login');
    await page.locator('input').nth(0).fill(credentials.email);
    await page.locator('input').nth(1).fill(credentials.password);
    await page.getByRole('button', { name: 'Continue' }).click();
    await page.waitForURL('**/c/new');
  }

  test('logs in, creates a conversation, streams ACP output, and restores it', async ({ page }) => {
    await login(page);

    await expect(page.getByRole('button', { name: 'Select a model' })).toBeVisible();
    const composer = page.locator('textarea[aria-label="Message input"]');
    await composer.fill('Reply with exactly OK');
    await page.getByRole('button', { name: 'Send message' }).click();
    await expect(page.getByText('OK', { exact: true }).last()).toBeVisible({ timeout: 150_000 });

    const conversationUrl = page.url();
    expect(conversationUrl).toMatch(/\/c\//);
    await page.reload();
    await expect(page.getByText('OK', { exact: true }).last()).toBeVisible({ timeout: 30_000 });
  });

  test('exposes the implemented phase-one compatibility APIs and hides deferred features', async ({ page, context }) => {
    await login(page);
    const api = context.request;
    const csrfCookie = (await context.cookies()).find((cookie) => cookie.name === 'csrf_token');
    const mutationHeaders = csrfCookie ? { 'X-CSRF-Token': csrfCookie.value } : undefined;

    const config = await api.get(`${apiBaseUrl}/api/config`);
    expect(config.ok()).toBeTruthy();
    const configBody = await config.json();
    expect(configBody.interface.prompts).toBe(false);
    expect(configBody.interface.memories).toBe(false);
    expect(configBody.interface.bookmarks).toBe(false);

    const conversationResponse = await api.post(`${apiBaseUrl}/api/convos`, {
      data: { title: 'Phase one browser extras', endpoint: 'dsh' },
      headers: mutationHeaders,
    });
    expect(conversationResponse.status()).toBe(200);
    const conversation = await conversationResponse.json();
    const conversationId = conversation.conversationId as string;

    const messageResponse = await api.post(`${apiBaseUrl}/api/conversations/${conversationId}/messages`, {
      data: { content: 'browser-search-marker' },
      headers: mutationHeaders,
    });
    expect(messageResponse.status()).toBe(201);
    const message = await messageResponse.json();
    const messageId = (message.messageId ?? message.message_id) as string;
    expect(messageId).toBeTruthy();

    const search = await api.get(`${apiBaseUrl}/api/convos?search=browser-search-marker`);
    expect(search.ok()).toBeTruthy();
    expect((await search.json()).conversations.map((item: { conversationId: string }) => item.conversationId)).toContain(
      conversationId,
    );

    const messageSearch = await api.get(`${apiBaseUrl}/api/messages`, {
      params: { search: 'browser-search-marker', pageSize: 1 },
    });
    expect(messageSearch.ok()).toBeTruthy();
    const messageSearchBody = await messageSearch.json();
    expect(messageSearchBody.messages.map((item: { messageId: string }) => item.messageId)).toContain(messageId);

    await page.goto('/search');
    const searchInput = page.getByRole('textbox', { name: 'Search messages' });
    await searchInput.fill('browser-search-marker');
    await expect(page.getByText('browser-search-marker', { exact: true }).last()).toBeVisible({ timeout: 30_000 });

    const preset = await api.post(`${apiBaseUrl}/api/presets`, {
      data: { title: 'Browser preset', endpoint: 'dsh', defaultPreset: true },
      headers: mutationHeaders,
    });
    expect(preset.status()).toBe(201);
    expect((await preset.json()).presetId).toBeTruthy();

    const feedback = await api.put(
      `${apiBaseUrl}/api/messages/${conversationId}/${messageId}/feedback`,
      {
        data: { feedback: { rating: 'thumbsUp', tag: 'accurate_reliable', text: 'browser' } },
        headers: mutationHeaders,
      },
    );
    expect(feedback.status()).toBe(200);

    const share = await api.post(`${apiBaseUrl}/api/share/${conversationId}`, {
      data: { targetMessageId: messageId, snapshotFiles: false },
      headers: mutationHeaders,
    });
    expect(share.status()).toBe(201);
    const shareBody = await share.json();
    const shared = await api.get(`${apiBaseUrl}/api/share/${shareBody.shareId}`);
    expect(shared.ok()).toBeTruthy();
    expect((await shared.json()).messages[0].messageId).toBe(messageId);

    const trace = await api.get(`${apiBaseUrl}/api/traces/${conversationId}/availability`);
    expect(trace.ok()).toBeTruthy();
    expect((await trace.json()).available).toBe(true);
  });
});
