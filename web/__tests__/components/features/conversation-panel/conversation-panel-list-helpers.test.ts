import { describe, expect, it } from "vitest";
import {
  applyAutomationConversationFilter,
  applyTagConversationFilter,
  collectAutomationNameFacets,
  collectTagFacets,
  formatTagFacetLabel,
  isAutomationConversation,
  isOlderConversationCutoff,
  parseConversationTimeMs,
  partitionByCutoff,
  OLDER_CONVERSATION_CUTOFF_MS,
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
