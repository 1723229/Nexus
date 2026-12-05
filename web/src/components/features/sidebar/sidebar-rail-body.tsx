import { useTranslation } from "react-i18next";
import {
  CalendarClock,
  ChevronLeft,
  ChevronRight,
  FolderKanban,
  Plus,
  Puzzle,
  Settings,
} from "lucide-react";
import { NexusLogoButton } from "#/components/shared/buttons/nexus-logo-button";
import { NavigationLink } from "#/components/shared/navigation-link";
import { SidebarCollapsedIconSlot } from "./sidebar-collapsed-icon-slot";
import { SidebarNavLink } from "./sidebar-nav-link";
import { I18nKey } from "#/i18n/declaration";
import { cn } from "#/utils/utils";
import { StyledTooltip } from "#/components/shared/buttons/styled-tooltip";
import { CommandMenuTrigger } from "#/components/features/command-menu/command-menu-trigger";
import { SignOutButton } from "#/components/features/auth/sign-out-button";
import { SidebarConversationList } from "./sidebar-conversation-list";
import {
  SIDEBAR_COLLAPSE_TOGGLE_OVERLAY_CLASS,
  SIDEBAR_COLLAPSED_LOGO_WRAPPER_CLASS,
  SIDEBAR_ICON_BUTTON_CLASS,
  SIDEBAR_ICON_SLOT_CLASS,
  sidebarHeaderRowClassName,
  sidebarNavLabelClassName,
  sidebarNavListClassName,
  sidebarNavRowClassName,
} from "./sidebar-layout";
import { NEW_PROJECT_PATH, PROJECTS_PATH } from "#/utils/project-paths";
import { useNavigation } from "#/context/navigation-context";

const ICON_SIZE = 18;
const SIDEBAR_LOGO_SIZE = 34;

export interface SidebarRailBodyProps {
  collapsed: boolean;
  showCollapseToggle: boolean;
  showMobileCloseButton?: boolean;
  onCloseMobile?: () => void;
  collapseToggleLabel: string;
  onCollapse: () => void;
  onExpand: () => void;
  showCollapsedExpandButton: boolean;
  isExtensionsActive: boolean;
  currentPath: string;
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
  isExtensionsActive,
  currentPath,
}: SidebarRailBodyProps) {
  const { t } = useTranslation("nexus");
  const { navigate } = useNavigation();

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
              className={cn(SIDEBAR_ICON_SLOT_CLASS, "overflow-visible")}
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
                showCollapsedExpandButton
                  ? "opacity-100 pointer-events-auto"
                  : "opacity-0 pointer-events-none",
              )}
            >
              <ChevronRight width={14} height={14} />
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
            <ChevronLeft width={14} height={14} />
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

      <nav className={sidebarNavListClassName(collapsed)}>
        <CommandMenuTrigger collapsed={collapsed} />
        <SidebarNavLink
          to="/conversations"
          end
          label={t(I18nKey.SIDEBAR$NEW_CHAT)}
          testId="sidebar-conversations-link"
          collapsed={collapsed}
          icon={<Plus width={ICON_SIZE} height={ICON_SIZE} />}
        />
        <SidebarNavLink
          to="/skills"
          label={t(I18nKey.NAV$CUSTOMIZE)}
          testId="sidebar-skills-link"
          collapsed={collapsed}
          forceActive={isExtensionsActive}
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
          label={t(I18nKey.PROJ$TITLE)}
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

      <nav
        className={cn(
          sidebarNavListClassName(collapsed),
          "mt-auto shrink-0 pb-2",
          !collapsed &&
            "-ml-2.5 w-[calc(100%+0.625rem)] border-t border-border pt-2 px-2.5",
        )}
      >
        <StyledTooltip content={t(I18nKey.SIDEBAR$SETTINGS)} placement="right">
          <NavigationLink
            to="/settings"
            data-testid="settings-link"
            aria-label={t(I18nKey.SIDEBAR$SETTINGS)}
            className={sidebarNavRowClassName({ collapsed })}
          >
            <SidebarCollapsedIconSlot
              active={currentPath.startsWith("/settings")}
            >
              <Settings width={ICON_SIZE} height={ICON_SIZE} />
            </SidebarCollapsedIconSlot>
            <span className={sidebarNavLabelClassName(collapsed)}>
              {t(I18nKey.SIDEBAR$SETTINGS)}
            </span>
          </NavigationLink>
        </StyledTooltip>
        {collapsed ? null : <SignOutButton />}
      </nav>
    </div>
  );
}
