import { useTranslation } from "react-i18next";
import {
  CalendarClock,
  ChevronLeft,
  PanelLeftClose,
  PanelLeftOpen,
  FolderKanban,
  Plus,
  Puzzle,
} from "lucide-react";
import { NexusLogoButton } from "#/components/shared/buttons/nexus-logo-button";
import { SidebarNavLink } from "./sidebar-nav-link";
import { I18nKey } from "#/i18n/declaration";
import { cn } from "#/utils/utils";
import { CommandMenuTrigger } from "#/components/features/command-menu/command-menu-trigger";
import { AccountMenu } from "./account-menu";
import { SidebarConversationList } from "./sidebar-conversation-list";
import {
  SIDEBAR_COLLAPSE_TOGGLE_OVERLAY_CLASS,
  SIDEBAR_COLLAPSED_LOGO_WRAPPER_CLASS,
  SIDEBAR_ICON_BUTTON_CLASS,
  sidebarHeaderRowClassName,
  sidebarNavListClassName,
} from "./sidebar-layout";
import { NEW_PROJECT_PATH, PROJECTS_PATH } from "#/utils/project-paths";
import { useNavigation } from "#/context/navigation-context";
import { EXTENSIONS_PATH, MCP_PATH } from "#/utils/extension-paths";
import { useOpenNewChat } from "#/hooks/use-open-new-chat";
import { ProjectSwitcher } from "#/components/features/project-registry/project-switcher";
import { useConversationProjectFilter } from "#/stores/conversation-project-filter-store";

const ICON_SIZE = 18;
const SIDEBAR_LOGO_SIZE = 26;

export interface SidebarRailBodyProps {
  collapsed: boolean;
  showCollapseToggle: boolean;
  showMobileCloseButton?: boolean;
  onCloseMobile?: () => void;
  collapseToggleLabel: string;
  onCollapse: () => void;
  onExpand: () => void;
  showCollapsedExpandButton: boolean;
}

export function SidebarRailBody({
  collapsed,
  showCollapseToggle,
  showMobileCloseButton = false,
  onCloseMobile,
  collapseToggleLabel,
  onCollapse,
  onExpand,
  showCollapsedExpandButton,
}: SidebarRailBodyProps) {
  const { t } = useTranslation("nexus");
  const { navigate } = useNavigation();
  const { open: openNewChat, pending: checkingDraft } = useOpenNewChat();

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className={sidebarHeaderRowClassName(collapsed)}>
        <div
          className={cn(
            collapsed && showCollapseToggle
              ? SIDEBAR_COLLAPSED_LOGO_WRAPPER_CLASS
              : "flex min-w-0 shrink-0 items-center",
          )}
        >
          <div
            className={cn(
              collapsed &&
                showCollapseToggle &&
                "flex h-full w-full items-center justify-start pl-2.5 transition-opacity duration-150",
              collapsed && showCollapsedExpandButton && "opacity-0",
            )}
          >
            <NexusLogoButton
              logoWidth={SIDEBAR_LOGO_SIZE}
              logoHeight={SIDEBAR_LOGO_SIZE}
              logoClassName="max-w-none"
              className="inline-flex items-center gap-2"
              showName={!collapsed}
            />
          </div>
          {collapsed && showCollapseToggle ? (
            <button
              type="button"
              data-testid="sidebar-collapse-toggle"
              aria-pressed={collapsed}
              aria-label={collapseToggleLabel}
              onClick={onExpand}
              className={cn(
                SIDEBAR_COLLAPSE_TOGGLE_OVERLAY_CLASS,
                "focus-visible:pointer-events-auto focus-visible:bg-canvas-base focus-visible:opacity-100 focus-visible:outline-2 focus-visible:outline-contrast",
                showCollapsedExpandButton
                  ? "opacity-100 pointer-events-auto"
                  : "opacity-0 pointer-events-none",
              )}
            >
              <PanelLeftOpen size={16} />
            </button>
          ) : null}
        </div>
        {!collapsed && showCollapseToggle ? (
          <button
            type="button"
            data-testid="sidebar-collapse-toggle"
            aria-pressed={collapsed}
            aria-label={collapseToggleLabel}
            onClick={onCollapse}
            className={cn(
              "hidden md:inline-flex ml-auto",
              SIDEBAR_ICON_BUTTON_CLASS,
              "text-muted hover:text-contrast hover:bg-surface-raised",
            )}
          >
            <PanelLeftClose size={16} />
          </button>
        ) : null}
        {!collapsed && showMobileCloseButton ? (
          <button
            type="button"
            data-testid="sidebar-mobile-drawer-close"
            onClick={onCloseMobile}
            aria-label={t(I18nKey.SIDEBAR$CLOSE_MENU)}
            className={cn(
              "inline-flex ml-auto",
              SIDEBAR_ICON_BUTTON_CLASS,
              "text-muted hover:text-contrast hover:bg-surface-raised",
            )}
          >
            <ChevronLeft width={14} height={14} />
          </button>
        ) : null}
      </div>

      <ProjectSwitcher
        collapsed={collapsed}
        onSelect={(projectId) => {
          useConversationProjectFilter.getState().select(projectId);
          navigate("/conversations");
          onCloseMobile?.();
        }}
      />

      <nav className={sidebarNavListClassName}>
        <CommandMenuTrigger collapsed={collapsed} />
        <SidebarNavLink
          to="/conversations"
          end
          label={t(I18nKey.SIDEBAR$NEW_CHAT)}
          testId="sidebar-conversations-link"
          collapsed={collapsed}
          disabled={checkingDraft}
          onActivate={() => void openNewChat()}
          icon={<Plus width={ICON_SIZE} height={ICON_SIZE} />}
        />
        <SidebarNavLink
          to={EXTENSIONS_PATH}
          activePaths={[MCP_PATH]}
          label={t(I18nKey.NAV$CUSTOMIZE)}
          testId="sidebar-extensions-link"
          collapsed={collapsed}
          icon={<Puzzle width={ICON_SIZE} height={ICON_SIZE} />}
        />
        <SidebarNavLink
          to="/automations"
          label={t(I18nKey.SCHED$TITLE)}
          testId="sidebar-automations-link"
          collapsed={collapsed}
          icon={<CalendarClock width={ICON_SIZE} height={ICON_SIZE} />}
        />
        <SidebarNavLink
          to={PROJECTS_PATH}
          label={t(I18nKey.PROJ$MANAGEMENT)}
          testId="sidebar-projects-link"
          collapsed={collapsed}
          icon={<FolderKanban width={ICON_SIZE} height={ICON_SIZE} />}
          addAction={{
            label: t(I18nKey.PROJ$NEW),
            testId: "sidebar-new-project",
            onClick: () => navigate(NEW_PROJECT_PATH),
          }}
        />
      </nav>

      <SidebarConversationList collapsed={collapsed} />

      <nav className={cn(sidebarNavListClassName, "mt-auto pt-2")}>
        <AccountMenu collapsed={collapsed} />
      </nav>
    </div>
  );
}
