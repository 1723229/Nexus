import { FileText, ListTree } from "lucide-react";
import { type ReactNode, useLayoutEffect, useRef } from "react";
import { useTranslation } from "react-i18next";
import CloseIcon from "#/icons/u-close.svg?react";
import { I18nKey } from "#/i18n/declaration";
import styles from "./files-workspace.module.css";

interface FileQuickRowProps {
  /** Open file tabs only (paths the user or agent has opened). */
  openPaths: string[];
  selectedPath: string | null;
  onSelectFile: (path: string) => void;
  onCloseFile: (path: string) => void;
  /** Whether the left-hand file tree is currently visible. */
  isTreeVisible: boolean;
  /** Toggle the visibility of the left-hand file tree. */
  onToggleTree: () => void;
  /** Trailing actions (e.g. refresh), pinned to the right. */
  actions?: ReactNode;
}

/**
 * Horizontal strip of open-file tabs. A path only appears after the user or
 * agent opens it. Overflow scrolls horizontally without a visible scrollbar.
 */
export function FileQuickRow({
  openPaths,
  selectedPath,
  onSelectFile,
  onCloseFile,
  isTreeVisible,
  onToggleTree,
  actions,
}: FileQuickRowProps) {
  const { t } = useTranslation("nexus");
  const tabsRef = useRef<HTMLDivElement>(null);

  useLayoutEffect(() => {
    const tabs = tabsRef.current;
    const active = tabs?.querySelector('[aria-selected="true"]')?.parentElement;
    if (!tabs || !active) return undefined;
    const revealActiveTab = () => {
      const viewport = tabs.getBoundingClientRect();
      const tab = active.getBoundingClientRect();
      if (tab.left < viewport.left) tabs.scrollBy(tab.left - viewport.left, 0);
      else if (tab.right > viewport.right)
        tabs.scrollBy(tab.right - viewport.right, 0);
    };
    revealActiveTab();
    if (typeof ResizeObserver === "undefined") return undefined;
    const observer = new ResizeObserver(revealActiveTab);
    observer.observe(tabs);
    return () => observer.disconnect();
  }, [openPaths, selectedPath]);

  return (
    <div className={styles.strip} data-testid="file-quick-row">
      <button
        type="button"
        onClick={onToggleTree}
        data-testid="file-quick-row-tree-toggle"
        aria-pressed={isTreeVisible}
        aria-label={t(
          isTreeVisible
            ? I18nKey.FILES$HIDE_FILE_TREE
            : I18nKey.FILES$SHOW_FILE_TREE,
        )}
        title={t(
          isTreeVisible
            ? I18nKey.FILES$HIDE_FILE_TREE
            : I18nKey.FILES$SHOW_FILE_TREE,
        )}
        className={styles.tool}
      >
        <ListTree size={15} aria-hidden strokeWidth={2} />
      </button>

      {openPaths.length > 0 ? (
        <div
          ref={tabsRef}
          role="tablist"
          aria-label={t(I18nKey.COMMON$FILES)}
          className="file-strip-scrollbar-hidden flex min-h-0 min-w-0 flex-1 flex-nowrap gap-1 overflow-x-auto overflow-y-hidden overscroll-y-none p-0.5"
        >
          {openPaths.map((path) => {
            const isSelected = selectedPath === path;
            const fileName = path.split("/").pop() || path;
            return (
              <div key={path} className={`${styles.tab} group/file-tab`}>
                <button
                  type="button"
                  role="tab"
                  aria-selected={isSelected}
                  onClick={() => onSelectFile(path)}
                  title={path}
                  data-testid={`file-quick-row-item-${path}`}
                  className="flex min-h-7 min-w-0 max-w-40 cursor-pointer items-center gap-1.5 ps-2 pe-1 text-xs text-inherit"
                >
                  <FileText size={13} aria-hidden className="shrink-0" />
                  <span className="truncate">{fileName}</span>
                </button>
                <button
                  type="button"
                  data-testid={`file-quick-row-close-${path}`}
                  aria-label={t(I18nKey.FILES$CLOSE_TAB, { path })}
                  title={t(I18nKey.FILES$CLOSE_TAB, { path })}
                  className="me-1 inline-flex size-5 shrink-0 cursor-pointer items-center justify-center rounded-sm text-inherit hover:bg-contrast/10 md:opacity-0 md:group-hover/file-tab:opacity-100 md:group-focus-within/file-tab:opacity-100 [@media(pointer:coarse)]:opacity-100"
                  onClick={() => onCloseFile(path)}
                >
                  <CloseIcon width={10} height={10} aria-hidden />
                </button>
              </div>
            );
          })}
        </div>
      ) : (
        <div className="flex-1 min-w-0" />
      )}

      {actions ? (
        <div className="ml-auto shrink-0 self-center flex items-center gap-1">
          {actions}
        </div>
      ) : null}
    </div>
  );
}
