/**
 * Pinable rows in the conversation overview panel.
 * Persistence uses the inverse denylist `unpinnedOverviewSections`
 * (empty = all pinned), matching drawer tab pin semantics.
 */
export const CONVERSATION_OVERVIEW_SECTION = {
  workspace: "workspace",
} as const;

export type ConversationOverviewSection =
  (typeof CONVERSATION_OVERVIEW_SECTION)[keyof typeof CONVERSATION_OVERVIEW_SECTION];

export const CONVERSATION_OVERVIEW_SECTIONS: readonly ConversationOverviewSection[] =
  [CONVERSATION_OVERVIEW_SECTION.workspace];

export const VALID_CONVERSATION_OVERVIEW_SECTIONS: ReadonlySet<string> =
  new Set(CONVERSATION_OVERVIEW_SECTIONS);

/** No overview sections are hidden by default. */
export const DEFAULT_UNPINNED_OVERVIEW_SECTIONS: readonly ConversationOverviewSection[] =
  [];

/**
 * Visual groups in the panel. Dividers render between non-empty groups.
 * Workspace is the only group.
 */
export const CONVERSATION_OVERVIEW_SECTION_GROUPS: readonly {
  sections: readonly ConversationOverviewSection[];
}[] = [
  {
    sections: [CONVERSATION_OVERVIEW_SECTION.workspace],
  },
];

export function isOverviewSectionPinned(
  section: ConversationOverviewSection,
  unpinnedOverviewSections: readonly string[],
): boolean {
  return !unpinnedOverviewSections.includes(section);
}
