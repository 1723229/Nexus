import React from "react";
import { act, renderHook } from "@testing-library/react";
import { describe, it, expect, vi, afterEach } from "vitest";
import {
  type SlashCommandItem,
  useSlashCommand,
} from "#/hooks/chat/use-slash-command";

const mockRegistry = vi.hoisted(() => ({
  data: undefined as unknown[] | undefined,
}));
const mockSession = vi.hoisted(() => ({
  id: null as string | null,
  resources: undefined as unknown,
}));

vi.mock("#/hooks/use-conversation-id", () => ({
  useOptionalConversationId: () => ({ conversationId: mockSession.id }),
}));
vi.mock("@tanstack/react-query", () => ({
  useQuery: () => ({ data: mockSession.resources }),
}));

vi.mock("#/hooks/query/use-skill-registry", () => ({
  useRegistrySkills: () => mockRegistry,
}));

function makeSkill(
  name: string,
  description: string | null,
  options: { published?: boolean; enabled?: boolean } = {},
) {
  const { published = true, enabled = true } = options;
  return {
    id: 1,
    name,
    created_by: 1,
    has_draft: false,
    published: published ? { description } : null,
    bindings: [{ id: 1, skill_id: 1, scope: "user", name, enabled }],
  };
}

function seedRegistry() {
  mockRegistry.data = [
    makeSkill("pdf", "Work with PDF files"),
    makeSkill("docx", "Edit Word documents"),
    makeSkill("draft-only", "Never published", { published: false }),
    makeSkill("switched-off", "Turned off", { enabled: false }),
  ];
}

function makeChatInputRef() {
  const current = document.createElement("div");
  current.tabIndex = 0;
  return { current };
}

function setInputText(
  element: HTMLDivElement,
  text: string,
  cursorOffset = text.length,
) {
  Object.assign(element, { textContent: text, innerText: text });
  if (!element.isConnected) document.body.appendChild(element);

  const textNode = element.firstChild;
  if (!textNode) return;

  const range = document.createRange();
  const selection = window.getSelection();
  range.setStart(textNode, cursorOffset);
  range.collapse(true);
  selection?.removeAllRanges();
  selection?.addRange(range);
}

function makeKeyboardEvent(key: string) {
  return {
    key,
    preventDefault: vi.fn(),
  } as unknown as React.KeyboardEvent;
}

function getSelectedCharacterOffset(element: HTMLElement) {
  const selection = window.getSelection();
  expect(selection?.rangeCount).toBe(1);
  const range = selection!.getRangeAt(0);
  const beforeCursor = range.cloneRange();
  beforeCursor.selectNodeContents(element);
  beforeCursor.setEnd(range.startContainer, range.startOffset);
  return beforeCursor.toString().length;
}

const fallbackItem: SlashCommandItem = {
  command: "/fallback",
  skill: {
    name: "fallback",
    type: "agentskills",
    source: null,
    content: "Description of fallback",
    triggers: ["/fallback"],
  },
};

const commandsOf = (items: SlashCommandItem[]) =>
  items.map((item) => item.command);

