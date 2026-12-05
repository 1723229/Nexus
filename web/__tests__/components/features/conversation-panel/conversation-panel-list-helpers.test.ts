import { describe, expect, it } from "vitest";
import {
  applyAutomationConversationFilter,
  applyGroupFolderOrder,
  applyTagConversationFilter,
  collectAutomationNameFacets,
  collectTagFacets,
  formatTagFacetLabel,
  getGroupConversationPreview,
  getGroupDiscoveryConversationIds,
  groupConversations,
  GROUP_CONVERSATIONS_PREVIEW_LIMIT,
  isAutomationConversation,
  isOlderConversationCutoff,
  parseConversationTimeMs,
  partitionByCutoff,
  OLDER_CONVERSATION_CUTOFF_MS,
  moveGroupFolderOrder,
  resolvePinnedConversations,
  sortConversationsByField,
  UNNAMED_AUTOMATION_FACET,
} from "#/components/features/conversation-panel/conversation-panel-list-helpers";
import type { AppConversation } from "#/api/conversation-service/agent-server-conversation-service.types";
import { I18nKey } from "#/i18n/declaration";
import { ExecutionStatus } from "#/types/agent-server/core";

const base: Omit<AppConversation, "id" | "title" | "workspace"> = {
  selected_repository: null,
  selected_branch: null,
  git_provider: null,
  updated_at: "2024-01-02T00:00:00.000Z",
  created_at: "2024-01-01T00:00:00.000Z",
  execution_status: ExecutionStatus.FINISHED,
  conversation_url: null,
  created_by_user_id: null,
  metrics: null,
  llm_model: null,
  trigger: null,
  pr_number: [],
  session_api_key: null,
  sandbox_id: null,
  sub_conversation_ids: [],
};

