import React, { useEffect, useLayoutEffect, useMemo, useRef } from "react";
import { FileText } from "lucide-react";
import { useTranslation } from "react-i18next";
import { SlashCommandItem } from "#/hooks/chat/use-slash-command";
import { I18nKey } from "#/i18n/declaration";
import styles from "../composer.module.css";

/**
 * Strip common inline Markdown syntax so descriptions render as plain text.
 * Handles: bold, italic, inline code, links, and images.
 */
export function stripMarkdown(text: string): string {
  return (
    text
      // Images: ![alt](url) → alt
      .replace(/!\[([^\]]*)\]\([^)]*\)/g, "$1")
      // Links: [text](url) → text
      .replace(/\[([^\]]*)\]\([^)]*\)/g, "$1")
      // Bold/italic: ***text***, **text**, *text*, ___text___, __text__, _text_
      .replace(/\*{3}(.+?)\*{3}/g, "$1")
      .replace(/\*{2}(.+?)\*{2}/g, "$1")
      .replace(/\*(.+?)\*/g, "$1")
      .replace(/_{3}(.+?)_{3}/g, "$1")
      .replace(/_{2}(.+?)_{2}/g, "$1")
      .replace(/_(.+?)_/g, "$1")
      // Inline code: `text` → text
      .replace(/`(.+?)`/g, "$1")
      // Strikethrough: ~~text~~ → text
      .replace(/~~(.+?)~~/g, "$1")
  );
}

/**
 * Extract a short description from skill content.
 * Tries YAML frontmatter "description:" first, then falls back
 * to the first meaningful line after headers and frontmatter.
 * Returns plain text with Markdown formatting stripped.
 */
export function getSkillDescription(content: string): string | null {
  let body = content;

  // Try to extract description from YAML frontmatter
  const frontmatterMatch = content.match(/^---\s*\n([\s\S]*?)\n---/);
  if (frontmatterMatch) {
    const descMatch = frontmatterMatch[1].match(/^description:\s*(.+)$/m);
    if (descMatch) {
      let desc = descMatch[1].trim();
      // Strip surrounding quotes from YAML values
      if (
        (desc.startsWith('"') && desc.endsWith('"')) ||
        (desc.startsWith("'") && desc.endsWith("'"))
      ) {
        desc = desc.slice(1, -1);
      }
      return stripMarkdown(desc);
    }
    // Skip frontmatter for body parsing
    body = content.slice(frontmatterMatch[0].length);
  }

  // Fall back to first meaningful line (skip headers, empty lines, frontmatter delimiters)
  const meaningful = body
    .split("\n")
    .map((line) => line.trim())
    .find((line) => line.length > 0 && !line.startsWith("#") && line !== "---");

  if (!meaningful) return null;

  // Strip Markdown first so URLs inside links don't confuse sentence detection
  const stripped = stripMarkdown(meaningful);
  const sentence = stripped.match(/^[^.!?\n]*[.!?]/);
  return sentence?.[0] || stripped;
}

interface SlashCommandMenuItemProps {
  item: SlashCommandItem;
  isSelected: boolean;
  onSelect: (item: SlashCommandItem) => void;
  onHover?: () => void;
  ref?: React.Ref<HTMLButtonElement>;
}

function SlashCommandMenuItem({
  item,
  isSelected,
  onSelect,
  onHover,
  ref,
}: SlashCommandMenuItemProps) {
  const { t } = useTranslation("nexus");
  const description = useMemo(() => {
    if ("description" in item.skill && item.skill.description) {
      return stripMarkdown(item.skill.description);
    }
    if ("content" in item.skill && item.skill.content) {
      return getSkillDescription(item.skill.content);
    }
    return null;
  }, [item.skill]);

  return (
    <button
      role="option"
      aria-selected={isSelected}
      ref={ref}
      type="button"
      className={styles.slashItem}
      tabIndex={-1}
      onMouseDown={(e) => e.preventDefault()}
      onMouseEnter={onHover}
      onClick={() => onSelect(item)}
      title={description ?? item.command}
    >
      <FileText className={styles.slashIcon} size={15} aria-hidden />
      <span className={styles.slashItemBody}>
        <strong>{item.command}</strong>
        {description && <span>{description}</span>}
      </span>
      {item.skill.origin && (
        <span className={styles.slashScope}>
          {t(
            item.skill.origin === "user"
              ? I18nKey.MCP$SCOPE_BADGE_USER
              : I18nKey.MCP$SCOPE_BADGE_GLOBAL,
          )}
        </span>
      )}
    </button>
  );
}

interface SlashCommandMenuProps {
  items: SlashCommandItem[];
  selectedIndex: number;
  onSelect: (item: SlashCommandItem) => void;
  onHover?: (index: number) => void;
}

export function SlashCommandMenu({
  items,
  selectedIndex,
  onSelect,
  onHover,
}: SlashCommandMenuProps) {
  const { t } = useTranslation("nexus");
  const itemRefs = useRef<(HTMLButtonElement | null)[]>([]);
  const menuRef = useRef<HTMLDivElement>(null);

  // OpenDesign keeps the floating list within the visible space on either
  // side of the composer. The list scrolls independently of its header.
  useLayoutEffect(() => {
    const menu = menuRef.current;
    const anchor = menu?.parentElement;
    if (!menu || !anchor) return;
    const position = () => {
      const rect = anchor.getBoundingClientRect();
      const composer = anchor.closest('[data-testid="composer-surface"]');
      const bounds = composer?.getBoundingClientRect() ?? rect;
      const above = bounds.top - 16;
      const below = window.innerHeight - bounds.bottom - 16;
      const openAbove = below < 320 && above >= below;
      menu.dataset.side = openAbove ? "above" : "below";
      menu.style.setProperty(
        "--slash-gap",
        `${8 + (openAbove ? rect.top - bounds.top : bounds.bottom - rect.bottom)}px`,
      );
      menu.style.maxHeight = `${Math.max(0, Math.min(320, openAbove ? above : below))}px`;
    };
    position();
    window.addEventListener("resize", position);
    window.addEventListener("scroll", position, true);
    return () => {
      window.removeEventListener("resize", position);
      window.removeEventListener("scroll", position, true);
    };
  }, [items.length]);

  // Keep refs array in sync with items length
  useEffect(() => {
    itemRefs.current = itemRefs.current.slice(0, items.length);
  }, [items.length]);

  // Scroll selected item into view
  useEffect(() => {
    const selectedItem = itemRefs.current[selectedIndex];
    if (selectedItem) {
      selectedItem.scrollIntoView({ block: "nearest" });
    }
  }, [selectedIndex]);

  if (items.length === 0) return null;

  return (
    <div
      ref={menuRef}
      className={styles.slashPopover}
      data-testid="slash-command-menu"
    >
      <div className={styles.slashHeader}>
        <span>
          {t(I18nKey.SKILLREG$TITLE)}{" "}
          <span className={styles.slashCount}>{items.length}</span>
        </span>
        <span className={styles.slashHint} aria-hidden>
          ↑ ↓ <kbd>Enter</kbd>
        </span>
      </div>
      <div
        className={styles.slashList}
        role="listbox"
        aria-label={t(I18nKey.CHAT_INTERFACE$COMMANDS)}
      >
        {items.map((item, index) => (
          <SlashCommandMenuItem
            key={item.command}
            item={item}
            isSelected={index === selectedIndex}
            onSelect={onSelect}
            onHover={() => onHover?.(index)}
            ref={(el) => {
              itemRefs.current[index] = el;
            }}
          />
        ))}
      </div>
    </div>
  );
}