describe("useSlashCommand", () => {
  afterEach(() => {
    vi.clearAllMocks();
    mockRegistry.data = undefined;
    mockSession.id = null;
    mockSession.resources = undefined;
    document.body.innerHTML = "";
  });

  it("offers only the skills that are published and switched on", () => {
    seedRegistry();
    const ref = makeChatInputRef();
    const { result } = renderHook(() => useSlashCommand(ref));

    expect(commandsOf(result.current.filteredItems)).toEqual(["/pdf", "/docx"]);
    expect(result.current.filteredItems[0].skill.content).toBe(
      "Work with PDF files",
    );
  });

  it("only offers injected skills when continuing an existing conversation", () => {
    seedRegistry();
    mockSession.id = "existing";
    mockSession.resources = {
      skills: [{ name: "older-skill", scope: "global", version_id: 42 }],
    };
    const { result } = renderHook(() => useSlashCommand(makeChatInputRef()));
    expect(commandsOf(result.current.filteredItems)).toEqual(["/older-skill"]);
  });

  it("offers nothing and stays closed when the account has no skill", () => {
    const ref = makeChatInputRef();
    setInputText(ref.current, "/");
    const { result } = renderHook(() => useSlashCommand(ref));

    act(() => result.current.updateSlashMenu());

    expect(result.current.isMenuOpen).toBe(false);
    expect(result.current.filteredItems).toEqual([]);
  });

  it("filters by name case-insensitively", () => {
    seedRegistry();
    const ref = makeChatInputRef();
    setInputText(ref.current, "/PD");
    const { result } = renderHook(() => useSlashCommand(ref));

    act(() => result.current.updateSlashMenu());

    expect(result.current.isMenuOpen).toBe(true);
    expect(commandsOf(result.current.filteredItems)).toEqual(["/pdf"]);
  });

  it("filters by description", () => {
    seedRegistry();
    const ref = makeChatInputRef();
    setInputText(ref.current, "/word");
    const { result } = renderHook(() => useSlashCommand(ref));

    act(() => result.current.updateSlashMenu());

    expect(commandsOf(result.current.filteredItems)).toEqual(["/docx"]);
  });

  it("inserts an atomic skill tag while retaining the original prompt text", () => {
    seedRegistry();
    const ref = makeChatInputRef();
    setInputText(ref.current, "Review /pd");
    const { result } = renderHook(() => useSlashCommand(ref));
    act(() => result.current.updateSlashMenu());
    act(() => result.current.selectItem(result.current.filteredItems[0]));

    const tag = ref.current.querySelector('[data-testid="inline-skill-tag"]');
    expect(tag).toHaveAttribute("contenteditable", "false");
    expect(tag).toHaveTextContent("/pdf");
    expect(ref.current.textContent).toBe("Review /pdf ");
    expect(getSelectedCharacterOffset(ref.current)).toBe("Review /pdf ".length);
  });

  it("offers the enabled personal definition instead of a duplicate global one", () => {
    const global = makeSkill("pdf", "Global description");
    global.bindings[0].scope = "global";
    mockRegistry.data = [global, makeSkill("pdf", "Personal description")];
    const { result } = renderHook(() => useSlashCommand(makeChatInputRef()));
    expect(commandsOf(result.current.filteredItems)).toEqual(["/pdf"]);
    expect(result.current.filteredItems[0].skill.content).toBe(
      "Personal description",
    );
  });

  it("does not offer a global skill masked by an disabled personal binding", () => {
    const global = makeSkill("pdf", "Global description");
    global.bindings[0].scope = "global";
    mockRegistry.data = [
      global,
      makeSkill("pdf", "Personal description", { enabled: false }),
    ];
    const { result } = renderHook(() => useSlashCommand(makeChatInputRef()));
    expect(result.current.filteredItems).toEqual([]);
  });

  it("recognizes a slash command after an internal newline", () => {
    seedRegistry();
    const ref = makeChatInputRef();
    setInputText(ref.current, "context\n/pd");
    const { result } = renderHook(() => useSlashCommand(ref));

    act(() => result.current.updateSlashMenu());

    expect(result.current.isMenuOpen).toBe(true);
    expect(commandsOf(result.current.filteredItems)).toEqual(["/pdf"]);
  });

  it("ignores repeated trailing newlines while detecting and replacing a command", () => {
    seedRegistry();
    const ref = makeChatInputRef();
    setInputText(ref.current, "/pd\n\r");
    const { result } = renderHook(() => useSlashCommand(ref));

    act(() => result.current.updateSlashMenu());
    expect(commandsOf(result.current.filteredItems)).toEqual(["/pdf"]);

    act(() => result.current.selectItem(result.current.filteredItems[0]));
    expect(ref.current.textContent).toBe("/pdf ");
  });

  it("closes the menu when the input has no active slash word", () => {
    seedRegistry();
    const ref = makeChatInputRef();
    setInputText(ref.current, "/pd");
    const { result } = renderHook(() => useSlashCommand(ref));

    act(() => result.current.updateSlashMenu());
    expect(result.current.isMenuOpen).toBe(true);

    setInputText(ref.current, "/pdf ");
    act(() => result.current.updateSlashMenu());

    expect(result.current.isMenuOpen).toBe(false);
    expect(commandsOf(result.current.filteredItems)).toEqual(["/pdf", "/docx"]);
  });

  it("does not open without a chat input or a cursor selection", () => {
    seedRegistry();
    const missingRef: React.RefObject<HTMLDivElement | null> = {
      current: null,
    };
    const missing = renderHook(() => useSlashCommand(missingRef));

    act(() => {
      missing.result.current.updateSlashMenu();
      missing.result.current.selectItem(fallbackItem);
    });
    expect(missing.result.current.isMenuOpen).toBe(false);

    const ref = makeChatInputRef();
    setInputText(ref.current, "/pdf");
    window.getSelection()?.removeAllRanges();
    const withoutSelection = renderHook(() => useSlashCommand(ref));

    act(() => withoutSelection.result.current.updateSlashMenu());
    expect(withoutSelection.result.current.isMenuOpen).toBe(false);
  });

  it("replaces the entire input when selection happens without a tracked slash range", () => {
    seedRegistry();
    const ref = makeChatInputRef();
    setInputText(ref.current, "draft text\n");
    const inputListener = vi.fn<(event: InputEvent) => void>();
    document.body.addEventListener("input", inputListener);
    const focus = vi.spyOn(ref.current, "focus").mockImplementation(() => {});
    const { result } = renderHook(() => useSlashCommand(ref));

    act(() => result.current.selectItem(fallbackItem));

    expect(ref.current.textContent).toBe("/fallback ");
    expect(inputListener).toHaveBeenCalledOnce();
    expect(inputListener.mock.calls[0][0].bubbles).toBe(true);
    expect(focus).toHaveBeenCalledOnce();
    expect(getSelectedCharacterOffset(ref.current)).toBe("/fallback ".length);
    expect(result.current.isMenuOpen).toBe(false);
    expect(result.current.selectedIndex).toBe(0);
  });

  it("supports selecting a command from an empty editor", () => {
    seedRegistry();
    const ref = makeChatInputRef();
    ref.current.innerText = "";
    ref.current.textContent = "";
    document.body.appendChild(ref.current);
    const range = document.createRange();
    range.setStart(ref.current, 0);
    range.collapse(true);
    window.getSelection()?.removeAllRanges();
    window.getSelection()?.addRange(range);
    const { result } = renderHook(() => useSlashCommand(ref));

    act(() => result.current.updateSlashMenu());
    expect(result.current.isMenuOpen).toBe(false);

    act(() => result.current.selectItem(fallbackItem));
    expect(ref.current.textContent).toBe("/fallback ");
  });

  it("replaces only the slash word when the cursor is in its middle", () => {
    seedRegistry();
    const ref = makeChatInputRef();
    const input = "prefix\n/pdXYZ suffix";
    setInputText(ref.current, input, input.indexOf("/pd") + 3);
    const inputListener = vi.fn();
    ref.current.addEventListener("input", inputListener);
    const focus = vi.spyOn(ref.current, "focus").mockImplementation(() => {});
    const { result } = renderHook(() => useSlashCommand(ref));

    act(() => result.current.updateSlashMenu());
    expect(commandsOf(result.current.filteredItems)).toEqual(["/pdf"]);

    act(() => result.current.selectItem(result.current.filteredItems[0]));

    expect(ref.current.textContent).toBe("prefix\n/pdf  suffix");
    expect(inputListener).toHaveBeenCalledOnce();
    expect(focus).toHaveBeenCalledOnce();
    expect(getSelectedCharacterOffset(ref.current)).toBe(
      "prefix\n".length + "/pdf ".length,
    );
    expect(result.current.isMenuOpen).toBe(false);
  });

  it("still replaces text when the browser has no active Selection object", () => {
    seedRegistry();
    const ref = makeChatInputRef();
    setInputText(ref.current, "/pd");
    const { result } = renderHook(() => useSlashCommand(ref));
    act(() => result.current.updateSlashMenu());

    const selection = vi.spyOn(window, "getSelection").mockReturnValue(null);
    act(() => result.current.selectItem(result.current.filteredItems[0]));
    expect(ref.current.textContent).toBe("/pdf ");
    selection.mockRestore();
  });

  it("resets keyboard selection when the slash filter changes", () => {
    seedRegistry();
    const ref = makeChatInputRef();
    setInputText(ref.current, "/");
    const { result } = renderHook(() => useSlashCommand(ref));
    act(() => result.current.updateSlashMenu());

    act(() =>
      result.current.handleSlashKeyDown(makeKeyboardEvent("ArrowDown")),
    );
    expect(result.current.selectedIndex).toBe(1);

    setInputText(ref.current, "/do");
    act(() => result.current.updateSlashMenu());
    expect(result.current.selectedIndex).toBe(0);
    expect(commandsOf(result.current.filteredItems)).toEqual(["/docx"]);
  });

  it("wraps keyboard selection in both directions", () => {
    seedRegistry();
    const ref = makeChatInputRef();
    setInputText(ref.current, "/");
    const { result } = renderHook(() => useSlashCommand(ref));
    act(() => result.current.updateSlashMenu());

    for (const expected of [1, 0, 1]) {
      const event = makeKeyboardEvent("ArrowDown");
      act(() => expect(result.current.handleSlashKeyDown(event)).toBe(true));
      expect(event.preventDefault).toHaveBeenCalledOnce();
      expect(result.current.selectedIndex).toBe(expected);
    }

    for (const expected of [0, 1]) {
      const event = makeKeyboardEvent("ArrowUp");
      act(() => expect(result.current.handleSlashKeyDown(event)).toBe(true));
      expect(event.preventDefault).toHaveBeenCalledOnce();
      expect(result.current.selectedIndex).toBe(expected);
    }
  });

  it.each(["Enter", "Tab"])("selects the highlighted skill with %s", (key) => {
    seedRegistry();
    const ref = makeChatInputRef();
    setInputText(ref.current, "/");
    const { result } = renderHook(() => useSlashCommand(ref));
    act(() => result.current.updateSlashMenu());
    const event = makeKeyboardEvent(key);

    act(() => expect(result.current.handleSlashKeyDown(event)).toBe(true));

    expect(event.preventDefault).toHaveBeenCalledOnce();
    expect(ref.current.textContent).toBe("/pdf ");
    expect(result.current.isMenuOpen).toBe(false);
  });

  it("ignores keyboard input while closed or while filtering has no results", () => {
    seedRegistry();
    const ref = makeChatInputRef();
    setInputText(ref.current, "/");
    const { result } = renderHook(() => useSlashCommand(ref));
    const closed = makeKeyboardEvent("ArrowDown");
    expect(result.current.handleSlashKeyDown(closed)).toBe(false);
    expect(closed.preventDefault).not.toHaveBeenCalled();

    setInputText(ref.current, "/nothing-matches");
    act(() => result.current.updateSlashMenu());
    expect(result.current.isMenuOpen).toBe(true);
    expect(result.current.filteredItems).toEqual([]);
    const empty = makeKeyboardEvent("ArrowDown");
    expect(result.current.handleSlashKeyDown(empty)).toBe(false);
    expect(empty.preventDefault).not.toHaveBeenCalled();
  });

  it("closes and consumes Escape", () => {
    seedRegistry();
    const ref = makeChatInputRef();
    setInputText(ref.current, "/");
    const { result } = renderHook(() => useSlashCommand(ref));
    act(() => result.current.updateSlashMenu());
    const escape = makeKeyboardEvent("Escape");

    act(() => expect(result.current.handleSlashKeyDown(escape)).toBe(true));

    expect(escape.preventDefault).toHaveBeenCalledOnce();
    expect(result.current.isMenuOpen).toBe(false);
  });

  it.each(["ArrowLeft", "ArrowRight", "Home", "End"])(
    "closes without consuming %s",
    (key) => {
      seedRegistry();
      const ref = makeChatInputRef();
      setInputText(ref.current, "/");
      const { result } = renderHook(() => useSlashCommand(ref));
      act(() => result.current.updateSlashMenu());
      const event = makeKeyboardEvent(key);

      act(() => expect(result.current.handleSlashKeyDown(event)).toBe(false));

      expect(event.preventDefault).not.toHaveBeenCalled();
      expect(result.current.isMenuOpen).toBe(false);
    },
  );

  it("leaves the menu open for an unrelated key", () => {
    seedRegistry();
    const ref = makeChatInputRef();
    setInputText(ref.current, "/");
    const { result } = renderHook(() => useSlashCommand(ref));
    act(() => result.current.updateSlashMenu());
    const event = makeKeyboardEvent("Shift");

    expect(result.current.handleSlashKeyDown(event)).toBe(false);
    expect(event.preventDefault).not.toHaveBeenCalled();
    expect(result.current.isMenuOpen).toBe(true);
  });

  it("allows callers to close the menu", () => {
    seedRegistry();
    const ref = makeChatInputRef();
    setInputText(ref.current, "/");
    const { result } = renderHook(() => useSlashCommand(ref));
    act(() => result.current.updateSlashMenu());

    act(() => result.current.closeMenu());

    expect(result.current.isMenuOpen).toBe(false);
  });
});