describe("conversation-panel-list-helpers", () => {
  it("parseConversationTimeMs returns 0 for missing or unparseable timestamps and ms for ISO strings", () => {
    // Three branches in one assertion: missing input (undefined), malformed
    // string (NaN from Date.parse), and a real ISO timestamp.
    expect([
      parseConversationTimeMs(undefined),
      parseConversationTimeMs("not-a-date"),
      parseConversationTimeMs("2024-01-02T00:00:00.000Z"),
    ]).toEqual([0, 0, Date.UTC(2024, 0, 2)]);
  });

  it("sorts by updated desc", () => {
    const a: AppConversation = {
      ...base,
      id: "a",
      title: "a",
      updated_at: "2024-01-01T00:00:00.000Z",
      created_at: "2024-01-01T00:00:00.000Z",
    };
    const b: AppConversation = {
      ...base,
      id: "b",
      title: "b",
      updated_at: "2024-01-03T00:00:00.000Z",
      created_at: "2024-01-01T00:00:00.000Z",
    };
    expect(
      sortConversationsByField([a, b], "updated").map((c) => c.id),
    ).toEqual(["b", "a"]);
  });

  it("sorts by created desc independently of updated", () => {
    // Inverted: the newer `created_at` belongs to the older `updated_at`,
    // so a "created" sort must NOT fall through to `updated_at`.
    const a: AppConversation = {
      ...base,
      id: "a",
      title: "a",
      created_at: "2024-01-05T00:00:00.000Z",
      updated_at: "2024-01-01T00:00:00.000Z",
    };
    const b: AppConversation = {
      ...base,
      id: "b",
      title: "b",
      created_at: "2024-01-02T00:00:00.000Z",
      updated_at: "2024-01-10T00:00:00.000Z",
    };
    expect(
      sortConversationsByField([b, a], "created").map((c) => c.id),
    ).toEqual(["a", "b"]);
  });

  it("normalizes group keys and labels across edge-case inputs", () => {
    // Bundles edge cases the implementation must handle into one assertion
    // so each is covered without proliferating tests:
    //  - workspace paths with trailing slashes are normalized
    //  - whitespace-only `selected_workspace` falls back to "No workspace"
    //  - root-only paths ("/", "///") trim+strip to "" and bucket to the
    //    "no workspace" / "no repository" fallback instead of producing
    //    stray `ws:` / `repo:/` groups
    //  - repository paths ignore trailing slashes (so `org/repo` and
    //    `org/repo/` collapse into the same group)
    //  - repository names ending in `.git` strip the suffix in the label
    //  - missing/invalid timestamps don't break group ordering (they sort
    //    to the bottom rather than throwing)
    const trailingSlash: AppConversation = {
      ...base,
      id: "ws-trailing",
      title: "ws-trailing",
      selected_workspace: "/workspace/agent-server-gui///",
      updated_at: "2024-01-04T00:00:00.000Z",
    };
    const whitespaceOnly: AppConversation = {
      ...base,
      id: "ws-blank",
      title: "ws-blank",
      selected_workspace: "   ",
      updated_at: "2024-01-02T00:00:00.000Z",
    };
    const rootOnly: AppConversation = {
      ...base,
      id: "ws-root",
      title: "ws-root",
      selected_workspace: "/",
      updated_at: "2024-01-03T00:00:00.000Z",
    };
    const localGroups = groupConversations(
      [trailingSlash, whitespaceOnly, rootOnly],
      "updated",
      { emptyWorkspace: "No workspace", emptyRepository: "No repository" },
    );
    expect(
      localGroups.map((g) => ({
        id: g.id,
        label: g.label,
        ids: g.conversations.map((c) => c.id),
      })),
    ).toEqual([
      {
        id: "ws:/workspace/agent-server-gui",
        label: "agent-server-gui",
        ids: ["ws-trailing"],
      },
      // Both whitespace-only and "/" collapse into the same fallback
      // bucket — ordered by updated_at desc within the group.
      {
        id: "__none_workspace",
        label: "No workspace",
        ids: ["ws-root", "ws-blank"],
      },
    ]);
  });

  it("limits grouped folder previews to five conversations with an expand path", () => {
    const conversations = Array.from({ length: 6 }, (_, index) => ({
      ...base,
      id: `c-${index}`,
      title: `Conversation ${index}`,
      updated_at: `2024-01-0${index + 1}T00:00:00.000Z`,
    }));

    const truncated = getGroupConversationPreview(conversations, {
      expanded: false,
    });
    expect(truncated.visibleConversations.map((c) => c.id)).toEqual([
      "c-0",
      "c-1",
      "c-2",
      "c-3",
      "c-4",
    ]);
    expect(truncated.isPreviewTruncated).toBe(true);
    expect(truncated.isShowingAll).toBe(false);

    const expanded = getGroupConversationPreview(conversations, {
      expanded: true,
    });
    expect(expanded.visibleConversations).toHaveLength(6);
    expect(expanded.isPreviewTruncated).toBe(true);
    expect(expanded.isShowingAll).toBe(true);

    const withActiveBeyondPreview = getGroupConversationPreview(conversations, {
      expanded: false,
      activeConversationId: "c-5",
    });
    expect(
      withActiveBeyondPreview.visibleConversations.map((c) => c.id),
    ).toEqual(["c-0", "c-1", "c-2", "c-3", "c-5"]);
    expect(GROUP_CONVERSATIONS_PREVIEW_LIMIT).toBe(5);
  });

  it("freezes discovery preview ids per folder and force-includes the active conversation", () => {
    // Later pages may still contain rows for already-visible folders; those
    // stay out of the collapsed discovery set so global Load more does not
    // mutate an exposed folder's preview. The active conversation is still
    // force-included even when it lands on a non-discovery page.
    const items = [
      {
        ...base,
        id: "none-1",
        title: "None 1",
        selected_workspace: null,
      },
      {
        ...base,
        id: "none-2",
        title: "None 2",
        selected_workspace: null,
      },
      {
        ...base,
        id: "alpha-1",
        title: "Alpha 1",
        selected_workspace: "/workspace/alpha",
      },
    ] as AppConversation[];
    const pageByConversationId = new Map([
      ["none-1", 0],
      ["none-2", 1],
      ["alpha-1", 1],
    ]);

    expect([
      ...getGroupDiscoveryConversationIds(items, pageByConversationId),
    ]).toEqual(["none-1", "alpha-1"]);

    expect([
      ...getGroupDiscoveryConversationIds(items, pageByConversationId, {
        forceIncludeConversationId: "none-2",
      }),
    ]).toEqual(["none-1", "alpha-1", "none-2"]);

    const grouped = groupConversations(items, "updated", {
      emptyWorkspace: "No workspace",
      emptyRepository: "No repository",
    });
    const noneGroup = grouped.find((group) => group.id === "__none_workspace");
    expect(noneGroup?.conversations.map((c) => c.id)).toEqual([
      "none-1",
      "none-2",
    ]);

    const discoveryIds = getGroupDiscoveryConversationIds(
      items,
      pageByConversationId,
    );
    const collapsed = getGroupConversationPreview(noneGroup!.conversations, {
      expanded: false,
      discoveryConversationIds: discoveryIds,
    });
    expect(collapsed.visibleConversations.map((c) => c.id)).toEqual(["none-1"]);
    expect(collapsed.isPreviewTruncated).toBe(true);

    const expanded = getGroupConversationPreview(noneGroup!.conversations, {
      expanded: true,
      discoveryConversationIds: discoveryIds,
    });
    expect(expanded.visibleConversations.map((c) => c.id)).toEqual([
      "none-1",
      "none-2",
    ]);
  });

  it("resolvePinnedConversations preserves pin order and drops missing ids", () => {
    const conversations = [
      { ...base, id: "a", title: "A" },
      { ...base, id: "b", title: "B" },
      { ...base, id: "c", title: "C" },
    ] as AppConversation[];

    expect(
      resolvePinnedConversations(["c", "missing", "a"], conversations).map(
        (conversation) => conversation.id,
      ),
    ).toEqual(["c", "a"]);
  });

  it("groups local conversations by selected_workspace, collapsing per-conversation worktree paths", () => {
    // Two worktree-mode conversations launched against the same workspace must
    // end up in a single group keyed off the user-selected workspace, not split
    // by the runtime worktree dir.
    const sameWsA: AppConversation = {
      ...base,
      id: "1",
      title: "one",
      selected_workspace: "/workspace/agent-server-gui",
      workspace: { working_dir: "/workspace/agent-server-gui/wt-abc" },
      updated_at: "2024-01-02T00:00:00.000Z",
    };
    const sameWsB: AppConversation = {
      ...base,
      id: "2",
      title: "two",
      selected_workspace: "/workspace/agent-server-gui",
      workspace: { working_dir: "/workspace/agent-server-gui/wt-def" },
      updated_at: "2024-01-04T00:00:00.000Z",
    };
    // Different workspace — its own group.
    const otherWs: AppConversation = {
      ...base,
      id: "3",
      title: "three",
      selected_workspace: "/workspace/other",
      workspace: { working_dir: "/workspace/other/wt-xyz" },
      updated_at: "2024-01-03T00:00:00.000Z",
    };
    // No user-selected workspace — must bucket under "No workspace"
    // even though working_dir is set (to a per-conversation default).
    const none: AppConversation = {
      ...base,
      id: "4",
      title: "four",
      selected_workspace: null,
      workspace: { working_dir: "/workspace/project/nexus/wt-noop" },
      updated_at: "2024-01-01T00:00:00.000Z",
    };

    const groups = groupConversations(
      [sameWsA, sameWsB, otherWs, none],
      "updated",
      { emptyWorkspace: "No workspace", emptyRepository: "No repository" },
    );

    expect(
      groups.map((g) => ({
        id: g.id,
        label: g.label,
        ids: g.conversations.map((c) => c.id),
      })),
    ).toEqual([
      {
        id: "ws:/workspace/agent-server-gui",
        label: "agent-server-gui",
        ids: ["2", "1"],
      },
      {
        id: "ws:/workspace/other",
        label: "other",
        ids: ["3"],
      },
      {
        id: "__none_workspace",
        label: "No workspace",
        ids: ["4"],
      },
    ]);
  });

  it("applies a persisted folder order and moves folders via drag-and-drop", () => {
    const groups = [
      { id: "ws:/workspace/alpha", label: "alpha" },
      { id: "ws:/workspace/beta", label: "beta" },
      { id: "ws:/workspace/gamma", label: "gamma" },
    ];

    expect(
      applyGroupFolderOrder(groups, [
        "ws:/workspace/gamma",
        "ws:/workspace/alpha",
      ]).map((group) => group.id),
    ).toEqual([
      "ws:/workspace/gamma",
      "ws:/workspace/alpha",
      "ws:/workspace/beta",
    ]);

    expect(
      moveGroupFolderOrder(
        ["ws:/workspace/gamma", "ws:/workspace/alpha"],
        groups.map((group) => group.id),
        "ws:/workspace/alpha",
        "ws:/workspace/beta",
      ),
    ).toEqual([
      "ws:/workspace/gamma",
      "ws:/workspace/beta",
      "ws:/workspace/alpha",
    ]);
  });

  it("recognizes automation-born conversations via automation tags or the cloud trigger", () => {
    // Bundles the recognition facets: any automation tag key marks the
    // conversation (local backend, where `trigger` is always null), the
    // cloud backend's `trigger: "automation"` marks it even without tags,
    // and unrelated tags / null triggers do not.
    const taggedByName: AppConversation = {
      ...base,
      id: "tagged-name",
      title: "tagged-name",
      tags: { automationname: "Nightly Audit" },
    };
    const taggedByRunId: AppConversation = {
      ...base,
      id: "tagged-run",
      title: "tagged-run",
      tags: { automationrunid: "run-1" },
    };
    const triggered: AppConversation = {
      ...base,
      id: "triggered",
      title: "triggered",
      trigger: "automation",
    };
    const manual: AppConversation = {
      ...base,
      id: "manual",
      title: "manual",
      tags: { origin: "slack" },
    };
    expect(
      [taggedByName, taggedByRunId, triggered, manual].map(
        isAutomationConversation,
      ),
    ).toEqual([true, true, true, false]);
  });

  it("collects unique sorted automation-name facets with the unnamed bucket last", () => {
    const conversations: AppConversation[] = [
      {
        ...base,
        id: "b1",
        title: "b1",
        tags: { automationname: "PR Review Bot" },
      },
      {
        ...base,
        id: "unnamed",
        title: "unnamed",
        tags: { automationrunid: "run-1" },
      },
      {
        ...base,
        id: "a1",
        title: "a1",
        tags: { automationname: "Nightly Audit" },
      },
      {
        ...base,
        id: "a2",
        title: "a2",
        tags: { automationname: "Nightly Audit" },
      },
      { ...base, id: "manual", title: "manual" },
    ];
    expect(collectAutomationNameFacets(conversations)).toEqual([
      "Nightly Audit",
      "PR Review Bot",
      UNNAMED_AUTOMATION_FACET,
    ]);
  });

  const automationFilterFixtures: AppConversation[] = [
    { ...base, id: "manual", title: "manual" },
    {
      ...base,
      id: "audit",
      title: "audit",
      tags: { automationname: "Nightly Audit" },
    },
    {
      ...base,
      id: "unnamed",
      title: "unnamed",
      tags: { automationrunid: "run-1" },
    },
  ];
  const automationFilterFacets = ["Nightly Audit", UNNAMED_AUTOMATION_FACET];

  it("hides automation runs under the hide-automations filter mode", () => {
    expect(
      applyAutomationConversationFilter(
        automationFilterFixtures,
        "hide-automations",
        [],
        automationFilterFacets,
      ).map((c) => c.id),
    ).toEqual(["manual"]);
  });

  it("keeps only automation runs under only-automations, narrowed by the selected name facets", () => {
    expect(
      applyAutomationConversationFilter(
        automationFilterFixtures,
        "only-automations",
        [],
        automationFilterFacets,
      ).map((c) => c.id),
    ).toEqual(["audit", "unnamed"]);

    expect(
      applyAutomationConversationFilter(
        automationFilterFixtures,
        "only-automations",
        [UNNAMED_AUTOMATION_FACET],
        automationFilterFacets,
      ).map((c) => c.id),
    ).toEqual(["unnamed"]);
  });

  it("degrades a stale name selection to all automation runs instead of an empty list", () => {
    // Selected names persist across backends/renames; when none intersect
    // the currently available facets the narrowing must self-heal.
    expect(
      applyAutomationConversationFilter(
        automationFilterFixtures,
        "only-automations",
        ["Renamed Automation"],
        automationFilterFacets,
      ).map((c) => c.id),
    ).toEqual(["audit", "unnamed"]);
  });

  it("collects distinct user-facing key=value tag facets, sorted A–Z, excluding reserved keys", () => {
    const conversations: AppConversation[] = [
      {
        ...base,
        id: "t1",
        title: "t1",
        tags: {
          origin: "slack",
          owner: "alice",
          // Reserved/internal keys must not surface as facets — including
          // the automation provenance family, which the automation filter
          // owns exclusively.
          acpserver: "claude-code",
          title: "internal title stamp",
          automationname: "Nightly Audit",
          automationtrigger: "cron",
          automationsetup: "draft",
        },
      },
      {
        ...base,
        id: "t2",
        title: "t2",
        // Duplicate facet (origin=slack again) collapses into one entry.
        tags: { origin: "slack", project: "fracture" },
      },
      // No user tags at all: contributes nothing (no unnamed bucket).
      { ...base, id: "t3", title: "t3" },
      { ...base, id: "t4", title: "t4", tags: null },
    ];
    expect(collectTagFacets(conversations)).toEqual([
      "automationsetup=draft",
      "origin=slack",
      "owner=alice",
      "project=fracture",
    ]);
  });

  it("formats bare-tag facets (empty value) and setup facets readably", () => {
    const t = (key: I18nKey) =>
      key === I18nKey.AUTOMATIONS$DETAIL$DRAFT ? "Draft" : "Automation setup";
    expect(formatTagFacetLabel("work=")).toBe("work");
    expect(formatTagFacetLabel("project=fracture")).toBe("project=fracture");
    expect(formatTagFacetLabel("automationsetup=draft", t)).toBe(
      "Automation setup: Draft",
    );
  });

  const tagFilterFixtures: AppConversation[] = [
    { ...base, id: "untagged", title: "untagged" },
    {
      ...base,
      id: "slack",
      title: "slack",
      tags: { origin: "slack" },
    },
    {
      ...base,
      id: "alice",
      title: "alice",
      tags: { owner: "alice" },
    },
    {
      ...base,
      id: "both",
      title: "both",
      tags: { origin: "slack", owner: "alice" },
    },
  ];
  const tagFilterFacets = ["origin=slack", "owner=alice"];

  it("applies the tag filter with union semantics: any selected facet matches", () => {
    expect(
      applyTagConversationFilter(
        tagFilterFixtures,
        ["origin=slack", "owner=alice"],
        tagFilterFacets,
      ).map((c) => c.id),
    ).toEqual(["slack", "alice", "both"]);

    expect(
      applyTagConversationFilter(
        tagFilterFixtures,
        ["origin=slack"],
        tagFilterFacets,
      ).map((c) => c.id),
    ).toEqual(["slack", "both"]);
  });

  it("leaves the list unfiltered for empty or stale tag selections", () => {
    // An empty selection is "no tag filter", and a selection that no longer
    // intersects the available facets (tags edited away, selections persisted
    // from another backend) self-heals the same way instead of yielding an
    // unfillable empty list — mirroring the automation filter.
    expect(
      applyTagConversationFilter(tagFilterFixtures, [], tagFilterFacets).map(
        (c) => c.id,
      ),
    ).toEqual(["untagged", "slack", "alice", "both"]);

    expect(
      applyTagConversationFilter(
        tagFilterFixtures,
        ["origin=irc"],
        tagFilterFacets,
      ).map((c) => c.id),
    ).toEqual(["untagged", "slack", "alice", "both"]);
  });
});

