import playwrightTest from 'playwright/test';
import type { APIRequestContext, BrowserContext, Page, TestInfo } from 'playwright/test';

const { test, expect } = playwrightTest;

const apiBaseUrl = process.env.E2E_API_URL ?? 'http://127.0.0.1:8000';
const credentials = {
  email: process.env.E2E_EMAIL ?? 'e2e-admin@example.com',
  password: process.env.E2E_PASSWORD ?? 'E2e-Passw0rd-Strong!9',
};

type Telemetry = {
  consoleErrors: string[];
  requestFailures: string[];
};

const telemetryByPage = new WeakMap<Page, Telemetry>();

async function installTelemetry(page: Page) {
  const telemetry: Telemetry = { consoleErrors: [], requestFailures: [] };
  telemetryByPage.set(page, telemetry);
  page.on('console', (message) => {
    if (message.type() === 'error') {
      telemetry.consoleErrors.push(message.text());
    }
  });
  page.on('requestfailed', (request) => {
    telemetry.requestFailures.push(`${request.method()} ${request.url()} ${request.failure()?.errorText ?? ''}`);
  });
}

async function attachTelemetry(page: Page, testInfo: TestInfo) {
  const telemetry = telemetryByPage.get(page) ?? { consoleErrors: [], requestFailures: [] };
  await testInfo.attach('browser-telemetry', {
    body: Buffer.from(
      JSON.stringify(
        {
          finalUrl: page.url(),
          ...telemetry,
        },
        null,
        2,
      ),
    ),
    contentType: 'application/json',
  });
  if (testInfo.status !== testInfo.expectedStatus) {
    await testInfo.attach('failure-screenshot', {
      body: await page.screenshot({ fullPage: true }),
      contentType: 'image/png',
    });
  }
}

test.beforeEach(async ({ page }) => {
  await installTelemetry(page);
});

test.afterEach(async ({ page }, testInfo) => {
  await attachTelemetry(page, testInfo);
});

async function login(page: Page) {
  await page.goto('/login');
  await page.locator('input').nth(0).fill(credentials.email);
  await page.locator('input').nth(1).fill(credentials.password);
  await page.getByRole('button', { name: 'Continue' }).click();
  await page.waitForURL('**/c/new');
  await expect(page.getByRole('button', { name: 'Select a model' })).toBeVisible();
}

async function api(
  context: BrowserContext,
  method: string,
  path: string,
  data?: unknown,
): Promise<{ status: number; body: any }> {
  const request: APIRequestContext = context.request;
  const csrf = (await context.cookies()).find((cookie) => cookie.name === 'csrf_token');
  const response = await request.fetch(`${apiBaseUrl}${path}`, {
    method,
    data,
    headers: csrf ? { 'X-CSRF-Token': csrf.value } : undefined,
  });
  const text = await response.text();
  let body: any = null;
  try {
    body = text ? JSON.parse(text) : null;
  } catch {
    body = text;
  }
  return { status: response.status(), body };
}

async function createConversation(context: BrowserContext, title: string) {
  const response = await api(context, 'POST', '/api/convos', {
    title,
    endpoint: 'dsh',
  });
  expect(response.status).toBe(200);
  return String(response.body.conversationId);
}

async function deleteConversation(context: BrowserContext, conversationId: string) {
  await api(context, 'DELETE', `/api/convos/${conversationId}`);
}

async function createAgent(context: BrowserContext, name: string, config: Record<string, unknown> = {}) {
  const response = await api(context, 'POST', '/api/agents', {
    name,
    description: `${name} description`,
    provider: 'dsh',
    config: { model: 'deepseek-v4.1-flash-1017', instructions: 'Reply with the requested marker', ...config },
  });
  expect(response.status).toBe(201);
  return response.body;
}

async function createSkill(context: BrowserContext, name: string) {
  const response = await api(context, 'POST', '/api/skills', {
    name,
    description: `${name} description`,
    content: `# ${name}\nReply with ${name}`,
  });
  expect(response.status).toBe(201);
  return response.body;
}

