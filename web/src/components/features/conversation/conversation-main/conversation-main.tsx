import { useEffect, useState, type ReactNode } from "react";
import { cn } from "#/utils/utils";
import { ChatInterfaceWrapper } from "./chat-interface-wrapper";
import { ConversationTabContent } from "../conversation-tabs/conversation-tab-content/conversation-tab-content";
import { ConversationNameWithStatus } from "../conversation-name-with-status";
import { ConversationTabs } from "../conversation-tabs/conversation-tabs";
import { ResizeHandle } from "../../../ui/resize-handle";
import { useResizablePanels } from "#/hooks/use-resizable-panels";
import { useConversationStore } from "#/stores/conversation-store";
import { useConversationId } from "#/hooks/use-conversation-id";
import {
  useBreakpoint,
  SIDEBAR_RAIL_COLLAPSE_MAX_WIDTH,
} from "#/hooks/use-breakpoint";
import { SidebarMobileMenuToggle } from "#/components/features/sidebar/sidebar-mobile-menu-toggle";
import { useSidebarMobileNavOptional } from "#/components/features/sidebar/sidebar-mobile-nav-context";
import { useLeftEdgeSwipe } from "#/hooks/use-left-edge-swipe";

function getDesktopTabPanelClass(isRightPanelShown: boolean) {
  return isRightPanelShown
    ? "translate-x-0 opacity-100"
    : "w-0 translate-x-full opacity-0";
}

export function ConversationMain({ children }: { children?: ReactNode } = {}) {
  const { conversationId } = useConversationId();
  const isMobile = useBreakpoint();
  const isSidebarRailHidden = useBreakpoint(SIDEBAR_RAIL_COLLAPSE_MAX_WIDTH);
  const mobileNav = useSidebarMobileNavOptional();
  // Where the rail is hidden, a rightward swipe from the chat's left third
  // opens the drawer as a one-handed alternative to the header menu button.
  const chatEdgeSwipeHandlers = useLeftEdgeSwipe({
    enabled: isSidebarRailHidden && mobileNav !== null,
    onSwipe: () => mobileNav?.open(),
  });
  const { isRightPanelShown } = useConversationStore();
  const [openedTabConversationId, setOpenedTabConversationId] = useState<
    string | null
  >(null);
  const shouldMountTabs =
    !children &&
    (isRightPanelShown || openedTabConversationId === conversationId);

  // Keep an opened panel mounted when collapsed, but defer it in the next chat.
  useEffect(() => {
    setOpenedTabConversationId((previous) =>
      !isMobile && isRightPanelShown
        ? conversationId
        : previous === conversationId
          ? previous
          : null,
    );
  }, [conversationId, isMobile, isRightPanelShown]);
  const { leftWidth, rightWidth, isDragging, containerRef, handleMouseDown } =
    useResizablePanels({
      defaultLeftWidth: 50,
      minLeftWidth: 30,
      maxLeftWidth: 80,
      storageKey: "desktop-layout-panel-width",
    });

  return (
    <div
      className={cn(
        isMobile
          ? "relative min-h-0 flex-1 flex flex-col"
          : "h-full flex flex-col overflow-hidden",
      )}
    >
      <div
        ref={containerRef}
        className={cn(
          "flex flex-1 overflow-hidden",
          isMobile ? "flex-col" : "transition-all duration-300 ease-in-out",
        )}
        // transition toggled at runtime based on drag state
        style={
          !isMobile
            ? { transitionProperty: isDragging ? "none" : "all" }
            : undefined
        }
      >
        {/* Chat Panel - always mounted, styled differently for mobile/desktop.
            Owns its own header (name + status) and gets bottom padding so the
            chat input doesn't slam the floor. */}
        <div
          data-testid="conversation-chat-panel"
          {...chatEdgeSwipeHandlers}
          className={cn(
            "flex flex-col bg-canvas-base overflow-hidden",
            // The browser keeps vertical scrolling, zoom and nested horizontal
            // scrollers; horizontal page pans (Chrome's swipe-back) would
            // otherwise claim the edge swipe.
            isSidebarRailHidden && "touch-pan-y touch-pinch-zoom",
            isMobile
              ? "flex-1"
              : cn(
                  "min-w-0",
                  "transition-panel-width duration-300 ease-in-out",
                ),
          )}
          // panel width computed at runtime by resize hook; transition toggled by drag state
          style={
            !isMobile
              ? {
                  width: isRightPanelShown ? `${leftWidth}%` : "100%",
                  transitionProperty: isDragging ? "none" : "width",
                }
              : undefined
          }
        >
          <div
            data-testid="chat-pane-header"
            className={cn(
              "flex h-10 min-h-10 shrink-0 items-center",
              isSidebarRailHidden && "h-12 min-h-12 gap-2 pl-2.5",
            )}
          >
            {isSidebarRailHidden ? <SidebarMobileMenuToggle /> : null}
            <div className="min-w-0 flex-1" inert={!!children}>
              <ConversationNameWithStatus />
            </div>
          </div>
          <div className="flex-1 min-h-0 flex flex-col">
            <ChatInterfaceWrapper
              pendingContent={children}
              isRightPanelShown={!isMobile && isRightPanelShown}
            />
          </div>
        </div>

        {/* Resize Handle - only shown on desktop when right panel is visible */}
        {!isMobile && isRightPanelShown && (
          <ResizeHandle onMouseDown={handleMouseDown} isDragging={isDragging} />
        )}

        {/* Right panel: desktop side drawer. Mobile opens Files/Tools via /panel route. */}
        {!isMobile && (
          <div
            data-testid="conversation-right-panel"
            className={cn(
              "transition-all duration-300 ease-in-out overflow-hidden",
              getDesktopTabPanelClass(isRightPanelShown),
            )}
            style={{
              width: isRightPanelShown ? `${rightWidth}%` : "0%",
              transitionProperty: isDragging ? "opacity, transform" : "all",
            }}
          >
            <div className="flex h-full w-full flex-col">
              <div className="relative flex flex-col flex-1 min-h-0 bg-surface overflow-hidden border-l border-border">
                {shouldMountTabs ? (
                  <>
                    <div
                      data-testid="tabs-pane-header"
                      className="flex shrink-0 flex-col border-b border-border"
                    >
                      <ConversationTabs isPanelResizing={isDragging} />
                    </div>
                    <div className="flex-1 min-h-0 flex flex-col">
                      <ConversationTabContent />
                    </div>
                  </>
                ) : null}
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
