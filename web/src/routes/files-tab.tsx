import {
  type CSSProperties,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { useTranslation } from "react-i18next";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import AgentServerConversationService from "#/api/conversation-service/agent-server-conversation-service.api";
import { invalidateConversationQueries } from "#/hooks/mutation/conversation-mutation-utils";
import { getApiErrorMessage } from "#/utils/api-error-message";

import { NoFileSelectedMessage } from "#/components/features/files-tab/no-file-selected-message";
import { I18nKey } from "#/i18n/declaration";
import { useFilesTabStore } from "#/stores/files-tab-store";
import { useWorkspaceFiles } from "#/hooks/query/use-workspace-files";
import { useWorkspaceFileContent } from "#/hooks/query/use-workspace-file-content";
import { useAutoRefreshFilesOnEdit } from "#/hooks/use-auto-refresh-files-on-edit";
import { useDownloadWorkspaceFile } from "#/hooks/use-download-workspace-file";
import { useOptionalConversationId } from "#/hooks/use-conversation-id";
import { useResizableDrawerWidth } from "#/hooks/use-resizable-drawer-width";
import {
  getConversationState,
  useConversationLocalStorageState,
} from "#/utils/conversation-local-storage";
import {
  useWorkspaceMutationCounter,
  withWorkspaceCacheBuster,
} from "#/stores/use-workspace-mutation-counter";
import { FileQuickRow } from "#/components/features/files-tab/file-quick-row";
import { FileTreeView } from "#/components/features/files-tab/file-tree-view";
import { FileContentViewer } from "#/components/features/files-tab/file-content-viewer";
import { SegmentedToggle } from "#/components/features/files-tab/segmented-toggle";
import { WorkspacePath } from "#/components/features/files-tab/workspace-path";
import { WorkspaceFileDiscoverySettings } from "#/components/features/files-tab/workspace-file-discovery-settings";
import type { ViewMode } from "#/components/features/files-tab/view-mode";
import {
  FILES_TAB_TREE_DEFAULT_WIDTH_PX,
  FILES_TAB_TREE_MAX_WIDTH_PX,
  FILES_TAB_TREE_MIN_WIDTH_PX,
  FILES_TAB_TREE_RESIZE_HANDLE_TEST_ID,
  FILES_TAB_TREE_WIDTH_STORAGE_KEY,
} from "#/components/features/files-tab/files-tab-tree.constants";
import { ResizeHandle } from "#/components/ui/resize-handle";
import RefreshIcon from "#/icons/u-refresh.svg?react";
import LinkExternalIcon from "#/icons/link-external.svg?react";
import DownloadIcon from "#/icons/u-download.svg?react";
import { useActiveConversation } from "#/hooks/query/use-active-conversation";
import styles from "#/components/features/files-tab/files-workspace.module.css";

/**
 * Workspace file browser. Diff/Commits live in the sibling Commits
 * conversation tab — this surface is only the file tree / content viewer.
 */
function FilesTab() {
  const { t } = useTranslation("nexus");

  // Keep the list / content caches fresh as the agent writes files.
  useAutoRefreshFilesOnEdit();

  const { data: activeConversation } = useActiveConversation();
  const workspacePath = activeConversation?.workspace?.working_dir;

  const { conversationId } = useOptionalConversationId();
  const {
    state: persistedState,
    setFilesTabContentViewMode,
    setFilesTabTreeVisible,
  } = useConversationLocalStorageState(conversationId ?? "");
  const contentViewMode = persistedState.filesTabContentViewMode;
  const isTreeVisible = persistedState.filesTabTreeVisible ?? true;
  const toggleTreeVisible = useCallback(() => {
    setFilesTabTreeVisible?.(!isTreeVisible);
  }, [isTreeVisible, setFilesTabTreeVisible]);

  const treeLayoutRef = useRef<HTMLDivElement>(null);
  const {
    drawerWidth: treeWidth,
    isDragging: isTreeResizing,
    handleMouseDown: handleTreeResizeMouseDown,
  } = useResizableDrawerWidth({
    containerRef: treeLayoutRef,
    defaultWidth: FILES_TAB_TREE_DEFAULT_WIDTH_PX,
    minWidth: FILES_TAB_TREE_MIN_WIDTH_PX,
    maxWidth: FILES_TAB_TREE_MAX_WIDTH_PX,
    storageKey: FILES_TAB_TREE_WIDTH_STORAGE_KEY,
    enabled: isTreeVisible,
    edge: "left",
  });

  const filesQuery = useWorkspaceFiles();
  const paths = useMemo(() => filesQuery.data ?? [], [filesQuery.data]);

  const storedSelectedPath = useFilesTabStore((s) => s.selectedPath);
  const selectedConversationId = useFilesTabStore(
    (s) => s.selectedConversationId,
  );
  const openPaths = useFilesTabStore((s) => s.openPaths);
  const setSelectedPath = useFilesTabStore((s) => s.setSelectedPath);
  const closeOpenPath = useFilesTabStore((s) => s.closeOpenPath);
  const hydrateForConversation = useFilesTabStore(
    (s) => s.hydrateForConversation,
  );

  // A selection is scoped to the conversation it was made in. Ignore a path
  // that belongs to a different conversation so we never try to open a file
  // that only exists in the previous conversation's workspace (issue #1350).
  const selectedPath =
    selectedConversationId === conversationId ? storedSelectedPath : null;
  const conversationOpenPaths =
    selectedConversationId === conversationId ? openPaths : [];

  // Tag every selection with the active conversation so it can't leak into
  // the next one. Opening a path also appends it to the tab strip.
  const handleSelectFile = useCallback(
    (path: string) => setSelectedPath(path, conversationId),
    [conversationId, setSelectedPath],
  );

  // Pre-fetch the selected file's content here too so the toolbar's
  // "open in new window" link can reach for its `staticUrl`. react-query
  // dedupes against `FileContentViewer`'s identical call, so this costs
  // nothing extra.
  const selectedFileContent = useWorkspaceFileContent(selectedPath);
  const mutationCounter = useWorkspaceMutationCounter((state) => state.count);
  const bumpWorkspaceMutationCounter = useWorkspaceMutationCounter(
    (state) => state.bump,
  );
  const selectedFile = selectedFileContent.data;
  const selectedFileStaticUrl = withWorkspaceCacheBuster(
    selectedFile?.staticUrl ?? null,
    mutationCounter,
  );
  const download = useDownloadWorkspaceFile();
  const downloadableFile = selectedFile ?? null;

  // Restore open tabs / selection from conversation-scoped localStorage on
  // mount and when switching conversations (survives a full page refresh).
  // Read localStorage directly — the React hook mirror can briefly hold the
  // previous conversation's state until its sync effect runs.
  useEffect(() => {
    if (!conversationId) return;
    if (selectedConversationId === conversationId) return;
    const persisted = getConversationState(conversationId);
    hydrateForConversation(
      conversationId,
      persisted.filesTabOpenPaths ?? [],
      persisted.filesTabSelectedPath ?? null,
    );
  }, [conversationId, selectedConversationId, hydrateForConversation]);

  const queryClient = useQueryClient();
  const [isRefreshing, setIsRefreshing] = useState(false);
  const sandboxStatus = activeConversation?.sandbox_status;
  const workspaceStopped =
    activeConversation?.runtime_managed &&
    (sandboxStatus === "PAUSED" || sandboxStatus === "STARTING");
  const openWorkspace = useMutation({
    mutationFn: (id: string) =>
      AgentServerConversationService.ensureRuntime(id),
    onSuccess: (_, id) => {
      invalidateConversationQueries(queryClient, id);
      bumpWorkspaceMutationCounter();
      void queryClient.invalidateQueries({ queryKey: ["workspace-files", id] });
    },
    meta: { disableToast: true },
  });
  const starting =
    sandboxStatus === "STARTING" ||
    (openWorkspace.isPending && openWorkspace.variables === conversationId);
  const refreshFiles = async () => {
    setIsRefreshing(true);
    // Bumping the counter re-keys every `workspace-file-content` query, so
    // the open file refetches, and gives the rich preview's <iframe>/<img> a
    // new `?v=` URL: the only way to make them skip a cached response.
    bumpWorkspaceMutationCounter();
    try {
      await queryClient.invalidateQueries({ queryKey: ["workspace-files"] });
    } finally {
      setIsRefreshing(false);
    }
  };

  const quickRowActions = (
    <>
      <WorkspaceFileDiscoverySettings workingDir={workspacePath?.trim()} />
      <button
        type="button"
        onClick={refreshFiles}
        disabled={isRefreshing}
        aria-label={t(I18nKey.FILES$REFRESH)}
        title={t(I18nKey.FILES$REFRESH)}
        data-testid="files-tab-refresh"
        className={styles.tool}
      >
        <RefreshIcon
          width={12.75}
          height={15}
          color="currentColor"
          className={isRefreshing ? "animate-spin" : ""}
        />
      </button>
    </>
  );

  if (workspaceStopped) {
    return (
      <main
        className={`${styles.workspace} h-full w-full`}
        data-testid="files-tab"
      >
        <WorkspacePath path={workspacePath} />
        <div className="flex flex-1 flex-col items-center justify-center gap-3 px-4 text-sm text-muted">
          <p role="status">
            {t(
              starting
                ? I18nKey.CHAT_INTERFACE$RESUMING_SANDBOX
                : I18nKey.CHAT_INTERFACE$STOPPED,
            )}
          </p>
          {conversationId && activeConversation?.can_write !== false && (
            <button
              type="button"
              className="rounded-md border border-border px-3 py-2 text-foreground disabled:opacity-60"
              data-testid="files-start-runtime"
              disabled={starting}
              onClick={() => openWorkspace.mutate(conversationId)}
            >
              {t(I18nKey.COMMON$START_RUNTIME)}
            </button>
          )}
          {openWorkspace.error &&
            openWorkspace.variables === conversationId && (
              <p role="alert" className="text-danger">
                {getApiErrorMessage(
                  openWorkspace.error,
                  t(I18nKey.CONVERSATION$OPEN_FAILED),
                )}
              </p>
            )}
        </div>
      </main>
    );
  }

  return (
    <main
      className={`${styles.workspace} h-full w-full`}
      data-testid="files-tab"
    >
      <WorkspacePath path={workspacePath} />
      {filesQuery.error && (
        <p role="alert" className="px-3 py-2 text-xs text-danger">
          {t(I18nKey.FILES$LOAD_ERROR)}
        </p>
      )}
      {filesQuery.isTruncated && (
        <p
          role="status"
          className="border-b border-border px-3 py-2 text-xs text-muted"
        >
          {t(I18nKey.FILES$DISCOVERY_TRUNCATED, { count: paths.length })}
        </p>
      )}
      {filesQuery.isLoading ? (
        <div
          role="status"
          className="flex flex-1 items-center justify-center text-sm text-muted"
        >
          {t(I18nKey.FILES$LOADING_FILES)}
        </div>
      ) : (
        <>
          <FileQuickRow
            openPaths={conversationOpenPaths}
            selectedPath={selectedPath}
            onSelectFile={handleSelectFile}
            onCloseFile={closeOpenPath}
            isTreeVisible={isTreeVisible}
            onToggleTree={toggleTreeVisible}
            actions={quickRowActions}
          />
          <div
            ref={treeLayoutRef}
            className={`${styles.body} flex min-h-0 flex-1`}
          >
            {isTreeVisible && (
              <>
                <aside
                  className={`${styles.tree} w-(--files-tab-tree-width) shrink-0 overflow-y-auto border-e border-border custom-scrollbar`}
                  data-testid="files-tab-tree"
                  style={
                    {
                      "--files-tab-tree-width": `${treeWidth}px`,
                    } as CSSProperties
                  }
                >
                  <FileTreeView
                    paths={paths}
                    selectedPath={selectedPath}
                    onSelectFile={handleSelectFile}
                  />
                </aside>
                <ResizeHandle
                  testId={FILES_TAB_TREE_RESIZE_HANDLE_TEST_ID}
                  onMouseDown={handleTreeResizeMouseDown}
                  isDragging={isTreeResizing}
                />
              </>
            )}
            <section
              className="flex min-h-0 min-w-0 flex-1 flex-col"
              data-testid="files-tab-content"
            >
              {selectedPath ? (
                <>
                  <div className={styles.toolbar}>
                    <SegmentedToggle<ViewMode>
                      ariaLabel={t(I18nKey.FILES$RICH)}
                      testId="files-tab-content-mode-toggle"
                      value={contentViewMode}
                      options={[
                        { value: "rich", label: t(I18nKey.FILES$RICH) },
                        { value: "plain", label: t(I18nKey.FILES$PLAIN) },
                      ]}
                      onChange={setFilesTabContentViewMode}
                      className={styles.mode}
                    />
                    <div className="ml-auto flex items-center gap-1">
                      {downloadableFile ? (
                        <button
                          type="button"
                          onClick={() => download.mutate(downloadableFile)}
                          disabled={download.isPending}
                          aria-label={t(I18nKey.FILES$DOWNLOAD)}
                          title={t(I18nKey.FILES$DOWNLOAD)}
                          data-testid="files-tab-download"
                          className={styles.tool}
                        >
                          <DownloadIcon width={14} height={14} />
                        </button>
                      ) : null}
                      {selectedFileStaticUrl ? (
                        <a
                          href={selectedFileStaticUrl}
                          target="_blank"
                          rel="noopener noreferrer"
                          aria-label={t(I18nKey.FILES$OPEN_IN_NEW_WINDOW)}
                          title={t(I18nKey.FILES$OPEN_IN_NEW_WINDOW)}
                          data-testid="files-tab-open-in-new-window"
                          className={styles.tool}
                        >
                          <LinkExternalIcon width={14} height={14} />
                        </a>
                      ) : null}
                    </div>
                  </div>
                  <div className={styles.preview}>
                    <FileContentViewer
                      path={selectedPath}
                      viewMode={contentViewMode}
                    />
                  </div>
                </>
              ) : (
                <div className={`${styles.preview} mt-2`}>
                  <NoFileSelectedMessage />
                </div>
              )}
            </section>
          </div>
        </>
      )}
    </main>
  );
}

export default FilesTab;