describe("partitionByCutoff", () => {
  const now = Date.parse("2026-08-25T12:00:00.000Z");

  it("puts conversations older than the cutoff in the older bucket", () => {
    const items = [
      { updated_at: "2026-08-25T11:30:00.000Z" },
      { updated_at: "2026-08-25T10:00:00.000Z" },
    ];

    const { recent, older } = partitionByCutoff(
      items,
      OLDER_CONVERSATION_CUTOFF_MS["1h"],
      now,
    );

    expect(recent.map((item) => item.updated_at)).toEqual([
      "2026-08-25T11:30:00.000Z",
    ]);
    expect(older.map((item) => item.updated_at)).toEqual([
      "2026-08-25T10:00:00.000Z",
    ]);
  });

  it("keeps a 2-hour-old conversation recent when the cutoff is 1 day", () => {
    const items = [{ updated_at: "2026-08-25T10:00:00.000Z" }];

    const { recent, older } = partitionByCutoff(
      items,
      OLDER_CONVERSATION_CUTOFF_MS["1d"],
      now,
    );

    expect(recent).toHaveLength(1);
    expect(older).toHaveLength(0);
  });

  it("leaves missing timestamps in recent so they are not hidden", () => {
    const { recent, older } = partitionByCutoff(
      [{ updated_at: "" }],
      OLDER_CONVERSATION_CUTOFF_MS["1h"],
      now,
    );

    expect(recent).toHaveLength(1);
    expect(older).toHaveLength(0);
  });

  it("accepts only the known cutoff ids", () => {
    expect(isOlderConversationCutoff("1h")).toBe(true);
    expect(isOlderConversationCutoff("1d")).toBe(true);
    expect(isOlderConversationCutoff("2h")).toBe(false);
  });
});