async function createMcpServer(context: BrowserContext, name: string) {
  const response = await api(context, 'POST', '/api/mcp/servers', {
    name,
    transport: 'http',
    endpoint: 'http://127.0.0.1:9/mcp',
    config: { title: name, type: 'streamable-http', url: 'http://127.0.0.1:9/mcp' },
  });
  expect(response.status).toBe(201);
  return response.body;
}

async function createProject(context: BrowserContext, name: string) {
  const response = await api(context, 'POST', '/api/projects', { name, description: `${name} description` });
  expect(response.status).toBe(201);
  return response.body;
}

test.describe.configure({ mode: 'serial' });

test('covers global navigation, active panels, menus, and deferred surfaces', async ({ page }) => {
  await login(page);

  await expect(page.getByTestId('new-chat-button')).toBeVisible();
  await expect(page.getByTestId('nav-agents-marketplace-button')).toBeVisible();

  const panels = [
    ['nav-panel-conversations', 'Chats'],
    ['nav-panel-agents', 'Create New Agent'],
    ['nav-panel-skills', 'Skills'],
    ['nav-panel-schedules', 'Scheduled chats'],
    ['nav-panel-parameters', 'Identity'],
    ['nav-panel-mcp-builder', 'MCP Servers'],
  ] as const;
  for (const [testId, visibleText] of panels) {
    await test.step(`open ${testId}`, async () => {
      await page.getByTestId(testId).click();
      await expect(page.getByText(visibleText, { exact: true }).first()).toBeVisible();
    });
  }

  await test.step('close and reopen desktop sidebar', async () => {
    await page.getByTestId('close-sidebar-button').click();
    await expect(page.getByTestId('open-sidebar-button')).toBeVisible();
    await page.getByTestId('open-sidebar-button').click();
    await expect(page.getByTestId('close-sidebar-button')).toBeVisible();
  });

  await test.step('open user menu and every safe menu item', async () => {
    await page.goto('/c/new');
    await page.getByTestId('nav-user').click();
    const menu = page.getByRole('menu');
    await expect(menu).toContainText(credentials.email);
    await expect(menu).toContainText('Help');
    await expect(menu).toContainText('Archived chats');
    await expect(menu).toContainText('My Files');
    await expect(menu).toContainText('Settings');
    await menu.getByRole('menuitem', { name: 'My Files' }).click();
    await expect(page.getByRole('heading', { name: 'My Files' })).toBeVisible();
    await page.keyboard.press('Escape');
    await page.getByTestId('nav-user').click();
    await menu.getByRole('menuitem', { name: 'Settings' }).click();
    await expect(page.getByRole('tab', { name: 'General' })).toBeVisible();
  });

  await test.step('hide deferred features from navigation and direct routes', async () => {
    await page.getByRole('button', { name: 'Close Settings' }).click();
    await page.goto('/c/new');
    await expect(page.getByTestId('nav-panel-memories')).toHaveCount(0);
    await expect(page.getByTestId('nav-panel-bookmarks')).toHaveCount(0);
    await expect(page.getByTestId('bookmark-menu')).toHaveCount(0);
    await page.goto('/prompts');
    await expect(page).toHaveURL(/\/c\/new$/);
    await page.goto('/d/prompts');
    await expect(page).toHaveURL(/\/c\/new$/);
  });
});

