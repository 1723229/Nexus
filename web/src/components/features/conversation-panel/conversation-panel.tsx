import { formatTimeDelta } from "#/utils/format-time-delta";
import { useConversationDisplayTitleState } from "#/hooks/use-conversation-display-title";
import React from "react";
import { useTranslation } from "react-i18next";
import { I18nKey } from "#/i18n/declaration";
import { useNavigation } from "#/context/navigation-context";
import { useActiveBackend } from "#/contexts/active-backend-context";
import { useBackendScopedPath } from "#/hooks/use-backend-scoped-path";
import { usePaginatedConversations } from "#/hooks/query/use-paginated-conversations";
import { useDeleteConversation } from "#/hooks/mutation/use-delete-conversation";
import { useUnifiedPauseConversation } from "#/hooks/mutation/use-unified-stop-conversation";
import { ConfirmArchiveModal } from "./confirm-archive-modal";
import { ConfirmDeleteModal } from "./confirm-delete-modal";
import { ConfirmStopModal } from "./confirm-stop-modal";
import { ExitConversationModal } from "./exit-conversation-modal";
import { useClickOutsideElement } from "#/hooks/use-click-outside-element";
import {
  SIDEBAR_RAIL_COLLAPSE_MAX_WIDTH,
  useBreakpoint,
} from "#/hooks/use-breakpoint";
import { useUpdateConversation } from "#/hooks/mutation/use-update-conversation";
import { useUpdateConversationTags } from "#/hooks/mutation/use-update-conversation-tags";
import { EditConversationTagsModal } from "./edit-conversation-tags-modal";
import {
  displayErrorToast,
  displaySuccessToast,
} from "#/utils/custom-toast-handlers";
import { isExecutionActive } from "#/utils/status";
import { ConversationPanelRow } from "./conversation-panel-row";
import { ConversationCardSkeleton } from "./conversation-card/conversation-card-skeleton";
import { CompactConversationRow } from "./compact-conversation-row";
import { BrokenConversationRow } from "./broken-conversation-row";
import { useConversationPanelPreferencesStore } from "#/stores/conversation-panel-preferences-store";
import { cn } from "#/utils/utils";
import { ConversationLayoutsMenu } from "./conversation-layouts-menu";
import { ConversationActiveTagFilters } from "./conversation-active-tag-filters";
import { useConversationProjectFilter } from "#/stores/conversation-project-filter-store";
import { ConversationPanelPinnedSection } from "./conversation-panel-pinned-section";
import { ConversationSubConversationGroup } from "./conversation-sub-conversation-group";
import {
  applyAutomationConversationFilter,
  applyTagConversationFilter,
  collectAutomationNameFacets,
  collectTagFacets,
  DEFAULT_OLDER_CONVERSATION_CUTOFF,
  filterOutPinnedConversations,
  isOlderConversationCutoff,
  nestSubConversations,
  OLDER_CONVERSATION_CUTOFF_MS,
  partitionByCutoff,
  resolvePinnedConversations,
  sortConversationsByField,
} from "./conversation-panel-list-helpers";
import { useArchivedConversationsStore } from "#/stores/archived-conversations-store";
import { usePinnedConversationsStore } from "#/stores/pinned-conversations-store";
import { useUpdateConversationTagFlags } from "#/hooks/mutation/use-update-conversation-tag-flags";
import {
  ARCHIVED_CONVERSATION_TAG_KEY,
  hasConversationTagFlag,
  PINNED_CONVERSATION_TAG_KEY,
} from "#/utils/conversation-tag-flags";
import { uniqueById } from "#/utils/unique-by-id";
import AgentServerConversationService from "#/api/conversation-service/agent-server-conversation-service.api";
import { isEffectivelyArchivedConversation } from "#/utils/conversation-archive-status";
import type { SandboxStatus } from "#/api/conversation-service/agent-server-conversation-service.types";

interface ConversationPanelProps {
  onClose?: () => void;
  /**
   * Render a minimal icon-only variant of each conversation row (used by the
   * collapsed sidebar). Each row is a single status dot with a hover preview
   * containing the full card content.
   */
  compact?: boolean;
}

const noop = () => {};

const EMPTY_PINNED_CONVERSATION_IDS: readonly string[] = [];

