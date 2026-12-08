import { useState, useCallback, useEffect, useMemo, useRef } from "react";
import { SkillInfo } from "#/types/settings";
import { useRegistrySkills } from "#/hooks/query/use-skill-registry";
import type { Skill } from "#/api/skill-registry/skill-registry.api";
import NexusConversationService from "#/api/nexus-conversation/nexus-conversation.api";
import { useQuery } from "@tanstack/react-query";
import { useOptionalConversationId } from "#/hooks/use-conversation-id";
import styles from "#/components/features/chat/composer.module.css";

export type SlashCommandSkill = SkillInfo;

export interface SlashCommandItem {
  skill: SlashCommandSkill;
  /** The slash command string, e.g. "/pdf" */
  command: string;
}

function effectiveSkills(registry: Skill[]) {
  const personal = new Map(
    registry.flatMap((skill) =>
      skill.bindings
        .filter((binding) => binding.scope === "user")
        .map((binding) => [binding.name, { skill, binding }] as const),
    ),
  );
  const effective = new Map<string, Skill>();
  for (const skill of registry) {
    if (!skill.published) continue;
    for (const binding of skill.bindings) {
      const override = personal.get(binding.name);
      if (override && !override.binding.enabled) continue;
      if (binding.scope === "global" && override?.skill.published) continue;
      if (binding.enabled) effective.set(binding.name, skill);
    }
  }
  return [...effective.values()];
}

/** Get the cursor's character offset within a contentEditable element. */
function getCursorOffset(element: HTMLElement): number {
  const selection = window.getSelection();
  if (!selection || selection.rangeCount === 0) return -1;
  const range = selection.getRangeAt(0);
  if (!element.contains(range.startContainer)) return -1;
  const preRange = range.cloneRange();
  preRange.selectNodeContents(element);
  preRange.setEnd(range.startContainer, range.startOffset);
  // Range.toString() omits the line breaks inserted by contentEditable blocks.
  const prefix = document.createElement("div");
  prefix.append(preRange.cloneContents());
  if (prefix.querySelector("div,br,p")) {
    for (const br of prefix.querySelectorAll("br")) br.replaceWith("\n");
    for (const block of prefix.querySelectorAll("div,p")) {
      if (block.previousSibling) block.before("\n");
    }
    return (prefix.textContent ?? "").length;
  }
  return preRange.toString().length;
}

/** The tag's text is also the wire representation and the saved draft. */
function renderSkillTags(
  element: HTMLElement,
  text: string,
  commands: Set<string>,
) {
  const fragment = document.createDocumentFragment();
  let offset = 0;
  for (const match of text.matchAll(/(^|\s)(\/\S+)/g)) {
    const command = match[2];
    if (!commands.has(command)) continue;
    const start = match.index! + match[1].length;
    fragment.append(text.slice(offset, start));
    const tag = document.createElement("span");
    tag.className = styles.inlineSkill;
    tag.setAttribute("contenteditable", "false");
    tag.dataset.testid = "inline-skill-tag";
    tag.title = command;
    tag.textContent = command;
    fragment.append(tag);
    offset = start + command.length;
  }
  fragment.append(text.slice(offset));
  element.replaceChildren(fragment);
}

function placeCursor(element: HTMLElement, offset: number) {
  const selection = window.getSelection();
  if (!selection) return;
  const range = document.createRange();
  let remaining = offset;
  for (const node of element.childNodes) {
    const length = node.textContent?.length ?? 0;
    if (remaining <= length) {
      if (node.nodeType === Node.TEXT_NODE) range.setStart(node, remaining);
      else if (remaining === 0) range.setStartBefore(node);
      else range.setStartAfter(node);
      range.collapse(true);
      selection.removeAllRanges();
      selection.addRange(range);
      return;
    }
    remaining -= length;
  }
  range.selectNodeContents(element);
  range.collapse(false);
  selection.removeAllRanges();
  selection.addRange(range);
}