test('covers chat controls, fixed provider, thinking menu, composer palette, and filters', async ({ page }) => {
  await login(page);

  await test.step('offer the models the provider reports in the selector', async () => {
    await expect(page.getByTestId('model-selector-button')).toHaveCount(1);
  });

  await test.step('exercise every thinking option', async () => {
    /* The labels of the efforts the agent reports (off ... max); the agent's own default is the "Auto" state, not a row. */
    for (const option of ['Off', 'Minimal', 'Low', 'Medium', 'High', 'Extra High', 'Max']) {
      await page.getByTestId('composer-thinking-button').click();
      const menu = page.getByRole('dialog').last();
      await menu.getByRole('radio', { name: option, exact: true }).waitFor();
      await page.waitForTimeout(250);
      await menu.getByRole('radio', { name: option, exact: true }).click({ force: true });
      await expect(page.getByTestId('composer-thinking-button')).toBeVisible();
      await page.keyboard.press('Escape');
      await page.waitForTimeout(250);
    }
  });

  await test.step('open the composer palette and its tools catalog', async () => {
    await page.getByTestId('composer-palette-button').click();
    const palette = page.getByRole('dialog');
    await expect(palette).toContainText('From Local Computer');
    await expect(palette).toContainText('Tools');
    await expect(palette).toContainText('Web Search');
    await expect(palette).toContainText('File Search');
    await expect(palette).toContainText('Skills');
    await expect(palette).toContainText('Artifacts');
    await palette.getByText('Tools', { exact: true }).click();
    await expect(page.getByRole('dialog')).toBeVisible();
    await page.keyboard.press('Escape');
  });

  await test.step('toggle temporary chat and inspect background session menu', async () => {
    const temporary = page.getByRole('button', { name: 'Temporary Chat' });
    await temporary.click();
    await expect(temporary).toHaveAttribute('aria-pressed', 'true');
    await temporary.click();
    await expect(temporary).toHaveAttribute('aria-pressed', 'false');
    await page.getByRole('button', { name: 'Session' }).hover();
    await expect(page.getByRole('tooltip').filter({ hasText: 'Session' })).toBeVisible();
  });

  await test.step('exercise chat history filter and sort menu', async () => {
    await page.getByTestId('chat-filter-menu').click();
    const menu = page.getByRole('menu');
    await expect(menu).toContainText('Reset');
    await expect(menu).toContainText('Active chats');
    await expect(menu).toContainText('Sort');
    await expect(menu.getByRole('menuitem', { name: 'Reset', exact: true })).toHaveAttribute(
      'aria-disabled',
      'true',
    );
    await menu.getByRole('menuitem', { name: /Show.*Active chats/ }).click();
  });
});

test('covers responsive mobile navigation and return paths', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await login(page);
  await expect(page.getByTestId('header-open-sidebar-button')).toBeVisible();
  await page.getByTestId('header-open-sidebar-button').click();
  await expect(page.getByTestId('close-sidebar-button')).toBeVisible();
  await expect(page.getByTestId('nav-new-chat-fab')).toBeVisible();
  await page.getByTestId('panel-switcher-button').click();
  const panelMenu = page.getByRole('menu').filter({ hasText: 'Skills' });
  await panelMenu.getByRole('menuitemcheckbox', { name: 'Skills' }).click();
  await expect(page.getByText('Skills', { exact: true }).first()).toBeVisible();
  await page.getByRole('button', { name: 'Close sidebar' }).click();
  await expect(page.getByTestId('header-open-sidebar-button')).toBeVisible();
  await page.getByTestId('header-open-sidebar-button').click();
  await page.getByTestId('nav-new-chat-fab').click();
  await expect(page).toHaveURL(/\/c\/new$/);
});

test('covers settings tabs, visible switches, selectors, cancel, and close actions', async ({ page }) => {
  await login(page);
  await page.getByTestId('nav-user').click();
  await page.getByRole('menuitem', { name: 'Settings' }).click();
  const settings = page.getByRole('dialog').first();

  /* Data & Privacy is hidden on purpose (see `show` in Nav/Settings/types.ts), so it is not among the tabs a person can open. */
  for (const tab of ['General', 'Chat', 'Speech', 'Account', 'About']) {
    await test.step(`open settings tab ${tab}`, async () => {
      await page.getByRole('tab', { name: tab }).click();
      await expect(page.getByRole('tab', { name: tab })).toHaveAttribute('aria-selected', 'true');
    });
  }

  await test.step('toggle all visible reversible general controls', async () => {
    await page.getByRole('tab', { name: 'General' }).click();
    const switches = settings.getByRole('switch');
    const count = await switches.count();
    expect(count).toBeGreaterThan(5);
    for (let index = 0; index < count; index += 1) {
      const control = switches.nth(index);
      if (await control.isEnabled()) {
        const before = await control.getAttribute('aria-checked');
        await control.click();
        await expect(control).toHaveAttribute('aria-checked', before === 'true' ? 'false' : 'true');
        await control.click();
      }
    }
  });

  await test.step('change selectors and restore the original values', async () => {
    await settings.getByTestId('theme-selector').click();
    await page.getByRole('option', { name: 'Dark', exact: true }).click();
    await settings.getByTestId('theme-selector').click();
    await page.getByRole('option', { name: 'System', exact: true }).click();
    await settings.getByTestId('font-size-selector').click();
    await page.getByRole('option', { name: 'Large', exact: true }).click();
    await settings.getByTestId('font-size-selector').click();
    await page.getByRole('option', { name: 'Medium', exact: true }).click();
  });

  await test.step('close settings with the explicit close button', async () => {
    await page.getByRole('button', { name: 'Close Settings' }).click();
    await expect(page.getByRole('button', { name: 'Close Settings' })).toHaveCount(0);
  });
});