export function ConversationPanel({
  onClose,
  compact = false,
}: ConversationPanelProps) {
  const { t } = useTranslation("nexus");
  const { conversationId: currentConversationId, navigate } = useNavigation();
  const { backend: activeBackend } = useActiveBackend();
  const backendScopedPath = useBackendScopedPath();
  // Click-outside is only relevant in the legacy drawer mode where an
  // onClose handler is provided. When the panel is rendered inline (e.g.
  // as the always-visible conversation list pane), clicking outside should
  // not dismiss the list, so we pass a no-op callback in that case.
  const ref = useClickOutsideElement<HTMLDivElement>(onClose ?? noop);

  const [confirmDeleteModalVisible, setConfirmDeleteModalVisible] =
    React.useState(false);
  const [confirmArchiveModalVisible, setConfirmArchiveModalVisible] =
    React.useState(false);
  const [editTagsModalVisible, setEditTagsModalVisible] = React.useState(false);
  const [confirmStopModalVisible, setConfirmStopModalVisible] =
    React.useState(false);
  const [
    confirmExitConversationModalVisible,
    setConfirmExitConversationModalVisible,
  ] = React.useState(false);
  const [confirmDeleteAllVisible, setConfirmDeleteAllVisible] =
    React.useState(false);
  const [deleteAllPreparation, setDeleteAllPreparation] = React.useState<
    "loading" | "ready" | "error"
  >("loading");
  const [isDeletingAll, setIsDeletingAll] = React.useState(false);
  const projectId = useConversationProjectFilter((state) => state.projectId);
  const deleteAllRequest = React.useRef(0);

  // A confirmation belongs to the backend whose pages were enumerated.
  // External selection changes (including embedded hosts) cancel it rather
  // than carrying a destructive action into the newly selected scope.
  React.useEffect(() => {
    deleteAllRequest.current += 1;
    setConfirmDeleteAllVisible(false);
  }, [activeBackend.id, projectId]);
  const showOlderConversations = useConversationPanelPreferencesStore(
    (state) => state.showOlderConversations,
  );
  const olderConversationCutoff = useConversationPanelPreferencesStore(
    (state) => state.olderConversationCutoff,
  );
  const showArchivedConversations = useConversationPanelPreferencesStore(
    (state) => state.showArchivedConversations,
  );
  const showLlmProfiles = useConversationPanelPreferencesStore(
    (state) => state.showLlmProfiles,
  );
  const showTagsMetadata = useConversationPanelPreferencesStore(
    (state) => state.showTagsMetadata,
  );
  const showHoverMetadata = useConversationPanelPreferencesStore(
    (state) => state.showHoverMetadata,
  );
  // Below the rail breakpoint the list only renders in the mobile drawer,
  // which spans nearly the whole viewport, so a preview beside a card has no
  // room and would run off screen. Open it below the card instead, where the
  // overlay positioning keeps it inside the viewport.
  const isInMobileDrawer = useBreakpoint(SIDEBAR_RAIL_COLLAPSE_MAX_WIDTH);
  const conversationSort = useConversationPanelPreferencesStore(
    (state) => state.conversationSort,
  );
  const threadScope = useConversationPanelPreferencesStore(
    (state) => state.threadScope,
  );
  const automationFilterMode = useConversationPanelPreferencesStore(
    (state) => state.automationFilterMode,
  );
  const selectedAutomationNames = useConversationPanelPreferencesStore(
    (state) => state.selectedAutomationNames,
  );
  const selectedTagFacets = useConversationPanelPreferencesStore(
    (state) => state.selectedTagFacets,
  );
  const toggleTagFacet = useConversationPanelPreferencesStore(
    (state) => state.toggleTagFacet,
  );
  const toggleAutomationName = useConversationPanelPreferencesStore(
    (state) => state.toggleAutomationName,
  );
  const clearFilterSelections = useConversationPanelPreferencesStore(
    (state) => state.clearFilterSelections,
  );
  const [filterMenuOpen, setFilterMenuOpen] = React.useState(false);
  const [isListScrolled, setIsListScrolled] = React.useState(false);
  const filterMenuRef = useClickOutsideElement<HTMLDivElement>(() => {
    setFilterMenuOpen(false);
  });
  const [
    expandedSubConversationParentIds,
    setExpandedSubConversationParentIds,
  ] = React.useState<ReadonlySet<string>>(() => new Set());
  const [expandedPinnedPreview, setExpandedPinnedPreview] =
    React.useState(false);

  // Pin/archive state is server-side now: it rides the conversation tags
  // (`pinned` / `archived`; see `conversation-tag-flags.ts`), so the derived
  // ID sets below are computed from the loaded conversations further down,
  // once `allLoadedConversations` exists. The localStorage stores are kept
  // only as the migration source for entries written before tags existed;
  // the migration effect below replays them into tags and drains them.
  const legacyPinnedIds = usePinnedConversationsStore(
    (state) =>
      state.pinsByBackendId[activeBackend.id] ?? EMPTY_PINNED_CONVERSATION_IDS,
  );
  const unpinConversation = usePinnedConversationsStore(
    (state) => state.unpinConversation,
  );
  const legacyArchivedIds = useArchivedConversationsStore(
    (state) =>
      state.archivesByBackendId[activeBackend.id] ??
      EMPTY_PINNED_CONVERSATION_IDS,
  );
  const removeArchivedConversation = useArchivedConversationsStore(
    (state) => state.removeArchivedConversation,
  );
  const {
    mutate: updateConversationTagFlags,
    mutateAsync: migrateConversationTagFlags,
  } = useUpdateConversationTagFlags();

  // The one predicate every archived presentation reads: a row is effectively
  // archived when the user archived it, or when its runtime is missing and
  // non-resumable. List visibility, the "Archived" chip, the dimmed title, and
  // the status dot all derive from this so they cannot disagree.
  // (`sandbox_status: "ERROR"` is intentionally not archived.) Menu availability
  // is a separate concern and does not read this predicate alone.
  const isRowArchived = React.useCallback(
    (conversation: {
      id: string;
      sandbox_status?: SandboxStatus | null;
      tags?: Record<string, string> | null;
    }) =>
      isEffectivelyArchivedConversation(
        conversation.sandbox_status,
        hasConversationTagFlag(
          conversation.tags,
          ARCHIVED_CONVERSATION_TAG_KEY,
        ),
      ),
    [],
  );

  const toggleSubConversationParentExpanded = React.useCallback(
    (parentId: string) => {
      setExpandedSubConversationParentIds((prev) => {
        const next = new Set(prev);
        if (next.has(parentId)) {
          next.delete(parentId);
        } else {
          next.add(parentId);
        }
        return next;
      });
    },
    [],
  );

  // Expansion state is scoped to the loaded catalog of one backend.
  React.useEffect(() => {
    setExpandedSubConversationParentIds(new Set());
  }, [activeBackend.id]);

  const scrollContainerRef = React.useRef<HTMLDivElement>(null);

  const [selectedConversationId, setSelectedConversationId] = React.useState<
    string | null
  >(null);
  const [selectedConversationTitle, setSelectedConversationTitle] =
    React.useState<string | null>(null);
  const [openContextMenuId, setOpenContextMenuId] = React.useState<
    string | null
  >(null);

  const {
    data,
    isLoading,
    isFetched,
    hasNextPage,
    isFetching,
    isFetchingNextPage,
    fetchNextPage,
  } = usePaginatedConversations();

  // Archive-unaware collection of the loaded pages. Delete all first loads
  // every remaining page so neither pagination nor hidden rows shrink its scope.
  const allLoadedConversations = React.useMemo(() => {
    const all = data?.pages.flatMap((page) => page.items) ?? [];
    // The 10s background refetch re-fetches every loaded page with the
    // `UPDATED_AT_DESC` cursor. If a conversation's `updated_at` shifts between
    // page fetches, a later page can overlap an earlier one and surface the
    // same conversation twice. Dedupe by id (keeping the first/freshest copy)
    // so the rendered count reflects real growth and React keys stay unique.
    return uniqueById(all);
  }, [data]);

  const getTitle = useConversationDisplayTitleState();

  // Display collection: same loaded pages, with effectively-archived rows
  // (explicitly archived or missing-runtime) filtered out unless the user has
  // opted into "Show archived".
  const conversations = React.useMemo(() => {
    if (showArchivedConversations) {
      return allLoadedConversations;
    }
    return allLoadedConversations.filter(
      (conversation) => !isRowArchived(conversation),
    );
  }, [allLoadedConversations, isRowArchived, showArchivedConversations]);

  // Never hide the thread the user is currently reading: when the active
  // conversation is nested, auto-expand every loaded ancestor so the row is
  // actually reachable (a grandchild needs both its parent and grandparent
  // open). Only ever adds — a manual collapse of an inactive parent sticks.
  React.useEffect(() => {
    if (!currentConversationId) {
      return;
    }
    const conversationsById = new Map(
      conversations.map((conversation) => [conversation.id, conversation]),
    );
    const activeConversation = conversationsById.get(currentConversationId);
    const ancestorIds: string[] = [];
    const seen = new Set<string>();
    let parentId = activeConversation?.parent_conversation_id ?? null;
    while (parentId && conversationsById.has(parentId) && !seen.has(parentId)) {
      seen.add(parentId);
      ancestorIds.push(parentId);
      parentId =
        conversationsById.get(parentId)?.parent_conversation_id ?? null;
    }
    if (ancestorIds.length === 0) {
      return;
    }
    setExpandedSubConversationParentIds((prev) => {
      if (ancestorIds.every((id) => prev.has(id))) {
        return prev;
      }
      const next = new Set(prev);
      ancestorIds.forEach((id) => next.add(id));
      return next;
    });
  }, [conversations, currentConversationId]);

  // Pin/archive ID sets derive from the tags on the loaded conversations
  // (the unfiltered set, so archived-but-pinned rows still resolve and
  // pruning is unnecessary — a deleted conversation takes its tags with it).
  const pinnedIds = React.useMemo(
    () =>
      allLoadedConversations
        .filter((conversation) =>
          hasConversationTagFlag(
            conversation.tags,
            PINNED_CONVERSATION_TAG_KEY,
          ),
        )
        .map((conversation) => conversation.id),
    [allLoadedConversations],
  );
  const archivedIdSet = React.useMemo(
    () =>
      new Set(
        allLoadedConversations
          .filter((conversation) =>
            hasConversationTagFlag(
              conversation.tags,
              ARCHIVED_CONVERSATION_TAG_KEY,
            ),
          )
          .map((conversation) => conversation.id),
      ),
    [allLoadedConversations],
  );

  // Facets derive from the unfiltered list so the automation-name rows in the
  // advanced-options modal don't vanish while a narrowing selection is active.
  const automationNameFacets = React.useMemo(
    () => collectAutomationNameFacets(conversations),
    [conversations],
  );

  const automationFilteredConversations = React.useMemo(
    () =>
      applyAutomationConversationFilter(
        conversations,
        automationFilterMode,
        selectedAutomationNames,
        automationNameFacets,
      ),
    [
      automationFilterMode,
      automationNameFacets,
      conversations,
      selectedAutomationNames,
    ],
  );

  // Tag facets likewise derive from the unfiltered list so the tag rows in
  // the layouts menu don't vanish while a narrowing selection is active.
  const tagFacets = React.useMemo(
    () => collectTagFacets(conversations),
    [conversations],
  );

  // The tag filter applies after the automation filter so a conversation
  // must pass both.
  const tagFilteredConversations = React.useMemo(
    () =>
      applyTagConversationFilter(
        automationFilteredConversations,
        selectedTagFacets,
        tagFacets,
      ),
    [automationFilteredConversations, selectedTagFacets, tagFacets],
  );

  const pinnedConversations = React.useMemo(
    () => resolvePinnedConversations(pinnedIds, conversations),
    [conversations, pinnedIds],
  );

  const attemptedLegacyMigrations = React.useRef(new Set<string>());

  React.useEffect(() => {
    if (!isFetched) {
      return;
    }
    const backendId = activeBackend.id;
    const loadedById = new Map(
      allLoadedConversations.map((conversation) => [
        conversation.id,
        conversation,
      ]),
    );
    for (const conversationId of new Set([
      ...legacyPinnedIds,
      ...legacyArchivedIds,
    ])) {
      const conversation = loadedById.get(conversationId);
      const migrationKey = JSON.stringify([backendId, conversationId]);
      if (
        !conversation ||
        attemptedLegacyMigrations.current.has(migrationKey)
      ) {
        continue;
      }
      // Optimistic tag updates rerun this effect before persistence succeeds.
      // Attempt once per mount; failed entries remain available for the next load.
      attemptedLegacyMigrations.current.add(migrationKey);
      const changes: Record<string, boolean> = {};
      if (legacyPinnedIds.includes(conversationId)) {
        changes[PINNED_CONVERSATION_TAG_KEY] = true;
      }
      if (legacyArchivedIds.includes(conversationId)) {
        changes[ARCHIVED_CONVERSATION_TAG_KEY] = true;
      }
      void migrateConversationTagFlags({
        conversationId,
        currentTags: conversation.tags,
        changes,
      })
        .then(() => {
          if (changes[PINNED_CONVERSATION_TAG_KEY]) {
            unpinConversation(backendId, conversationId);
          }
          if (changes[ARCHIVED_CONVERSATION_TAG_KEY]) {
            removeArchivedConversation(backendId, conversationId);
          }
        })
        .catch(() => {
          // Keep legacy entries intact when persistence fails.
        });
    }
  }, [
    activeBackend.id,
    allLoadedConversations,
    isFetched,
    legacyArchivedIds,
    legacyPinnedIds,
    migrateConversationTagFlags,
    removeArchivedConversation,
    unpinConversation,
  ]);

  React.useEffect(() => {
    if (pinnedIds.length === 0) {
      setExpandedPinnedPreview(false);
    }
  }, [pinnedIds.length]);

  const scopedConversations = React.useMemo(() => {
    // The pinned section intentionally bypasses the automation and tag
    // filters (same exemption the thread scope has): a pin is an explicit
    // user override.
    const scopeFiltered =
      threadScope === "relevant"
        ? tagFilteredConversations.filter((c) =>
            isExecutionActive(c.execution_status),
          )
        : tagFilteredConversations;

    // In the expanded panel, pinned conversations should only appear inside
    // the dedicated pinned section.
    if (compact) {
      return scopeFiltered;
    }

    return filterOutPinnedConversations(scopeFiltered, pinnedIds);
  }, [tagFilteredConversations, compact, pinnedIds, threadScope]);

  const { recent: recentScoped, older: olderScoped } = React.useMemo(() => {
    const cutoff = isOlderConversationCutoff(olderConversationCutoff)
      ? olderConversationCutoff
      : DEFAULT_OLDER_CONVERSATION_CUTOFF;
    return partitionByCutoff(
      scopedConversations,
      OLDER_CONVERSATION_CUTOFF_MS[cutoff],
    );
  }, [olderConversationCutoff, scopedConversations]);

  // Sort the full visible set as one list. The recent/older partition is
  // still computed (it gates the "Show older" toggle and "Load more"
  // visibility), but the rendering must not use it as a visual boundary —
  // when sorting by `created`, a stale-but-recently-touched conversation
  // would otherwise land in `recent` and render above an actually-newer-
  // by-`created_at` conversation sitting in `older`.
  const sortedVisibleConversations = React.useMemo(() => {
    const visible = showOlderConversations
      ? [...recentScoped, ...olderScoped]
      : recentScoped;
    return sortConversationsByField(visible, conversationSort);
  }, [recentScoped, olderScoped, showOlderConversations, conversationSort]);

  // Chronological rows: children whose parent is loaded move under that
  // parent. Orphans stay flat (see `nestSubConversations`).
  const nestedVisibleConversations = React.useMemo(
    () => nestSubConversations(sortedVisibleConversations, conversationSort),
    [sortedVisibleConversations, conversationSort],
  );

  const compactVisibleConversations = React.useMemo(
    () =>
      sortConversationsByField(
        recentScoped.filter((conversation) =>
          isExecutionActive(conversation.execution_status),
        ),
        conversationSort,
      ),
    [conversationSort, recentScoped],
  );

  const listIsEffectivelyEmpty = sortedVisibleConversations.length === 0;

  // Attribution is exact: the automation filter step itself produced zero
  // rows out of a non-empty loaded set (not merely threadScope/older-cutoff
  // effects). Used to pick the empty-state message.
  const emptyDueToAutomationFilter =
    listIsEffectivelyEmpty &&
    automationFilterMode !== "all" &&
    conversations.length > 0 &&
    automationFilteredConversations.length === 0;

  // Same attribution for the tag filter: it produced zero rows out of what
  // the automation filter left behind.
  const emptyDueToTagFilter =
    listIsEffectivelyEmpty &&
    selectedTagFacets.length > 0 &&
    automationFilteredConversations.length > 0 &&
    tagFilteredConversations.length === 0;

  // KNOWN ISSUE (unresolved as of 2026-05-29): users still report that the
  // sidebar "Load more" sometimes requires two clicks before new conversations
  // appear. The mitigation below (dedupe by id in `conversations`, plus the
  // floor-tracking driver that keeps fetching until the visible count grows)
  // reduced but did NOT fully eliminate the symptom in manual testing. Likely
  // remaining suspects to investigate next: the agent-server cursor pagination
  // returning an overlapping/short page under `UPDATED_AT_DESC` while the 10s
  // `refetchInterval` reorders pages (see `usePaginatedConversations`), or a
  // React Query state lag where `hasNextPage`/`isFetching` settle a render
  // after the click. If you pick this up, reproduce against a backend with
  // >40 conversations and watch the `/api/conversations` cursors.
  //
  // A page may contain only filtered or overlapping rows. Continue until a visible row arrives.
  const visibleCount = sortedVisibleConversations.length;
  const [loadMoreFloor, setLoadMoreFloor] = React.useState<number | null>(null);
  const visibleCountRef = React.useRef(visibleCount);
  visibleCountRef.current = visibleCount;
  const clearLoadMoreRequest = React.useCallback(() => {
    setLoadMoreFloor(null);
  }, []);

  const requestLoadMore = React.useCallback(() => {
    if (hasNextPage) {
      setLoadMoreFloor(visibleCountRef.current);
    }
  }, [hasNextPage]);

  React.useEffect(() => {
    if (loadMoreFloor === null) {
      return;
    }
    // Goal met: the visible list grew past where it was when the user clicked.
    if (visibleCount > loadMoreFloor) {
      clearLoadMoreRequest();
      return;
    }
    // Wait for any in-flight fetch (including the background refetch) to settle
    // before evaluating `hasNextPage`; React Query may transiently clear that
    // flag while replacing the last page.
    if (isFetching || isFetchingNextPage) {
      return;
    }
    // Nothing more to fetch — stop waiting even if the list did not grow.
    if (!hasNextPage) {
      clearLoadMoreRequest();
      return;
    }
    fetchNextPage();
  }, [
    clearLoadMoreRequest,
    loadMoreFloor,
    visibleCount,
    hasNextPage,
    isFetching,
    isFetchingNextPage,
    fetchNextPage,
  ]);

  const isLoadingMore = loadMoreFloor !== null || isFetchingNextPage;

  const { mutate: deleteConversation, mutateAsync: deleteConversationAsync } =
    useDeleteConversation();
  const { mutate: pauseConversation } = useUnifiedPauseConversation();
  const { mutate: updateConversation } = useUpdateConversation();
  const { mutate: updateConversationTags } = useUpdateConversationTags();

  // The next page of conversations is loaded only via the explicit "Load
  // more" link rendered at the end of the list — there is no scroll-driven
  // pagination, which previously caused the panel to feel like it had stray
  // scrollable space at the bottom.
  const olderHidden = olderScoped.length > 0 && !showOlderConversations;
  // Compact mode also hides "Load more" — paginating into stale conversations
  // contradicts the "active only" intent of the icon rail.
  // Availability tracks backend exhaustion, never visible emptiness: a
  // client-side filter (archiving, the automation filter) can hide every row
  // of the loaded pages, and hiding the control there would strand the
  // remaining pages behind an empty-state message with no way forward.
  // `requestLoadMore`'s floor driver keeps paging until a visible row
  // appears, so a single click walks past pages that are entirely filtered.
  const showLoadMore = !!hasNextPage && !olderHidden && !compact;

  const handleDeleteProject = React.useCallback(
    (conversationId: string, title: string) => {
      setConfirmDeleteModalVisible(true);
      setSelectedConversationId(conversationId);
      setSelectedConversationTitle(title);
    },
    [],
  );

  const handleArchiveProject = React.useCallback(
    (conversationId: string, title: string) => {
      setConfirmArchiveModalVisible(true);
      setSelectedConversationId(conversationId);
      setSelectedConversationTitle(title);
    },
    [],
  );

  const handleEditTags = React.useCallback((conversationId: string) => {
    setEditTagsModalVisible(true);
    setSelectedConversationId(conversationId);
  }, []);

  const handleConfirmEditTags = React.useCallback(
    (mergedTags: Record<string, string>) => {
      if (!selectedConversationId) {
        return;
      }
      updateConversationTags(
        { conversationId: selectedConversationId, tags: mergedTags },
        {
          onSuccess: () => {
            displaySuccessToast(t(I18nKey.CONVERSATION$TAGS_UPDATED));
          },
        },
      );
    },
    [selectedConversationId, t, updateConversationTags],
  );

  // Unarchiving needs no confirmation: it restores a row the user can archive
  // again in one click, and nothing about the conversation itself changes.
  const handleUnarchiveProject = React.useCallback(
    (conversationId: string) => {
      const conversation = allLoadedConversations.find(
        (candidate) => candidate.id === conversationId,
      );
      updateConversationTagFlags({
        conversationId,
        currentTags: conversation?.tags,
        changes: { [ARCHIVED_CONVERSATION_TAG_KEY]: false },
      });
      // Drain any pre-migration localStorage entry for the same row so the
      // migration effect cannot resurrect the archive it just cleared.
      removeArchivedConversation(activeBackend.id, conversationId);
    },
    [
      activeBackend.id,
      allLoadedConversations,
      removeArchivedConversation,
      updateConversationTagFlags,
    ],
  );

  const handleTogglePin = React.useCallback(
    (conversation: (typeof allLoadedConversations)[number]) => {
      updateConversationTagFlags({
        conversationId: conversation.id,
        currentTags: conversation.tags,
        changes: {
          [PINNED_CONVERSATION_TAG_KEY]: !hasConversationTagFlag(
            conversation.tags,
            PINNED_CONVERSATION_TAG_KEY,
          ),
        },
      });
      // Same anti-resurrection drain as unarchive: a legacy pin awaiting
      // migration must not re-pin a row the user just unpinned.
      unpinConversation(activeBackend.id, conversation.id);
    },
    [activeBackend.id, unpinConversation, updateConversationTagFlags],
  );

  const handleStopConversation = React.useCallback((conversationId: string) => {
    setConfirmStopModalVisible(true);
    setSelectedConversationId(conversationId);
  }, []);

  const handleConversationTitleChange = React.useCallback(
    (conversationId: string, newTitle: string) => {
      updateConversation(
        { conversationId, newTitle },
        {
          onSuccess: () => {
            displaySuccessToast(t(I18nKey.CONVERSATION$TITLE_UPDATED));
          },
        },
      );
    },
    [t, updateConversation],
  );

  const handleConfirmDelete = () => {
    if (selectedConversationId) {
      const conversationId = selectedConversationId;
      const broken = allLoadedConversations.some(
        (conversation) =>
          conversation.id === conversationId && conversation.broken_reason,
      );
      deleteConversation(
        { conversationId },
        {
          onError: () => {
            if (broken) {
              displayErrorToast(
                t(I18nKey.CONVERSATION_PANEL$CORRUPTED_DELETE_FAILED),
              );
            }
          },
          onSuccess: () => {
            removeArchivedConversation(activeBackend.id, conversationId);
            if (conversationId === currentConversationId) {
              navigate("/conversations");
            }
          },
        },
      );
    }
  };

  const handleConfirmArchive = () => {
    if (!selectedConversationId) {
      return;
    }
    const conversation = allLoadedConversations.find(
      (candidate) => candidate.id === selectedConversationId,
    );
    // Archiving also clears the pin: an archived row leaves the pinned
    // section together with the main list.
    updateConversationTagFlags({
      conversationId: selectedConversationId,
      currentTags: conversation?.tags,
      changes: {
        [ARCHIVED_CONVERSATION_TAG_KEY]: true,
        [PINNED_CONVERSATION_TAG_KEY]: false,
      },
    });
    removeArchivedConversation(activeBackend.id, selectedConversationId);
    unpinConversation(activeBackend.id, selectedConversationId);
    if (selectedConversationId === currentConversationId) {
      navigate("/conversations");
    }
  };

  const handleConfirmStop = () => {
    if (selectedConversationId) {
      pauseConversation({
        conversationId: selectedConversationId,
      });
    }
  };

  const handleCancelDeleteAll = () => {
    if (isDeletingAll) return;
    deleteAllRequest.current += 1;
    setConfirmDeleteAllVisible(false);
  };

  const handleRequestDeleteAll = async () => {
    const request = ++deleteAllRequest.current;
    setDeleteAllPreparation("loading");
    setConfirmDeleteAllVisible(true);
    let page = data?.pages.at(-1);
    const visitedPages = new Set<string>();

    while (page?.next_page_id) {
      if (visitedPages.has(page.next_page_id)) {
        setDeleteAllPreparation("error");
        return;
      }
      visitedPages.add(page.next_page_id);
      const result = await fetchNextPage();
      if (request !== deleteAllRequest.current) return;
      if (result.isFetchNextPageError || !result.data) {
        setDeleteAllPreparation("error");
        return;
      }
      page = result.data.pages.at(-1);
    }
    setDeleteAllPreparation("ready");
  };

  const handleConfirmDeleteAll = async () => {
    if (deleteAllPreparation !== "ready" || isDeletingAll) return;
    // Every item belongs to this confirmed backend/org even if the host
    // changes selection while requests await.
    const deletionScope =
      AgentServerConversationService.createConversationDeletionScope();
    setIsDeletingAll(true);
    // Enumeration completes before confirmation. Capture that complete,
    // deduplicated set before deletes start invalidating the paginated cache.
    const idsToDelete = allLoadedConversations.map((c) => c.id);
    const results = await Promise.allSettled(
      allLoadedConversations.map(({ id: conversationId }) =>
        deleteConversationAsync({ conversationId, deletionScope }),
      ),
    );

    const deletedIds = results.flatMap((result, index) =>
      result.status === "fulfilled" ? [idsToDelete[index]] : [],
    );
    const failedCount = results.length - deletedIds.length;

    for (const conversationId of deletedIds) {
      removeArchivedConversation(activeBackend.id, conversationId);
    }

    if (
      currentConversationId !== null &&
      deletedIds.includes(currentConversationId)
    ) {
      navigate("/conversations");
    }

    if (failedCount > 0) {
      displayErrorToast(
        `${failedCount} conversation${failedCount === 1 ? "" : "s"} could not be deleted.`,
      );
    }
    setIsDeletingAll(false);
  };

  const renderConversationCard = React.useCallback(
    (
      conversation: (typeof conversations)[number],
      options?: { inPinnedSection?: boolean },
    ) => {
      const { title: displayTitle, pending: titlePending } = getTitle(
        conversation.id,
        conversation.title,
      );
      if (conversation.broken_reason) {
        return (
          <BrokenConversationRow
            key={conversation.id}
            conversation={conversation}
            onDelete={() => handleDeleteProject(conversation.id, displayTitle)}
          />
        );
      }
      const isPinned = pinnedIds.includes(conversation.id);
      // Presentation: a row looks archived when the user archived it or its
      // runtime is missing and non-resumable. This single predicate drives list
      // visibility, the chip, the dot, and the dimmed title.
      const isArchived = isRowArchived(conversation);
      // Action availability is separate from presentation. "Unarchive" is only
      // meaningful when clearing the browser-local flag actually returns the row
      // to the unarchived state, so it is offered solely for an explicitly
      // archived row whose runtime is not missing. A missing, non-resumable
      // runtime cannot be restored from this menu, so such a row offers neither
      // "Archive" nor "Unarchive", even when a stored archive flag is set.
      const explicitlyArchived = archivedIdSet.has(conversation.id);
      if (compact) {
        return (
          <CompactConversationRow
            key={conversation.id}
            conversationId={conversation.id}
            title={displayTitle}
            titlePending={titlePending}
            executionStatus={conversation.execution_status}
            sandboxStatus={conversation.sandbox_status}
            lastUpdatedAt={conversation.updated_at}
            createdAt={conversation.created_at}
            isActive={conversation.id === currentConversationId}
            onClose={onClose}
            llmModel={conversation.llm_model}
            showLlmProfiles={showLlmProfiles}
            tags={conversation.tags}
            showTags={showTagsMetadata}
            isArchived={isArchived}
          />
        );
      }
      return (
        <ConversationPanelRow
          key={conversation.id}
          conversation={conversation}
          displayTitle={displayTitle}
          titlePending={titlePending}
          timestampLabel={formatTimeDelta(
            conversation.updated_at ?? conversation.created_at,
          )}
          href={backendScopedPath(`/conversations/${conversation.id}`)}
          isActive={conversation.id === currentConversationId}
          isPinned={isPinned}
          isArchived={isArchived}
          explicitlyArchived={explicitlyArchived}
          contextMenuOpen={openContextMenuId === conversation.id}
          isInMobileDrawer={isInMobileDrawer}
          inPinnedSection={!!options?.inPinnedSection}
          allowEditTags
          showHoverMetadata={showHoverMetadata}
          showLlmProfiles={showLlmProfiles}
          showTagsMetadata={showTagsMetadata}
          onClose={onClose}
          handleDeleteProject={handleDeleteProject}
          handleArchiveProject={handleArchiveProject}
          handleUnarchiveProject={handleUnarchiveProject}
          handleStopConversation={handleStopConversation}
          handleEditTags={handleEditTags}
          handleConversationTitleChange={handleConversationTitleChange}
          handleTogglePin={handleTogglePin}
          setOpenContextMenuId={setOpenContextMenuId}
        />
      );
    },
    [
      getTitle,
      backendScopedPath,
      activeBackend.id,
      archivedIdSet,
      compact,
      currentConversationId,
      handleArchiveProject,
      handleConversationTitleChange,
      handleDeleteProject,
      handleEditTags,
      handleStopConversation,
      handleTogglePin,
      handleUnarchiveProject,
      isRowArchived,
      onClose,
      openContextMenuId,
      pinnedIds,
      showLlmProfiles,
      showTagsMetadata,
      showHoverMetadata,
      isInMobileDrawer,
    ],
  );

  // Standard layout: panel fills its slot in the sidebar; the inner scroll
  // child fills the panel and scrolls when its content overflows. Modals are
  // siblings of the scroll element and are `position: fixed`, so they don't
  // participate in the panel's scroll geometry.
  // Gate on `isLoading` / `!isFetched` (true only until the first fetch settles),
  // not `isFetching` — the latter flips back to true on every 10s background
  // refetch, causing the skeleton/empty-state to flicker when the list is empty.
  const showInitialSkeleton = isLoading || !isFetched;
  const showPinnedSection =
    !compact && !showInitialSkeleton && pinnedConversations.length > 0;
  const showEmptyState =
    isFetched &&
    !isLoading &&
    !compact &&
    listIsEffectivelyEmpty &&
    !showPinnedSection;

  const showConversationHeader = !compact;

  return (
    <div
      ref={ref}
      data-testid="conversation-panel"
      className="flex h-full min-h-0 w-full flex-col"
    >
      {showConversationHeader && (
        <div
          className={cn(
            "w-full border-b",
            isListScrolled ? "border-border" : "border-transparent",
          )}
        >
          <div
            data-testid="older-conversations-summary"
            className="relative flex min-w-0 flex-nowrap items-center gap-x-2 py-1 pl-2.5 text-muted"
          >
            <span className="min-w-0 truncate text-sm font-medium text-muted">
              {t(I18nKey.SIDEBAR$CONVERSATIONS)}
            </span>
            <div className="ml-auto flex shrink-0 items-center gap-0.5">
              <ConversationLayoutsMenu
                menuOpen={filterMenuOpen}
                setMenuOpen={setFilterMenuOpen}
                menuRef={filterMenuRef}
                tagFacets={tagFacets}
                automationNameFacets={automationNameFacets}
                totalConversationsCount={allLoadedConversations.length}
                onRequestDeleteAll={handleRequestDeleteAll}
              />
            </div>
          </div>
        </div>
      )}

      {/* Sits above the list, not inside the scroll container: a filter that
          scrolls out of view is a filter the user can't see. */}
      {!compact && (
        <ConversationActiveTagFilters
          selectedFacets={selectedTagFacets}
          onToggleFacet={toggleTagFacet}
          selectedAutomationNames={selectedAutomationNames}
          onToggleAutomationName={toggleAutomationName}
          onClearAll={clearFilterSelections}
        />
      )}

      <div
        ref={scrollContainerRef}
        data-testid="conversation-panel-list-scroll"
        onScroll={(event) => {
          setIsListScrolled(event.currentTarget.scrollTop > 0);
        }}
        className={cn(
          "flex min-h-0 flex-1 flex-col overflow-y-auto overflow-x-hidden overscroll-contain custom-scrollbar-always",
          !compact && "conversation-panel-list-scroll",
        )}
      >
        {showInitialSkeleton && <ConversationCardSkeleton compact={compact} />}

        {!compact && showEmptyState && (
          <div
            data-testid="conversation-panel-empty-state"
            className="flex min-h-0 flex-1 flex-col items-center justify-center px-4 py-8"
          >
            <p className="text-xs text-muted">
              {t(
                emptyDueToAutomationFilter
                  ? I18nKey.CONVERSATION_PANEL$NO_AUTOMATION_MATCHES
                  : emptyDueToTagFilter
                    ? I18nKey.CONVERSATION_PANEL$NO_TAG_MATCHES
                    : I18nKey.CONVERSATION$NO_CONVERSATIONS,
              )}
            </p>
          </div>
        )}

        {showPinnedSection ? (
          <ConversationPanelPinnedSection
            pinnedConversations={pinnedConversations}
            isPreviewExpanded={expandedPinnedPreview}
            onTogglePreviewExpanded={() =>
              setExpandedPinnedPreview((current) => !current)
            }
            activeConversationId={currentConversationId}
            showDivider
            renderConversationCard={(conversation) =>
              renderConversationCard(conversation, { inPinnedSection: true })
            }
          />
        ) : null}

        {!showInitialSkeleton && compact
          ? compactVisibleConversations.map((conversation) =>
              renderConversationCard(conversation),
            )
          : null}

        {!showInitialSkeleton && !compact ? (
          <div className="space-y-0.5">
            {nestedVisibleConversations.map((row) => (
              <ConversationSubConversationGroup
                key={row.conversation.id}
                conversation={row.conversation}
                subConversations={row.children}
                expandedIds={expandedSubConversationParentIds}
                onToggle={toggleSubConversationParentExpanded}
                renderParent={(parent) => renderConversationCard(parent)}
                renderChild={(child) => (
                  <div
                    key={child.id}
                    data-testid="sub-conversation-row"
                    data-conversation-id={child.id}
                  >
                    {renderConversationCard(child)}
                  </div>
                )}
              />
            ))}
          </div>
        ) : null}

        {/* Explicit "Load more" trigger. Only shown when more pages exist
            *and* the older list is currently visible (or there are no older
            conversations to begin with) — otherwise the next page would be
            populated mostly with conversations the user has chosen to hide. */}
        {showLoadMore &&
          (isLoadingMore ? (
            <div className="py-1">
              <ConversationCardSkeleton compact={compact} />
            </div>
          ) : (
            <div className="flex justify-center py-4">
              <button
                type="button"
                data-testid="load-more-conversations"
                onClick={requestLoadMore}
                className="text-xs text-muted hover:text-contrast"
              >
                {t(I18nKey.CONVERSATION$LOAD_MORE)}
              </button>
            </div>
          ))}
      </div>

      {confirmDeleteModalVisible && (
        <ConfirmDeleteModal
          onConfirm={() => {
            handleConfirmDelete();
            setConfirmDeleteModalVisible(false);
            setSelectedConversationTitle(null);
          }}
          onCancel={() => {
            setConfirmDeleteModalVisible(false);
            setSelectedConversationTitle(null);
          }}
          conversationTitle={selectedConversationTitle ?? undefined}
        />
      )}

      {confirmArchiveModalVisible && (
        <ConfirmArchiveModal
          onConfirm={() => {
            handleConfirmArchive();
            setConfirmArchiveModalVisible(false);
            setSelectedConversationTitle(null);
          }}
          onCancel={() => {
            setConfirmArchiveModalVisible(false);
            setSelectedConversationTitle(null);
          }}
          conversationTitle={selectedConversationTitle ?? undefined}
        />
      )}

      {editTagsModalVisible && (
        <EditConversationTagsModal
          // Read the complete map (including reserved/internal keys) so the
          // modal can merge user edits without dropping them; look it up in
          // the unfiltered loaded set so archived rows still resolve.
          tags={
            allLoadedConversations.find(
              (conversation) => conversation.id === selectedConversationId,
            )?.tags
          }
          onConfirm={(mergedTags) => {
            handleConfirmEditTags(mergedTags);
            setEditTagsModalVisible(false);
          }}
          onCancel={() => setEditTagsModalVisible(false)}
        />
      )}

      {confirmDeleteAllVisible && (
        <ConfirmDeleteModal
          title={t(I18nKey.CONVERSATION$CONFIRM_DELETE_ALL_TITLE)}
          description={
            deleteAllPreparation === "ready"
              ? t(I18nKey.CONVERSATION$CONFIRM_DELETE_ALL_DESC, {
                  count: allLoadedConversations.length,
                })
              : t(
                  deleteAllPreparation === "error"
                    ? I18nKey.ERROR$GENERIC
                    : I18nKey.HOME$LOADING,
                )
          }
          isConfirmDisabled={deleteAllPreparation !== "ready"}
          isPending={isDeletingAll}
          onConfirm={async () => {
            await handleConfirmDeleteAll();
            setConfirmDeleteAllVisible(false);
          }}
          onCancel={handleCancelDeleteAll}
        />
      )}

      {confirmStopModalVisible && (
        <ConfirmStopModal
          onConfirm={() => {
            handleConfirmStop();
            setConfirmStopModalVisible(false);
          }}
          onCancel={() => setConfirmStopModalVisible(false)}
        />
      )}

      {confirmExitConversationModalVisible && (
        <ExitConversationModal
          onConfirm={() => {
            onClose?.();
          }}
          onClose={() => setConfirmExitConversationModalVisible(false)}
          onCancel={() => setConfirmExitConversationModalVisible(false)}
        />
      )}
    </div>
  );
}
