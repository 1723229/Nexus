import type React from "react";
import { useTranslation } from "react-i18next";
import { useClickOutsideElement } from "#/hooks/use-click-outside-element";
import { ContextMenu } from "#/ui/context-menu";
import { ContextMenuListItem } from "../context-menu/context-menu-list-item";
import { Divider } from "#/ui/divider";
import { I18nKey } from "#/i18n/declaration";

import ToolsIcon from "#/icons/u-tools.svg?react";
import { ToolsContextMenuIconText } from "./tools-context-menu-icon-text";
import { ArchivedDisabledTooltip } from "../context-menu/archived-disabled-tooltip";
import { useIsArchivedConversation } from "#/hooks/use-is-archived-conversation";

interface ToolsContextMenuProps {
  onClose: () => void;
  onShowAgentTools: (event: React.MouseEvent<HTMLButtonElement>) => void;
  shouldShowAgentTools?: boolean;
  /** Actions shown below the agent metadata item, when present. */
  footerActions?: {
    testId: string;
    icon: React.ReactNode;
    label: string;
    onClick: () => void;
  }[];
}

export function ToolsContextMenu({
  onClose,
  onShowAgentTools,
  shouldShowAgentTools = true,
  footerActions = [],
}: ToolsContextMenuProps) {
  const { t } = useTranslation("nexus");
  const isArchivedConversation = useIsArchivedConversation();
  const ref = useClickOutsideElement<HTMLUListElement>(onClose);

  return (
    <ContextMenu
      ref={ref}
      testId="tools-context-menu"
      position="top"
      alignment="left"
      className="tools-menu-offset mb-2 bottom-full overflow-visible min-w-50"
    >
      {/* Show Agent Tools and Metadata - Only show if system message is available */}
      {shouldShowAgentTools && (
        <ArchivedDisabledTooltip isDisabled={isArchivedConversation}>
          <ContextMenuListItem
            testId="show-agent-tools-button"
            onClick={onShowAgentTools}
            isDisabled={isArchivedConversation}
          >
            <ToolsContextMenuIconText
              icon={<ToolsIcon width={16} height={16} />}
              text={t(I18nKey.BUTTON$SHOW_AGENT_TOOLS_AND_METADATA)}
            />
          </ContextMenuListItem>
        </ArchivedDisabledTooltip>
      )}

      {shouldShowAgentTools && footerActions.length > 0 && (
        <Divider inset="menu" />
      )}
      {footerActions.map((action) => (
        <ContextMenuListItem
          key={action.testId}
          testId={action.testId}
          onClick={(event) => {
            event.preventDefault();
            event.stopPropagation();
            action.onClick();
            onClose();
          }}
        >
          <ToolsContextMenuIconText icon={action.icon} text={action.label} />
        </ContextMenuListItem>
      ))}
    </ContextMenu>
  );
}