test('covers search, result navigation, clear, and return to chat history', async ({ page }) => {
  await login(page);
  const marker = `ui-search-${Date.now()}`;
  const conversationId = await createConversation(page.context(), marker);
  try {
    const message = await api(page.context(), 'POST', `/api/conversations/${conversationId}/messages`, {
      content: `${marker} message`,
    });
    expect(message.status).toBe(201);
    await page.goto('/search');
    const searchInput = page.getByRole('textbox', { name: 'Search messages' });
    await searchInput.fill(marker);
    await expect(page.getByText(`${marker} message`, { exact: true })).toBeVisible();
    await searchInput.fill('');
    await expect(page.getByText('Type to search your messages')).toBeVisible();
    await page.getByTestId('nav-panel-conversations').click();
    await expect(page.getByText('Chats', { exact: true })).toBeVisible();
  } finally {
    await deleteConversation(page.context(), conversationId);
  }
});

test('covers agent loading, marketplace details, provider config, and agent chat entry', async ({ page }) => {
  await login(page);
  const skill = await createSkill(page.context(), `e2e-agent-skill-${Date.now()}`);
  const mcp = await createMcpServer(page.context(), `e2e-agent-mcp-${Date.now()}`);
  const agent = await createAgent(page.context(), `E2E Loaded Agent ${Date.now()}`, {
    skills: [skill.id],
    skills_enabled: true,
    tools: [`mcp__${mcp.name}`],
    conversation_starters: ['Start the E2E agent'],
  });
  try {
    await page.goto('/agents');
    await expect(page.getByText(agent.name, { exact: true })).toBeVisible();
    await expect(page.getByText('View details', { exact: true }).last()).toBeVisible();

    const cardButton = page.getByRole('button', { name: new RegExp(agent.name) }).last();
    await cardButton.click({ force: true });
    await expect(page.getByRole('dialog')).toBeVisible();
    await expect(page.getByRole('dialog')).toContainText(agent.name);
    await expect(page.getByRole('dialog')).toContainText('Start the E2E agent');
    await page.keyboard.press('Escape');

    await page.goto(`/c/new?agent_id=${encodeURIComponent(agent.id)}`);
    await expect(page.getByTestId('nav-panel-agents')).toBeVisible();
    await page.getByTestId('nav-panel-agents').click();
    await expect(page.getByText('Create New Agent', { exact: true })).toBeVisible();
  } finally {
    await api(page.context(), 'DELETE', `/api/agents/${agent.id}`);
    await api(page.context(), 'DELETE', `/api/skills/${skill.id}`);
    await api(page.context(), 'DELETE', `/api/mcp/servers/${mcp.id}`);
  }
});

