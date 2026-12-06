import React, { useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import NexusConversationService from "#/api/nexus-conversation/nexus-conversation.api";
import { Laptop } from "lucide-react";
import { useTranslation } from "react-i18next";
import { useConversationOverviewStats } from "#/hooks/use-conversation-overview-stats";
import { useConversationId } from "#/hooks/use-conversation-id";
import { useConversationLocalStorageState } from "#/utils/conversation-local-storage";
import { useCloseOnEscape } from "#/hooks/use-close-on-escape";
import { ConversationOverviewContextMenu } from "./conversation-overview-context-menu";
import { EllipsisButton } from "#/components/features/conversation-panel/ellipsis-button";
import { Divider } from "#/ui/divider";
import { I18nKey } from "#/i18n/declaration";
import { cn } from "#/utils/utils";
import {
  CONVERSATION_OVERVIEW_SECTION,
  CONVERSATION_OVERVIEW_SECTION_GROUPS,
  isOverviewSectionPinned,
  type ConversationOverviewSection,
} from "./conversation-overview-sections";

const PANEL_CLASSNAME = cn(
  "w-full max-w-60 rounded-xl border border-border",
  "bg-surface pb-1",
);

const ROW_CLASSNAME = cn(
  "flex items-center gap-2 rounded-md px-2 py-1.5",
  "transition-colors hover:bg-contrast/5",
);

const ROW_ICON_CLASSNAME = "size-4 shrink-0 text-muted";

interface OverviewRowProps {
  icon: React.ReactNode;
  label: string;
  value: React.ReactNode;
  testId: string;
}

function OverviewRow({ icon, label, value, testId }: OverviewRowProps) {
  return (
    <li data-testid={testId} className={ROW_CLASSNAME}>
      {icon}
      <span className="min-w-0 flex-1 truncate text-sm text-foreground">
        {label}
      </span>
      <span className="max-w-1/2 shrink-0 truncate text-right text-sm text-muted">
        {value}
      </span>
    </li>
  );
}

function OverviewSectionDivider() {
  // Match dropdown/context-menu separators: `px-1` host + `inset="menu"`
  // Divider (12px slot, line bleeds into the horizontal padding).
  return (
    <div className="px-1">
      <Divider inset="menu" />
    </div>
  );
}

type OverviewPanelBlock = {
  kind: "sections";
  key: string;
  sections: ConversationOverviewSection[];
};

export function ConversationOverviewPanel() {
  const { t } = useTranslation("nexus");
  const stats = useConversationOverviewStats();
  const { conversationId } = useConversationId();
  const { state } = useConversationLocalStorageState(conversationId);
  const [showResources, setShowResources] = useState(false);
  const resources = useQuery({
    queryKey: ["conversation-resources", conversationId],
    queryFn: () => NexusConversationService.resources(conversationId),
    enabled: showResources && !!conversationId,
  });
  const [isMenuOpen, setIsMenuOpen] = useState(false);
  const menuAnchorRef = useRef<HTMLButtonElement>(null);
  useCloseOnEscape(isMenuOpen, () => setIsMenuOpen(false), menuAnchorRef);

  const isPinned = (section: ConversationOverviewSection) =>
    isOverviewSectionPinned(section, state.unpinnedOverviewSections ?? []);

  const workspaceSections = CONVERSATION_OVERVIEW_SECTION_GROUPS.flatMap(
    (group) => group.sections.filter((section) => isPinned(section)),
  );

  const panelBlocks: OverviewPanelBlock[] = [];
  if (workspaceSections.length > 0) {
    panelBlocks.push({
      kind: "sections",
      key: workspaceSections.join("-"),
      sections: workspaceSections,
    });
  }

  const renderSection = (section: ConversationOverviewSection) => {
    switch (section) {
      case CONVERSATION_OVERVIEW_SECTION.workspace:
        return (
          <OverviewRow
            key={section}
            testId="conversation-overview-workspace"
            icon={<Laptop className={ROW_ICON_CLASSNAME} />}
            label={t(I18nKey.CONVERSATION$OVERVIEW_WORKSPACE)}
            value={stats.workspaceName ?? t(I18nKey.CONVERSATION$OVERVIEW_NONE)}
          />
        );
      default: {
        const _exhaustive: never = section;
        return _exhaustive;
      }
    }
  };

  return (
    <aside
      data-testid="conversation-overview-panel"
      aria-label={t(I18nKey.CONVERSATION$OVERVIEW)}
      className={PANEL_CLASSNAME}
    >
      <div className="flex items-center justify-between px-4 pb-0.5 pt-2.5">
        <span className="text-xs font-medium text-muted">
          {t(I18nKey.CONVERSATION$OVERVIEW)}
        </span>
        <div className="relative shrink-0">
          <EllipsisButton
            ref={menuAnchorRef}
            testId="conversation-overview-ellipsis"
            onClick={() => setIsMenuOpen((open) => !open)}
            ariaLabel={t(I18nKey.COMMON$MORE_OPTIONS)}
          />
          <ConversationOverviewContextMenu
            isOpen={isMenuOpen}
            onClose={() => setIsMenuOpen(false)}
            ignoreOutsideClickRef={menuAnchorRef}
            anchorRef={menuAnchorRef}
          />
        </div>
      </div>

      {panelBlocks.map((block, blockIndex) => (
        <React.Fragment key={block.key}>
          {blockIndex > 0 ? <OverviewSectionDivider /> : null}
          <ul className="px-2">
            {block.sections.map((section) => renderSection(section))}
          </ul>
        </React.Fragment>
      ))}
      <details
        className="px-4 py-2 text-xs"
        data-testid="conversation-resource-snapshot"
        onToggle={(e) => setShowResources(e.currentTarget.open)}
      >
        <summary>{t(I18nKey.RESOURCE$SKILLS_AND_MCP)}</summary>
        {resources.isLoading && <p>{t(I18nKey.RESOURCE$LOADING_RESOURCES)}</p>}
        {resources.isError && (
          <p>{t(I18nKey.RESOURCE$COULD_NOT_LOAD_RESOURCES)}</p>
        )}
        {resources.data && (
          <ul>
            {resources.data.skills.map((s) => (
              <li key={s.version_id}>
                {t(I18nKey.RESOURCE$SKILL_NAME, { name: s.name })} ·{" "}
                {t(I18nKey.RESOURCE$VERSION_ID, { id: s.version_id })}
              </li>
            ))}
            {resources.data.mcp.map((s) => (
              <li key={s.name}>
                {t(I18nKey.RESOURCE$SERVER_NAME, { name: s.name })}{" "}
                {s.version_id &&
                  t(I18nKey.RESOURCE$VERSION_ID, { id: s.version_id })}
              </li>
            ))}
            {resources.data.mcp_skipped.map((s) => (
              <li key={s.name}>
                {t(I18nKey.RESOURCE$SERVER_NAME, { name: s.name })} · {s.reason}
              </li>
            ))}
            {!resources.data.skills.length &&
              !resources.data.mcp.length &&
              !resources.data.mcp_skipped.length && (
                <li>{t(I18nKey.CONVERSATION$OVERVIEW_NONE)}</li>
              )}
          </ul>
        )}
      </details>
    </aside>
  );
}