/**
 * Slash command autocomplete in the chat input. Typing "/" lists the skills the
 * account can use: published in the registry and switched on in a scope it sees.
 */
export const useSlashCommand = (
  chatInputRef: React.RefObject<HTMLDivElement | null>,
) => {
  const { data: registry } = useRegistrySkills();
  const { conversationId } = useOptionalConversationId();
  const { data: resources } = useQuery({
    queryKey: ["conversation-resources", conversationId],
    queryFn: () => NexusConversationService.resources(conversationId!),
    enabled: !!conversationId,
  });
  const [isMenuOpen, setIsMenuOpen] = useState(false);
  const [filterText, setFilterText] = useState("");
  const [selectedIndex, setSelectedIndex] = useState(0);

  const slashItems = useMemo<SlashCommandItem[]>(() => {
    if (conversationId) {
      return (resources?.skills ?? []).map((s) => ({
        command: `/${s.name}`,
        skill: {
          name: s.name,
          type: "agentskills",
          source: null,
          origin: s.scope === "user" ? "user" : "public",
          content:
            registry?.find(
              (entry) =>
                entry.id === s.skill_id && entry.published?.id === s.version_id,
            )?.published?.description ?? "",
        },
      }));
    }
    return effectiveSkills(registry ?? []).map((s): SlashCommandItem => ({
      command: `/${s.name}`,
      skill: {
        name: s.name,
        type: "agentskills",
        source: null,
        origin: s.bindings.some((b) => b.scope === "user") ? "user" : "public",
        content: s.published?.description ?? "",
        triggers: [`/${s.name}`],
      },
    }));
  }, [registry, conversationId, resources]);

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

  const restoreTags = useCallback(() => {
    const element = chatInputRef.current;
    if (
      !element ||
      !slashItems.length ||
      element.querySelector('[data-testid="inline-skill-tag"]')
    )
      return;
    const text = element.innerText || element.textContent || "";
    const commands = new Set(slashItems.map((item) => item.command));
    if (
      !Array.from(text.matchAll(/(^|\s)(\/\S+)/g)).some((match) =>
        commands.has(match[2]),
      )
    )
      return;
    const cursor = getCursorOffset(element);
    renderSkillTags(element, text, commands);
    if (cursor >= 0) placeCursor(element, cursor);
  }, [chatInputRef, slashItems]);

  const selectItem = useCallback(
    (item: SlashCommandItem) => {
      const element = chatInputRef.current;
      if (!element) return;
      const slashRange = slashRangeRef.current;
      const currentText = (element.innerText || "").replace(/[\n\r]+$/, "");
      const replacement = `${item.command} `;

      const text = slashRange
        ? currentText.slice(0, slashRange.start) +
          replacement +
          currentText.slice(slashRange.end)
        : replacement;
      const commands = new Set(
        Array.from(
          element.querySelectorAll('[data-testid="inline-skill-tag"]'),
          (tag) => tag.textContent!,
        ),
      );
      commands.add(item.command);
      renderSkillTags(element, text, commands);
      element.focus();
      placeCursor(element, (slashRange?.start ?? 0) + replacement.length);

      setIsMenuOpen(false);
      setFilterText("");
      setSelectedIndex(0);
      slashRangeRef.current = null;
      // A native InputEvent so React's onInput fires (smartResize etc.).
      element.dispatchEvent(new InputEvent("input", { bubbles: true }));
    },
    [chatInputRef],
  );

  const handleSlashKeyDown = useCallback(
    (e: React.KeyboardEvent): boolean => {
      const items = filteredItemsRef.current;
      if (!isMenuOpenRef.current) return false;
      if (e.key === "Escape") {
        e.preventDefault();
        setIsMenuOpen(false);
        return true;
      }
      if (items.length === 0) return false;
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
    restoreTags,
    setSelectedIndex,
  };
};