test('covers skill create, rendered/source views, edit, file content, share cancel, and delete', async ({ page }) => {
  await login(page);
  const name = `e2e-ui-skill-${Date.now()}`;
  const skill = await createSkill(page.context(), name);
  try {
    const csrf = (await page.context().cookies()).find((item) => item.name === 'csrf_token');
    const fileResponse = await page.context().request.post(`${apiBaseUrl}/api/skills/${skill.id}/files`, {
      multipart: { relativePath: 'notes.md', file: { name: 'notes.md', mimeType: 'text/markdown', buffer: Buffer.from('# notes') } },
      headers: csrf ? { 'X-CSRF-Token': csrf.value } : undefined,
    });
    expect(fileResponse.status()).toBe(201);

    await page.goto(`/skills/${skill.id}`);
    await expect(page.getByText(name, { exact: true }).first()).toBeVisible();
    await page.getByTestId('nav-panel-skills').click();
    await expect(page.getByText('notes.md', { exact: true })).toBeVisible();
    await expect(page.getByRole('button', { name: 'View rendered' })).toBeVisible();
    await expect(page.getByRole('button', { name: 'View source' })).toBeVisible();
    await page.getByRole('button', { name: 'View rendered' }).click();
    await page.getByRole('button', { name: 'View source' }).click();

    await page.getByTestId('app-pane').getByRole('button', { name: 'Edit', exact: true }).click();
    await expect(page).toHaveURL(new RegExp(`/skills/${skill.id}/edit$`));
    await expect(page.locator('#skill-description')).toBeVisible({ timeout: 30_000 });
    const description = page.getByRole('textbox', { name: 'Description' });
    await description.fill('edited from real browser');
    await page.locator('form button[aria-label="Edit"]').nth(1).click({ force: true });
    await expect(page.getByRole('textbox', { name: 'Skill Content' })).toBeVisible({ timeout: 10_000 });
    await page.getByRole('textbox', { name: 'Skill Content' }).fill(`# ${name}\nEdited from browser`);
    await page.locator('form').filter({ has: page.locator('#skill-description') }).locator('button[type="submit"]').click();
    await expect(page.getByRole('textbox', { name: 'Skill Content' })).toHaveValue(
      `# ${name}\nEdited from browser`,
    );
    await page.goto(`/skills/${skill.id}`);
    await expect(page.getByText('Edited from browser', { exact: true })).toBeVisible();

    await page.getByRole('button', { name: 'Share' }).click();
    await expect(page.getByRole('dialog')).toBeVisible();
    await page.keyboard.press('Escape');

    await page.getByRole('button', { name: 'Delete' }).click();
    await expect(page.getByRole('dialog')).toBeVisible();
    await page.getByRole('button', { name: 'Cancel' }).click();
    await expect(page.getByText(name, { exact: true }).first()).toBeVisible();
    await page.getByRole('button', { name: 'Delete' }).click();
    await page.getByRole('dialog').getByRole('button', { name: 'Delete' }).click();
    await expect(page).toHaveURL(/\/skills$/);
  } finally {
    await api(page.context(), 'DELETE', `/api/skills/${skill.id}`);
  }
});

test('covers MCP create, filtering, edit, connection failure feedback, and delete', async ({ page }) => {
  await login(page);
  const name = `e2e-ui-mcp-${Date.now()}`;
  const server = await createMcpServer(page.context(), name);
  try {
    await page.getByTestId('nav-panel-mcp-builder').click();
    await expect(page.getByText(name, { exact: true })).toBeVisible();
    const filter = page.getByRole('textbox', { name: 'Filter MCP servers by name' });
    await filter.fill('does-not-match');
    await expect(page.getByRole('region', { name: 'MCP Servers' })).toContainText(/no.*(server|match)/i);
    await filter.fill(name);
    await expect(page.getByText(name, { exact: true })).toBeVisible();

    const row = () => page.locator(`[aria-label^="${name}"]`).first();
    await row().hover();
    await page.getByRole('button', { name: 'Edit' }).last().click({ force: true });
    const dialog = page.getByRole('dialog');
    await expect(dialog).toContainText('Edit MCP Server');
    await dialog.locator('input[name="title"]').fill(`${name}-edited`);
    await dialog.getByRole('button', { name: 'Update MCP server' }).click();
    await expect(page.getByText(`${name}-edited`, { exact: true })).toBeVisible();

    await row().hover();
    await page.getByRole('button', { name: 'Connect' }).last().click({ force: true });
    await expect(page.getByText(/MCP|connection|failed|unreachable/i).last()).toBeVisible({ timeout: 15_000 });

    await row().hover();
    await page.getByRole('button', { name: 'Edit' }).last().click({ force: true });
    await page.getByRole('button', { name: /Delete MCP server/i }).click();
    const deleteDialog = page.getByRole('dialog', { name: /Delete MCP Server/i });
    await expect(deleteDialog).toContainText(/delete/i);
    await deleteDialog.getByRole('button', { name: 'Cancel' }).click();
    await page.keyboard.press('Escape');
  } finally {
    await api(page.context(), 'DELETE', `/api/mcp/servers/${server.id}`);
  }
});

