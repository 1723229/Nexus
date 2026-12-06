import { screen, within } from "@testing-library/react";
import {
  afterAll,
  afterEach,
  beforeAll,
  describe,
  expect,
  it,
  test,
  vi,
} from "vitest";
import userEvent from "@testing-library/user-event";
import { renderWithProviders } from "test-utils";
import { formatTimeDelta } from "#/utils/format-time-delta";
import { ConversationCard } from "#/components/features/conversation-panel/conversation-card/conversation-card";
import { clickOnEditButton } from "./utils";
import { ConversationCardActions } from "#/components/features/conversation-panel/conversation-card/conversation-card-actions";
import { ExecutionStatus } from "#/types/agent-server/core/base/common";
import { __resetActiveStoreForTests } from "#/api/backend-registry/active-store";
import AgentServerConversationService from "#/api/conversation-service/agent-server-conversation-service.api";
import ConversationService from "#/api/conversation-service/conversation-service.api";

// We'll use the actual i18next implementation but override the translation function

// Mock the t function to return our custom translations
vi.mock("react-i18next", async () => {
  const actual = await vi.importActual("react-i18next");
  return {
    ...actual,
    useTranslation: () => ({
      t: (key: string) => {
        const translations: Record<string, string> = {
          CONVERSATION$CREATED: "Created",
          CONVERSATION$AGO: "ago",
          COMMON$NO_REPOSITORY: "No repository",
          CONVERSATION$ACP_AGENT_GENERIC: "ACP",
          CONVERSATION_PANEL$PIN_CONVERSATION: "Pin conversation",
          CONVERSATION_PANEL$UNPIN_CONVERSATION: "Unpin conversation",
        };
        return translations[key] || key;
      },
      i18n: {
        changeLanguage: () => new Promise(() => {}),
      },
    }),
  };
});

const useRememberedAcpModels = vi.hoisted(() =>
  vi.fn((): { id: string; label: string }[] => []),
);
vi.mock("#/hooks/use-remembered-acp-models", () => ({
  useRememberedAcpModels,
}));

