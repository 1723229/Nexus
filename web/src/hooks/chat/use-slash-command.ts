import { useState, useCallback, useEffect, useMemo, useRef } from "react";
import { SkillInfo } from "#/types/settings";
import { useRegistrySkills } from "#/hooks/query/use-skill-registry";

export type SlashCommandSkill = SkillInfo;

export interface SlashCommandItem {
  skill: SlashCommandSkill;
  /** The slash command string, e.g. "/pdf" */
  command: string;
}

/** Get the cursor's character offset within a contentEditable element. */
function getCursorOffset(element: HTMLElement): number {
  const selection = window.getSelection();
  if (!selection || selection.rangeCount === 0) return -1;
  const range = selection.getRangeAt(0);
  const preRange = range.cloneRange();
  preRange.selectNodeContents(element);
  preRange.setEnd(range.startContainer, range.startOffset);
  return preRange.toString().length;
}

/**
 * Slash command autocomplete in the chat input. Typing "/" lists the skills the
 * account can use: published in the registry and switched on in a scope it sees.
 */
export const useSlashCommand = (
  chatInputRef: React.RefObject<HTMLDivElement | null>,
) => {
  const { data: registry } = useRegistrySkills();
  const [isMenuOpen, setIsMenuOpen] = useState(false);
  const [filterText, setFilterText] = useState("");
  const [selectedIndex, setSelectedIndex] = useState(0);

  const slashItems = useMemo<SlashCommandItem[]>(
    () =>
      (registry ?? [])
        .filter((s) => s.published && s.bindings.some((b) => b.enabled))
        .map((s): SlashCommandItem => ({
          command: `/${s.name}`,
          skill: {
            name: s.name,
            type: "agentskills",
            source: null,
            content: s.published?.description ?? "",
            triggers: [`/${s.name}`],
          },
        })),
    [registry],
  );

  const filteredItems = useMemo(() => {
    if (!filterText) return slashItems;
    const lower = filterText.toLowerCase();
    return slashItems.filter(
      (item) =>
        item.command.toLowerCase().includes(lower) ||
        item.skill.content?.toLowerCase().includes(lower),
    );
  }, [slashItems, filterText]);

  // Refs keep the key handler reading the latest values despite batched state.
  const isMenuOpenRef = useRef(isMenuOpen);
  isMenuOpenRef.current = isMenuOpen;
  const filteredItemsRef = useRef(filteredItems);
  filteredItemsRef.current = filteredItems;
  const selectedIndexRef = useRef(selectedIndex);
  selectedIndexRef.current = selectedIndex;

  useEffect(() => {
    setSelectedIndex(0);
  }, [filterText]);

  // The range of the slash word, so selecting replaces only that part of the input.
  const slashRangeRef = useRef<{ start: number; end: number } | null>(null);

  const getSlashText = useCallback((): {
    text: string;
    start: number;
    end: number;
  } | null => {
    const element = chatInputRef.current;
    if (!element) return null;
    const text = (element.innerText || "").replace(/[\n\r]+$/, "");
    const cursor = getCursorOffset(element);
    if (cursor < 0) return null;
    const textBeforeCursor = text.slice(0, cursor);
    const match = textBeforeCursor.match(/(^|\s)(\/\S*)$/);
    if (!match) return null;
    const slashWord = match[2];
    const start = textBeforeCursor.length - slashWord.length;
    const trailing = text.slice(cursor).match(/^\S*/);
    const end = cursor + (trailing ? trailing[0].length : 0);
    return { text: slashWord.slice(1), start, end };
  }, [chatInputRef]);

  const updateSlashMenu = useCallback(() => {
    const result = getSlashText();
    if (result !== null && slashItems.length > 0) {
      setFilterText(result.text);
      slashRangeRef.current = { start: result.start, end: result.end };
      setIsMenuOpen(true);
    } else {
      setIsMenuOpen(false);
      setFilterText("");
      slashRangeRef.current = null;
    }
  }, [getSlashText, slashItems.length]);

  const selectItem = useCallback(
    (item: SlashCommandItem) => {
      const element = chatInputRef.current;
      if (!element) return;
      const slashRange = slashRangeRef.current;
      const currentText = (element.innerText || "").replace(/[\n\r]+$/, "");
      const replacement = `${item.command} `;

      if (slashRange) {
        element.textContent =
          currentText.slice(0, slashRange.start) +
          replacement +
          currentText.slice(slashRange.end);
        const cursorPos = slashRange.start + replacement.length;
        const textNode = element.firstChild;
        if (textNode) {
          const range = document.createRange();
          const sel = window.getSelection();
          const offset = Math.min(cursorPos, textNode.textContent!.length);
          range.setStart(textNode, offset);
          range.collapse(true);
          sel?.removeAllRanges();
          sel?.addRange(range);
        }
      } else {
        element.textContent = replacement;
        const range = document.createRange();
        const sel = window.getSelection();
        range.selectNodeContents(element);
        range.collapse(false);
        sel?.removeAllRanges();
        sel?.addRange(range);
      }

      setIsMenuOpen(false);
      setFilterText("");
      setSelectedIndex(0);
      slashRangeRef.current = null;
      // A native InputEvent so React's onInput fires (smartResize etc.).
      element.dispatchEvent(new InputEvent("input", { bubbles: true }));
      element.focus();
    },
    [chatInputRef],
  );

  const handleSlashKeyDown = useCallback(
    (e: React.KeyboardEvent): boolean => {
      const items = filteredItemsRef.current;
      if (!isMenuOpenRef.current || items.length === 0) return false;
      switch (e.key) {
        case "ArrowDown":
          e.preventDefault();
          setSelectedIndex((prev) => (prev < items.length - 1 ? prev + 1 : 0));
          return true;
        case "ArrowUp":
          e.preventDefault();
          setSelectedIndex((prev) => (prev > 0 ? prev - 1 : items.length - 1));
          return true;
        case "Enter":
        case "Tab": {
          const item = items[selectedIndexRef.current];
          if (!item) return false;
          e.preventDefault();
          selectItem(item);
          return true;
        }
        case "Escape":
          e.preventDefault();
          setIsMenuOpen(false);
          return true;
        case "ArrowLeft":
        case "ArrowRight":
        case "Home":
        case "End":
          setIsMenuOpen(false);
          return false;
        default:
          return false;
      }
    },
    [selectItem],
  );

  const closeMenu = useCallback(() => setIsMenuOpen(false), []);

  return {
    isMenuOpen,
    filteredItems,
    selectedIndex,
    updateSlashMenu,
    selectItem,
    handleSlashKeyDown,
    closeMenu,
  };
};