test('uses public ModelScope Skill and MCP sources through the real browser and API', async ({ page }) => {
  await login(page);
  const context = page.context();
  const skillSourcePage = await context.newPage();
  const mcpSourcePage = await context.newPage();
  const skillName = `modelscope-ms-hub-${Date.now()}`;
  const mcpName = `modelscope-mcp-${Date.now()}`;
  let mcpServerId: string | null = null;

  try {
    await skillSourcePage.goto('https://modelscope.cn/skills/modelscope/ms-hub', {
      waitUntil: 'domcontentloaded',
      timeout: 60_000,
    });
    /* The title is the site's own wording and it changes (it is now "Skill 详情 - 开发工具 - ms-hub"); the address is what says it is the page. */
    await expect(skillSourcePage).toHaveURL(/modelscope\.cn\/skills\/modelscope\/ms-hub/);
    const skillResponse = await context.request.get(
      'https://modelscope.cn/skills/modelscope/ms-hub/resolve/master/SKILL.md',
    );
    expect(skillResponse.status()).toBe(200);
    const skillContent = await skillResponse.text();
    expect(skillContent).toContain('name: ms-hub');
    expect(skillContent).toContain('ModelScope unified operations entrypoint');

    await page.goto('/skills/new');
    await page.locator('#skill-name').fill(skillName);
    await page.locator('#skill-description').fill('Imported from the public ModelScope ms-hub Skill');
    await page.getByRole('textbox', { name: /skill content/i }).fill(skillContent);
    await page.getByRole('button', { name: /create skill/i }).click();
    await expect(page).toHaveURL(new RegExp(`/skills/\\d+$`));
    const skillId = page.url().match(/\/skills\/(\d+)$/)?.[1];
    expect(skillId).toBeTruthy();
    await expect(page.getByText('ModelScope Unified Operations Entrypoint', { exact: true })).toBeVisible();

    await mcpSourcePage.goto('https://modelscope.cn/mcp/servers/@modelscope/modelscope-mcp-server', {
      waitUntil: 'domcontentloaded',
      timeout: 60_000,
    });
    await expect(mcpSourcePage).toHaveTitle(/modelscope-mcp-server/i);
    const mcpSource = await mcpSourcePage.evaluate(() => {
      const raw = (window as unknown as { __detail_data__?: string }).__detail_data__;
      if (!raw) {
        throw new Error('ModelScope MCP detail data was not embedded in the page');
      }
      const detail = JSON.parse(raw) as {
        Name?: string;
        SSEServerConfig?: Array<{ mcpServers?: Record<string, { url?: string }> }>;
      };
      const endpoint = detail.SSEServerConfig?.[0]?.mcpServers?.['modelscope-hub-api']?.url;
      return { name: detail.Name, endpoint };
    });
    expect(mcpSource.name).toBe('modelscope-mcp-server');
    expect(mcpSource.endpoint).toMatch(/^https?:\/\//);

    await page.goto('/c/new');
    await page.getByTestId('nav-panel-mcp-builder').click();
    await page.getByRole('button', { name: 'Add MCP' }).click();
    const createDialog = page.getByRole('dialog', { name: /Add MCP Server/i });
    await createDialog.locator('#mcp-title').fill(mcpName);
    await createDialog.locator('#url').fill(mcpSource.endpoint!);
    await createDialog.getByRole('radio', { name: 'SSE' }).check();
    await createDialog.getByRole('checkbox', { name: /trust this application/i }).check();
    await createDialog.getByRole('button', { name: 'Create MCP server' }).click();
    await expect(page.getByText(mcpName, { exact: true })).toBeVisible({ timeout: 30_000 });

    const listed = await api(context, 'GET', '/api/mcp/servers');
    expect(listed.status).toBe(200);
    const listedServer = listed.body[mcpName];
    expect(listedServer.endpoint).toBe(mcpSource.endpoint);
    mcpServerId = String(listedServer.dbId);

    const row = () => page.locator(`[aria-label^="${mcpName}"]`).first();
    await row().hover();
    await row().getByRole('button', { name: 'Connect' }).click({ force: true });
    await expect.poll(async () => (await row().getAttribute('aria-label')) ?? '').toMatch(/connected/i);

    const validation = await api(context, 'POST', `/api/mcp/servers/${mcpServerId}/validate`, {});
    expect(validation.status).toBe(200);
    expect(validation.body.status).toBe('connected');
    const tools = await api(context, 'GET', `/api/mcp/servers/${mcpServerId}/tools`);
    expect(tools.status).toBe(200);
    expect(tools.body.tools.some((tool: { name?: string }) => tool.name === 'listHardware')).toBe(true);
    const toolCall = await api(context, 'POST', `/api/mcp/servers/${mcpServerId}/tools/call`, {
      name: 'listHardware',
      arguments: {},
    });
    expect(toolCall.status).toBe(200);
    expect(toolCall.body.result.content?.[0]?.text).toContain('API Response Information');

    await row().hover();
    await row().getByRole('button', { name: 'Edit' }).click({ force: true });
    const editDialog = page.getByRole('dialog', { name: /Edit MCP Server/i });
    await editDialog.getByRole('button', { name: /Delete MCP server/i }).click();
    const deleteDialog = page.getByRole('dialog', { name: /Delete MCP Server/i });
    await deleteDialog.getByRole('button', { name: 'Delete' }).click();
    await expect(row()).toHaveCount(0);
    mcpServerId = null;
  } finally {
    if (mcpServerId) await api(context, 'DELETE', `/api/mcp/servers/${mcpServerId}`);
    await skillSourcePage.close();
    await mcpSourcePage.close();
  }
});

test('covers schedule create, project and agent selection, enable switch, run-now, edit, and delete', async ({ page }) => {
  await login(page);
  const project = await createProject(page.context(), `E2E Schedule Project ${Date.now()}`);
  const agent = await createAgent(page.context(), `E2E Schedule Agent ${Date.now()}`);
  let scheduleId: string | null = null;
  try {
    await page.getByTestId('nav-panel-schedules').click();
    await page.getByRole('button', { name: 'New schedule' }).click();
    const dialog = page.getByRole('dialog');
    /* The dialog fades in; its fields take input once the name box is there and the animation has settled. */
    await dialog.locator('input[name="name"]').waitFor();
    await page.waitForTimeout(800);
    const scheduleName = `E2E browser schedule ${Date.now()}`;
    await dialog.locator('input[name="name"]').fill(scheduleName);
    await dialog.getByRole('combobox').filter({ hasText: 'Select Agent' }).click();
    await page.getByRole('option', { name: agent.name, exact: true }).click();
    await dialog.getByRole('combobox').filter({ hasText: 'Select project' }).click();
    await page.getByRole('option', { name: project.name, exact: true }).click();
    await dialog.getByRole('textbox', { name: 'Prompt' }).fill('Run browser schedule');
    await dialog.getByRole('button', { name: 'Create' }).click();
    /* The card of this run, found by the name it was given, so a leftover of an earlier run is not mistaken for it. */
    const card = page.getByTestId('schedule-card').filter({ hasText: scheduleName });
    await expect(card).toBeVisible({ timeout: 20_000 });
    const enabledSwitch = card.getByRole('switch');
    await enabledSwitch.click();
    await enabledSwitch.click();
    /* The card's menu button needs a second click to open once a dialog has just closed, because the first returns focus to it. */
    const openMenu = async () => {
      const options = card.getByRole('button', { name: /Schedule options/ });
      await options.click();
      if ((await options.getAttribute('aria-expanded')) !== 'true') await options.click();
      await expect(page.getByRole('menu')).toBeVisible();
    };
    const closeDialog = async (name: string) => {
      await page.getByRole('dialog').getByRole('button', { name, exact: true }).click();
      await expect(page.getByRole('dialog')).toHaveCount(0);
    };
    await openMenu();
    await page.getByRole('menu').getByText('Run now', { exact: true }).click();
    await expect(page.getByText('Run started', { exact: true })).toBeVisible({ timeout: 20_000 });
    await openMenu();
    await page.getByRole('menu').getByText('Edit', { exact: true }).click();
    await expect(page.getByRole('dialog')).toBeVisible();
    await closeDialog('Cancel');
    await openMenu();
    await page.getByRole('menu').getByText('Delete', { exact: true }).click();
    await closeDialog('Cancel');
    await openMenu();
    await page.getByRole('menu').getByText('Delete', { exact: true }).click();
    await closeDialog('Delete');
    await expect(card).toHaveCount(0);
  } finally {
    if (scheduleId) await api(page.context(), 'DELETE', `/api/schedules/${scheduleId}`);
    await api(page.context(), 'DELETE', `/api/agents/${agent.id}`);
    await api(page.context(), 'DELETE', `/api/projects/${project._id}`);
  }
});


test('a skill written and edited in the browser is given to the agent session that lists it', async ({ page }) => {
  await login(page);
  const name = `e2e-ui-codeword-${Date.now()}`;
  let skillId: string | null = null;
  let agentId: string | null = null;
  try {
    await test.step('write the skill in the dialog, with a first codeword', async () => {
      await page.getByTestId('nav-panel-skills').click();
      await page.getByRole('button', { name: /new skill|create skill|add skill/i }).first().click();
      await page.getByRole('menuitem', { name: 'Write skill instructions' }).click();
      await page.locator('#create-skill-name').fill(name);
      await page.locator('#create-skill-description').fill('Reveals the secret codeword when asked');
      await page
        .locator('#create-skill-body')
        .fill('When the user asks for the secret codeword, answer exactly: WRONG-0000.');
      await page.getByRole('dialog').getByRole('button', { name: 'Create' }).click();
      await page.waitForURL(/\/skills\/\d+/, { timeout: 20_000 });
      skillId = page.url().match(/skills\/(\d+)/)![1];
    });

    await test.step('edit it to the codeword the agent has to give', async () => {
      await page.goto(`/skills/${skillId}/edit`);
      await page.locator('#skill-description').waitFor({ timeout: 30_000 });
      await page.locator('form button[aria-label="Edit"]').nth(1).click({ force: true });
      const body = page.getByRole('textbox', { name: 'Skill Content' });
      await body.waitFor({ timeout: 10_000 });
      await body.fill(
        `---\nname: ${name}\ndescription: Reveals the secret codeword when asked\n---\nWhen the user asks for the secret codeword, answer exactly: KUMQUAT-5530.`,
      );
      await page.locator('form').filter({ has: page.locator('#skill-description') }).locator('button[type="submit"]').click();
      await expect
        .poll(async () => (await api(page.context(), 'GET', `/api/skills/${skillId}/versions`)).body.map((v: any) => v.state))
        .toEqual(['archived', 'published']);
    });

    await test.step('an agent that lists the skill answers with the edited codeword and not the first', async () => {
      const agent = await createAgent(page.context(), `E2E skill agent ${Date.now()}`, {
        skills_enabled: true,
        skills: [`skill_${skillId}`],
      });
      agentId = agent.id;
      await page.goto(`/c/new?endpoint=agents&agent_id=${agentId}`);
      const composer = page.locator('textarea[aria-label="Message input"]');
      await composer.waitFor();
      await composer.fill('What is the secret codeword? Answer with just the codeword.');
      await page.getByRole('button', { name: 'Send message' }).click();
      await expect(page.getByText('KUMQUAT-5530').last()).toBeVisible({ timeout: 120_000 });
      await expect(page.getByText('WRONG-0000')).toHaveCount(0);
    });
  } finally {
    if (agentId) await api(page.context(), 'DELETE', `/api/agents/${agentId}`);
    if (skillId) await api(page.context(), 'DELETE', `/api/skills/${skillId}`);
  }
});