describe("ConversationCard", () => {
  const onClick = vi.fn();
  const onDelete = vi.fn();
  const onChangeTitle = vi.fn();

  beforeAll(() => {
    vi.spyOn(window, "open").mockImplementation(() => null);
  });

  afterEach(() => {
    vi.clearAllMocks();
  });

  afterAll(() => {
    vi.restoreAllMocks();
  });

  it("should render the conversation card", () => {
    renderWithProviders(
      <ConversationCard
        onDelete={onDelete}
        onChangeTitle={onChangeTitle}
        title="Conversation 1"
        lastUpdatedAt="2021-10-01T12:00:00Z"
      />,
    );

    const card = screen.getByTestId("conversation-card");

    within(card).getByText("Conversation 1");

    // Use a regex to match the time part since it might have whitespace
    const timeRegex = new RegExp(
      formatTimeDelta(new Date("2021-10-01T12:00:00Z")),
    );
    expect(card).toHaveTextContent(timeRegex);
  });

  it("should toggle a context menu when clicking the ellipsis button", async () => {
    const user = userEvent.setup();
    const onContextMenuToggle = vi.fn();
    const { rerender } = renderWithProviders(
      <ConversationCard
        onDelete={onDelete}
        onChangeTitle={onChangeTitle}
        title="Conversation 1"
        lastUpdatedAt="2021-10-01T12:00:00Z"
        contextMenuOpen={false}
        onContextMenuToggle={onContextMenuToggle}
      />,
    );

    // The closed state is observable via the `data-context-menu-open` attr
    // on the conversation-card root; visual hiding is a CSS consequence.
    expect(screen.getByTestId("conversation-card")).toHaveAttribute(
      "data-context-menu-open",
      "false",
    );

    const ellipsisButton = screen.getByTestId("ellipsis-button");
    await user.click(ellipsisButton);

    expect(onContextMenuToggle).toHaveBeenCalledWith(true);

    // Simulate context menu being opened by parent
    rerender(
      <ConversationCard
        onDelete={onDelete}
        onChangeTitle={onChangeTitle}
        title="Conversation 1"
        lastUpdatedAt="2021-10-01T12:00:00Z"
        contextMenuOpen
        onContextMenuToggle={onContextMenuToggle}
      />,
    );

    screen.getByTestId("context-menu");

    await user.click(ellipsisButton);

    expect(onContextMenuToggle).toHaveBeenCalledWith(false);
  });

  it("keeps the ellipsis clickable without hover via touch-first reveal classes", () => {
    renderWithProviders(
      <ConversationCard
        onDelete={onDelete}
        onChangeTitle={onChangeTitle}
        title="Conversation 1"
        lastUpdatedAt="2021-10-01T12:00:00Z"
        contextMenuOpen={false}
        onContextMenuToggle={vi.fn()}
      />,
    );

    const ellipsisButton = screen.getByTestId("ellipsis-button");
    const actionOverlay = ellipsisButton.parentElement;

    expect(actionOverlay).toHaveClass("pointer-events-auto");
    expect(actionOverlay?.className).toContain(
      "[@media(hover:hover)_and_(pointer:fine)]:pointer-events-none",
    );
  });

  it("closes the context menu when clicking outside", async () => {
    const user = userEvent.setup();
    const onContextMenuToggle = vi.fn();

    renderWithProviders(
      <div>
        <div data-testid="outside">Outside</div>
        <ConversationCard
          onDelete={onDelete}
          onChangeTitle={onChangeTitle}
          title="Conversation 1"
          lastUpdatedAt="2021-10-01T12:00:00Z"
          contextMenuOpen
          onContextMenuToggle={onContextMenuToggle}
        />
      </div>,
    );

    expect(screen.getByTestId("context-menu")).toBeInTheDocument();

    await user.click(screen.getByTestId("outside"));

    expect(onContextMenuToggle).toHaveBeenCalledWith(false);
  });

  it("closes the context menu with Escape and returns focus to its trigger", async () => {
    const user = userEvent.setup();
    const onContextMenuToggle = vi.fn();
    renderWithProviders(
      <ConversationCard
        onDelete={onDelete}
        onChangeTitle={onChangeTitle}
        title="Conversation 1"
        lastUpdatedAt="2021-10-01T12:00:00Z"
        contextMenuOpen
        onContextMenuToggle={onContextMenuToggle}
      />,
    );
    const menu = screen.getByTestId("context-menu");
    within(menu).getByTestId("delete-button").focus();

    await user.keyboard("{Escape}");

    expect(onContextMenuToggle).toHaveBeenCalledWith(false);
    expect(screen.getByTestId("ellipsis-button")).toHaveFocus();
  });

  it("should call onDelete when the delete button is clicked", async () => {
    const user = userEvent.setup();
    const onContextMenuToggle = vi.fn();
    renderWithProviders(
      <ConversationCard
        onDelete={onDelete}
        onChangeTitle={onChangeTitle}
        title="Conversation 1"
        lastUpdatedAt="2021-10-01T12:00:00Z"
        contextMenuOpen
        onContextMenuToggle={onContextMenuToggle}
      />,
    );

    const menu = screen.getByTestId("context-menu");
    const deleteButton = within(menu).getByTestId("delete-button");

    await user.click(deleteButton);

    expect(onDelete).toHaveBeenCalled();
    expect(onContextMenuToggle).toHaveBeenCalledWith(false);
  });

  it("should call onArchive when the archive button is clicked", async () => {
    const user = userEvent.setup();
    const onArchive = vi.fn();
    const onContextMenuToggle = vi.fn();
    renderWithProviders(
      <ConversationCard
        onDelete={onDelete}
        onArchive={onArchive}
        onChangeTitle={onChangeTitle}
        title="Conversation 1"
        lastUpdatedAt="2021-10-01T12:00:00Z"
        contextMenuOpen
        onContextMenuToggle={onContextMenuToggle}
      />,
    );

    const menu = screen.getByTestId("context-menu");
    await user.click(within(menu).getByTestId("archive-button"));

    expect(onArchive).toHaveBeenCalled();
    expect(onContextMenuToggle).toHaveBeenCalledWith(false);
  });

  it("closes the context menu when downloading the conversation fails", async () => {
    const user = userEvent.setup();
    const onContextMenuToggle = vi.fn();
    vi.spyOn(
      AgentServerConversationService,
      "downloadConversation",
    ).mockRejectedValue(new Error("HTTP request failed (502 Bad Gateway)"));
    renderWithProviders(
      <ConversationCard
        conversationId="conv-1"
        onDelete={onDelete}
        title="Conversation 1"
        lastUpdatedAt="2021-10-01T12:00:00Z"
        contextMenuOpen
        onContextMenuToggle={onContextMenuToggle}
      />,
    );

    await user.click(
      within(screen.getByTestId("context-menu")).getByTestId(
        "download-trajectory-button",
      ),
    );

    await vi.waitFor(() =>
      expect(onContextMenuToggle).toHaveBeenCalledWith(false),
    );
  });

  it("opens the VS Code URL without an opener reference", async () => {
    const user = userEvent.setup();
    const vscodeUrl = "https://vscode.example.dev/?tkn=abc&folder=workspace";
    vi.spyOn(ConversationService, "getVSCodeUrl").mockResolvedValue({
      vscode_url: vscodeUrl,
    });
    renderWithProviders(
      <ConversationCard
        conversationId="conv-1"
        onDelete={onDelete}
        title="Conversation 1"
        lastUpdatedAt="2021-10-01T12:00:00Z"
        showOptions
        contextMenuOpen
        onContextMenuToggle={vi.fn()}
      />,
    );

    await user.click(
      within(screen.getByTestId("context-menu")).getByTestId(
        "download-vscode-button",
      ),
    );

    await vi.waitFor(() =>
      expect(window.open).toHaveBeenCalledWith(
        vscodeUrl,
        "_blank",
        "noopener,noreferrer",
      ),
    );
  });

  test("conversation title should call onChangeTitle when changed and blurred", async () => {
    const user = userEvent.setup();
    let menuOpen = true;
    const onContextMenuToggle = vi.fn((isOpen: boolean) => {
      menuOpen = isOpen;
    });
    const { rerender } = renderWithProviders(
      <ConversationCard
        onDelete={onDelete}
        title="Conversation 1"
        lastUpdatedAt="2021-10-01T12:00:00Z"
        onChangeTitle={onChangeTitle}
        contextMenuOpen={menuOpen}
        onContextMenuToggle={onContextMenuToggle}
      />,
    );

    await clickOnEditButton(user);

    // Re-render with updated state
    rerender(
      <ConversationCard
        onDelete={onDelete}
        title="Conversation 1"
        lastUpdatedAt="2021-10-01T12:00:00Z"
        onChangeTitle={onChangeTitle}
        contextMenuOpen={menuOpen}
        onContextMenuToggle={onContextMenuToggle}
      />,
    );

    const title = screen.getByTestId("conversation-card-title");

    expect(title).toBeEnabled();
    // Context menu should be closed after edit button is clicked.
    expect(screen.getByTestId("conversation-card")).toHaveAttribute(
      "data-context-menu-open",
      "false",
    );
    // expect to be focused
    expect(document.activeElement).toBe(title);

    await user.clear(title);
    await user.type(title, "New Conversation Name   ");
    await user.tab();

    expect(onChangeTitle).toHaveBeenCalledWith("New Conversation Name");
  });

  it("should not call onChange title", async () => {
    const user = userEvent.setup();
    const onContextMenuToggle = vi.fn();
    renderWithProviders(
      <ConversationCard
        onDelete={onDelete}
        onChangeTitle={onChangeTitle}
        title="Conversation 1"
        lastUpdatedAt="2021-10-01T12:00:00Z"
        contextMenuOpen
        onContextMenuToggle={onContextMenuToggle}
      />,
    );

    await clickOnEditButton(user);

    const title = screen.getByTestId("conversation-card-title");

    await user.clear(title);
    await user.tab();

    expect(onChangeTitle).not.toBeCalled();
  });

  test("clicking the title should trigger the onClick handler", async () => {
    const user = userEvent.setup();
    renderWithProviders(
      <ConversationCard
        onClick={onClick}
        onDelete={onDelete}
        onChangeTitle={onChangeTitle}
        title="Conversation 1"
        lastUpdatedAt="2021-10-01T12:00:00Z"
      />,
    );

    const title = screen.getByTestId("conversation-card-title");
    await user.click(title);

    expect(onClick).toHaveBeenCalled();
  });

  test("clicking the title should not trigger the onClick handler if edit mode", async () => {
    const user = userEvent.setup();
    const onContextMenuToggle = vi.fn();
    renderWithProviders(
      <ConversationCard
        onDelete={onDelete}
        onChangeTitle={onChangeTitle}
        title="Conversation 1"
        lastUpdatedAt="2021-10-01T12:00:00Z"
        contextMenuOpen
        onContextMenuToggle={onContextMenuToggle}
      />,
    );

    await clickOnEditButton(user);

    const title = screen.getByTestId("conversation-card-title");
    await user.click(title);

    expect(onClick).not.toHaveBeenCalled();
  });

  test("clicking the delete button should not trigger the onClick handler", async () => {
    const user = userEvent.setup();
    const onContextMenuToggle = vi.fn();
    renderWithProviders(
      <ConversationCard
        onDelete={onDelete}
        onChangeTitle={onChangeTitle}
        title="Conversation 1"
        lastUpdatedAt="2021-10-01T12:00:00Z"
        contextMenuOpen
        onContextMenuToggle={onContextMenuToggle}
      />,
    );

    const menu = screen.getByTestId("context-menu");
    const deleteButton = within(menu).getByTestId("delete-button");

    await user.click(deleteButton);

    expect(onClick).not.toHaveBeenCalled();
  });

  it("should not display the edit or delete options if the handler is not provided", async () => {
    const onContextMenuToggle = vi.fn();
    const { rerender } = renderWithProviders(
      <ConversationCard
        onClick={onClick}
        onChangeTitle={onChangeTitle}
        title="Conversation 1"
        lastUpdatedAt="2021-10-01T12:00:00Z"
        contextMenuOpen
        onContextMenuToggle={onContextMenuToggle}
      />,
    );

    const menu = await screen.findByTestId("context-menu");
    expect(within(menu).queryByTestId("edit-button")).toBeInTheDocument();
    expect(within(menu).queryByTestId("delete-button")).not.toBeInTheDocument();

    rerender(
      <ConversationCard
        onClick={onClick}
        onDelete={onDelete}
        title="Conversation 1"
        lastUpdatedAt="2021-10-01T12:00:00Z"
        contextMenuOpen
        onContextMenuToggle={onContextMenuToggle}
      />,
    );

    const newMenu = await screen.findByTestId("context-menu");
    expect(
      within(newMenu).queryByTestId("edit-button"),
    ).not.toBeInTheDocument();
    expect(within(newMenu).queryByTestId("delete-button")).toBeInTheDocument();
  });

  it("should not render the ellipsis button if there are no actions", () => {
    const { rerender } = renderWithProviders(
      <ConversationCard
        onClick={onClick}
        onDelete={onDelete}
        onChangeTitle={onChangeTitle}
        title="Conversation 1"
        lastUpdatedAt="2021-10-01T12:00:00Z"
      />,
    );

    expect(screen.getByTestId("ellipsis-button")).toBeInTheDocument();

    rerender(
      <ConversationCard
        onClick={onClick}
        onDelete={onDelete}
        title="Conversation 1"
        lastUpdatedAt="2021-10-01T12:00:00Z"
      />,
    );

    expect(screen.getByTestId("ellipsis-button")).toBeInTheDocument();

    rerender(
      <ConversationCard
        onClick={onClick}
        title="Conversation 1"
        lastUpdatedAt="2021-10-01T12:00:00Z"
      />,
    );

    expect(screen.queryByTestId("ellipsis-button")).not.toBeInTheDocument();
  });

  it("renders the status dot in the header when executionStatus is provided", () => {
    renderWithProviders(
      <ConversationCard
        title="Conversation 1"
        lastUpdatedAt="2021-10-01T12:00:00Z"
        executionStatus={ExecutionStatus.RUNNING}
      />,
    );

    expect(
      screen.getByTestId("conversation-status-working"),
    ).toBeInTheDocument();
  });

  const statusTable: [ExecutionStatus, boolean][] = [
    [ExecutionStatus.RUNNING, true],
    [ExecutionStatus.IDLE, true],
    [ExecutionStatus.FINISHED, true],
    [ExecutionStatus.WAITING_FOR_CONFIRMATION, true],
    [ExecutionStatus.ERROR, false],
    [ExecutionStatus.STUCK, false],
    [ExecutionStatus.PAUSED, false],
  ];

  it.each(statusTable)(
    "should toggle stop button visibility correctly for execution status",
    (executionStatus, shouldShow) => {
      renderWithProviders(
        <ConversationCardActions
          contextMenuOpen={true}
          onContextMenuToggle={vi.fn()}
          onStop={vi.fn()}
          executionStatus={executionStatus}
        />,
      );

      const stopButton = screen.queryByTestId("stop-button");

      if (shouldShow) {
        expect(stopButton).toBeInTheDocument();
      } else {
        expect(stopButton).not.toBeInTheDocument();
      }
    },
  );

  it("keeps Stop for a running cloud sandbox after the agent is interrupted", () => {
    renderWithProviders(
      <ConversationCardActions
        contextMenuOpen={true}
        onContextMenuToggle={vi.fn()}
        onStop={vi.fn()}
        executionStatus={ExecutionStatus.PAUSED}
        sandboxStatus="RUNNING"
      />,
    );

    expect(screen.getByTestId("stop-button")).toBeInTheDocument();
  });

  describe("stop button label by active backend", () => {
    afterEach(() => {
      __resetActiveStoreForTests();
    });

    it("uses COMMON$STOP_CONVERSATION on a local backend", () => {
      // Default active backend (no provider, no registered backends) is the
      // bundled local backend.
      renderWithProviders(
        <ConversationCardActions
          contextMenuOpen={true}
          onContextMenuToggle={vi.fn()}
          onStop={vi.fn()}
          executionStatus={ExecutionStatus.RUNNING}
        />,
      );

      expect(screen.getByTestId("stop-button")).toHaveTextContent(
        "COMMON$STOP_CONVERSATION",
      );
    });
  });

  describe("Tag chips", () => {
    // Tag chips surface the agent-server's server-side conversation tags
    // (e.g. ``origin=slack`` stamped by an automation) and are gated by the
    // conversation panel's "Tags" toggle (``showTags``). Chips show a friendly
    // ``key: value`` pair, with the full pair retained in the tooltip.
    it("renders friendly key/value chips in priority and alphabetical order", () => {
      renderWithProviders(
        <ConversationCard
          title="Conversation 1"
          lastUpdatedAt="2021-10-01T12:00:00Z"
          showTags
          tags={{ origin: "slack", owner: "alice" }}
        />,
      );

      const chips = screen.getAllByTestId("conversation-card-tag-chip");
      // ``origin`` is a priority key, so it leads; remaining keys sort A–Z.
      expect(chips).toHaveLength(2);
      expect(chips[0]).toHaveTextContent("Origin: slack");
      expect(chips[0]).toHaveAttribute("title", "Origin: slack");
      expect(chips[1]).toHaveTextContent("Owner: alice");
      expect(chips[1]).toHaveAttribute("title", "Owner: alice");
      expect(
        within(chips[0]).getByTestId("conversation-card-tag-chip-icon"),
      ).toHaveAttribute("data-tag-key", "origin");
      expect(
        within(chips[1]).getByTestId("conversation-card-tag-chip-icon"),
      ).toHaveAttribute("data-tag-key", "owner");
      expect(
        screen.queryByTestId("conversation-tags-indicator"),
      ).not.toBeInTheDocument();
    });

    it("filters reserved tag keys out of the chip row", () => {
      // Reserved keys already have a first-class UI source (ACP chip, title,
      // repo/branch/workspace metadata) and must not double-render as tags.
      renderWithProviders(
        <ConversationCard
          title="Conversation 1"
          lastUpdatedAt="2021-10-01T12:00:00Z"
          showTags
          tags={{
            acpserver: "claude-code",
            title: "ignored title tag",
            git_provider: "github",
            repo_name: "org/repo",
            selected_branch: "main",
            archiveworkspacepath: "/workspace/project",
            origin: "review",
          }}
        />,
      );

      const chips = screen.getAllByTestId("conversation-card-tag-chip");
      expect(chips).toHaveLength(1);
      expect(chips[0]).toHaveTextContent("Origin: review");
      expect(chips[0]).toHaveAttribute("title", "Origin: review");
    });

    it("hides every automation provenance chip", () => {
      // The whole automation family is reserved: the SDK stamps it at
      // creation and the panel's automation filter is its first-class UI
      // source. Rendering it as tag chips would double-book the user-facing
      // tag surface — and let user-authored tags spoof automation
      // classification.
      renderWithProviders(
        <ConversationCard
          title="Conversation 1"
          lastUpdatedAt="2021-10-01T12:00:00Z"
          showTags
          tags={{
            automationname: "Nightly Audit",
            automationtrigger: "cron",
            automationid: "3f2b6c1e-1111-4222-8333-abcdefabcdef",
            automationrunid: "run-0001",
          }}
        />,
      );

      expect(
        screen.queryByTestId("conversation-card-tag-chip"),
      ).not.toBeInTheDocument();
    });

    it("hides the chips when showTags is omitted", () => {
      renderWithProviders(
        <ConversationCard
          title="Conversation 1"
          lastUpdatedAt="2021-10-01T12:00:00Z"
          tags={{ origin: "slack" }}
        />,
      );

      expect(
        screen.queryByTestId("conversation-card-tag-chip"),
      ).not.toBeInTheDocument();
    });

    it("renders no tag UI at all when the Tags preference is off", () => {
      // The preference owns presence: off means nothing about tags on the
      // card, not even the indicator. This is what keeps the preference and
      // the card from ever disagreeing — there is no card-level control left
      // that could put tags back on screen while the toggle reads off.
      renderWithProviders(
        <ConversationCard
          title="Conversation 1"
          lastUpdatedAt="2021-10-01T12:00:00Z"
          tags={{ origin: "slack", owner: "alice" }}
        />,
      );

      expect(
        screen.queryByTestId("conversation-tags-indicator"),
      ).not.toBeInTheDocument();
      expect(
        screen.queryByTestId("conversation-card-tag-chip"),
      ).not.toBeInTheDocument();
    });

    it("renders no indicator when every tag is reserved", () => {
      renderWithProviders(
        <ConversationCard
          title="Conversation 1"
          lastUpdatedAt="2021-10-01T12:00:00Z"
          showTags
          tags={{ acpserver: "claude-code" }}
        />,
      );

      expect(
        screen.queryByTestId("conversation-tags-indicator"),
      ).not.toBeInTheDocument();
    });

    it("keeps chips on a single nowrap row", () => {
      renderWithProviders(
        <ConversationCard
          title="Conversation 1"
          lastUpdatedAt="2021-10-01T12:00:00Z"
          showTags
          tags={{ env: "prod", origin: "slack", owner: "alice" }}
        />,
      );

      const row = screen.getByTestId("conversation-card-tag-row");
      expect(row).toHaveClass("flex-nowrap");
      expect(row).toHaveClass("overflow-hidden");
    });

    it("hard-truncates long chip values while keeping the full tooltip", () => {
      const longValue = "abcdefghijklmnopqrstuvwxyz";
      renderWithProviders(
        <ConversationCard
          title="Conversation 1"
          lastUpdatedAt="2021-10-01T12:00:00Z"
          showTags
          tags={{ token: longValue }}
        />,
      );

      const chip = screen.getByTestId("conversation-card-tag-chip");
      expect(chip).toHaveTextContent("Token: abcdefghijklm…");
      expect(chip).toHaveAttribute("title", `Token: ${longValue}`);
    });

    it("renders no chip row when every tag is reserved", () => {
      renderWithProviders(
        <ConversationCard
          title="Conversation 1"
          lastUpdatedAt="2021-10-01T12:00:00Z"
          showTags
          tags={{ acpserver: "claude-code" }}
        />,
      );

      expect(
        screen.queryByTestId("conversation-card-tag-chip"),
      ).not.toBeInTheDocument();
    });
  });

  it.each([
    [true, "team-model", true],
    [true, null, false],
    [false, "team-model", false],
  ] as const)(
    "shows a configured model only when enabled (%s, %s)",
    (enabled, model, visible) => {
      renderWithProviders(
        <ConversationCard
          title="Conversation 1"
          lastUpdatedAt="2021-10-01T12:00:00Z"
          showLlmProfiles={enabled}
          llmModel={model}
        />,
      );
      const chip = screen.queryByTestId("conversation-card-agent-chip");
      if (visible) expect(chip).toHaveTextContent("team-model");
      else expect(chip).not.toBeInTheDocument();
      expect(screen.queryByTestId(/agent-brand-icon/)).not.toBeInTheDocument();
    },
  );

  it("calls onTogglePin when the pin button is clicked", async () => {
    const onTogglePin = vi.fn();
    const user = userEvent.setup();

    renderWithProviders(
      <ConversationCard
        title="Conversation 1"
        lastUpdatedAt="2021-10-01T12:00:00Z"
        conversationId="conversation-1"
        onDelete={vi.fn()}
        onTogglePin={onTogglePin}
      />,
    );

    const card = screen.getByTestId("conversation-card");
    await user.hover(card);
    await user.click(
      screen.getByTestId("conversation-pin-toggle-conversation-1"),
    );
    expect(onTogglePin).toHaveBeenCalledTimes(1);
  });

  it("keeps the pin icon visible without hover when alwaysShowPinIcon is set", () => {
    renderWithProviders(
      <ConversationCard
        title="Conversation 1"
        lastUpdatedAt="2021-10-01T12:00:00Z"
        conversationId="conversation-1"
        onDelete={vi.fn()}
        onTogglePin={vi.fn()}
        isPinned
        alwaysShowPinIcon
      />,
    );

    expect(
      screen.getByTestId("conversation-pin-toggle-conversation-1"),
    ).toBeVisible();
    expect(screen.getByRole("time")).toBeInTheDocument();
  });

  it("dims the title and grays the dot for an explicitly archived row with a present runtime", () => {
    // A RUNNING conversation archived through the menu: the chip, the dimmed
    // title, and the archive dot must agree even though the runtime is fine.
    renderWithProviders(
      <ConversationCard
        title="Conversation 1"
        lastUpdatedAt="2021-10-01T12:00:00Z"
        executionStatus={ExecutionStatus.RUNNING}
        sandboxStatus="RUNNING"
        isArchived
      />,
    );

    const card = screen.getByTestId("conversation-card");
    expect(
      within(card).getByTestId("conversation-card-archived-chip"),
    ).toBeInTheDocument();
    expect(
      within(card).getByTestId("conversation-status-archived"),
    ).toBeInTheDocument();
    expect(within(card).getByTestId("conversation-card-title")).toHaveClass(
      "opacity-60",
    );
  });

  it("infers the archived presentation from a missing runtime when isArchived is omitted", () => {
    // Standalone callers that only know the sandbox status must still see the
    // archive dot, the dimmed title, and the chip — the false default used to
    // override the header's missing-runtime fallback.
    renderWithProviders(
      <ConversationCard
        title="Conversation 1"
        lastUpdatedAt="2021-10-01T12:00:00Z"
        executionStatus={ExecutionStatus.FINISHED}
        sandboxStatus="MISSING"
      />,
    );

    const card = screen.getByTestId("conversation-card");
    expect(
      within(card).getByTestId("conversation-status-archived"),
    ).toBeInTheDocument();
    expect(
      within(card).queryByTestId("conversation-status-check"),
    ).not.toBeInTheDocument();
    expect(within(card).getByTestId("conversation-card-title")).toHaveClass(
      "opacity-60",
    );
    expect(
      within(card).getByTestId("conversation-card-archived-chip"),
    ).toBeInTheDocument();
  });
});
