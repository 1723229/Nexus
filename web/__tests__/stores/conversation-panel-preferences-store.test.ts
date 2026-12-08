import { beforeEach, describe, expect, it } from "vitest";
import { useConversationPanelPreferencesStore } from "#/stores/conversation-panel-preferences-store";

const STORAGE_KEY = "conversation-panel-preferences";

describe("conversation-panel-preferences store", () => {
  beforeEach(() => {
    window.localStorage.clear();
  });

  it("defaults to showing older conversations with the expected toggles", () => {
    const state = useConversationPanelPreferencesStore.getState();
    expect(state.showOlderConversations).toBe(true);
    expect(state.olderConversationCutoff).toBe("7d");
    expect(state.showLlmProfiles).toBe(false);
    expect(state.showTagsMetadata).toBe(true);
    expect(state.conversationSort).toBe("updated");
    expect(state.threadScope).toBe("all");
    expect(state.automationFilterMode).toBe("all");
    expect(state.selectedAutomationNames).toEqual([]);
    expect(state.selectedTagFacets).toEqual([]);
  });

  it("toggles showOlderConversations and persists the new value to localStorage", () => {
    useConversationPanelPreferencesStore
      .getState()
      .toggleShowOlderConversations();

    expect(
      useConversationPanelPreferencesStore.getState().showOlderConversations,
    ).toBe(false);

    const persisted = JSON.parse(
      window.localStorage.getItem(STORAGE_KEY) ?? "{}",
    );
    expect(persisted.state.showOlderConversations).toBe(false);
  });

  it("sets the older-conversation cutoff and persists it", () => {
    useConversationPanelPreferencesStore
      .getState()
      .setOlderConversationCutoff("1d");

    expect(
      useConversationPanelPreferencesStore.getState().olderConversationCutoff,
    ).toBe("1d");

    const persisted = JSON.parse(
      window.localStorage.getItem(STORAGE_KEY) ?? "{}",
    );
    expect(persisted.state.olderConversationCutoff).toBe("1d");
  });

  it("supports explicit setters for both preferences", () => {
    useConversationPanelPreferencesStore
      .getState()
      .setShowOlderConversations(false);

    const state = useConversationPanelPreferencesStore.getState();
    expect(state.showOlderConversations).toBe(false);
  });

  it("persists data fields but not action functions", () => {
    useConversationPanelPreferencesStore
      .getState()
      .toggleShowOlderConversations();

    const persisted = JSON.parse(
      window.localStorage.getItem(STORAGE_KEY) ?? "{}",
    );
    expect(Object.keys(persisted.state).sort()).toEqual([
      "automationFilterMode",
      "conversationSort",
      "olderConversationCutoff",
      "selectedAutomationNames",
      "selectedTagFacets",
      "showArchivedConversations",
      "showHoverMetadata",
      "showLlmProfiles",
      "showOlderConversations",
      "showTagsMetadata",
      "threadScope",
    ]);
  });

  it("applies a layout preset's partial bundle in one action", () => {
    useConversationPanelPreferencesStore.getState().applyLayoutSettings({
      showOlderConversations: false,
      showLlmProfiles: true,
    });

    const state = useConversationPanelPreferencesStore.getState();
    expect(state.showOlderConversations).toBe(false);
    expect(state.showLlmProfiles).toBe(true);
    // Fields the preset does not name stay untouched.
    expect(state.conversationSort).toBe("updated");
    expect(state.threadScope).toBe("all");
  });

  it("exposes setters and a toggler for the LLM-profiles preference", () => {
    useConversationPanelPreferencesStore.getState().setShowLlmProfiles(true);
    expect(
      useConversationPanelPreferencesStore.getState().showLlmProfiles,
    ).toBe(true);

    useConversationPanelPreferencesStore.getState().toggleShowLlmProfiles();
    expect(
      useConversationPanelPreferencesStore.getState().showLlmProfiles,
    ).toBe(false);
  });

  it("updates sort and thread-scope preferences via their setters", () => {
    const store = useConversationPanelPreferencesStore.getState();
    store.setConversationSort("created");
    store.setThreadScope("relevant");

    const next = useConversationPanelPreferencesStore.getState();
    expect({
      conversationSort: next.conversationSort,
      threadScope: next.threadScope,
    }).toEqual({
      conversationSort: "created",
      threadScope: "relevant",
    });
  });

  it("updates the automation filter mode and toggles selected names via their actions", () => {
    const store = useConversationPanelPreferencesStore.getState();
    store.setAutomationFilterMode("only-automations");
    store.toggleAutomationName("Nightly Audit");
    store.toggleAutomationName("PR Review Bot");
    store.toggleAutomationName("Nightly Audit");

    const next = useConversationPanelPreferencesStore.getState();
    expect({
      automationFilterMode: next.automationFilterMode,
      selectedAutomationNames: next.selectedAutomationNames,
    }).toEqual({
      automationFilterMode: "only-automations",
      // Toggling twice removes the name again; the other selection stays.
      selectedAutomationNames: ["PR Review Bot"],
    });

    // Restore defaults so later tests in this file see a pristine store.
    useConversationPanelPreferencesStore.setState({
      automationFilterMode: "all",
      selectedAutomationNames: [],
    });
  });

  it("clears both facet selections without touching the automation scope", () => {
    // The active-filter strip renders a chip per facet selection but none for
    // the automation mode, so Clear all must not silently switch a surface it
    // does not show.
    useConversationPanelPreferencesStore.setState({
      automationFilterMode: "only-automations",
      selectedAutomationNames: ["Nightly Audit"],
      selectedTagFacets: ["project=vault"],
    });

    useConversationPanelPreferencesStore.getState().clearFilterSelections();

    const next = useConversationPanelPreferencesStore.getState();
    expect({
      selectedTagFacets: next.selectedTagFacets,
      selectedAutomationNames: next.selectedAutomationNames,
      automationFilterMode: next.automationFilterMode,
    }).toEqual({
      selectedTagFacets: [],
      selectedAutomationNames: [],
      automationFilterMode: "only-automations",
    });

    // Restore defaults so later tests in this file see a pristine store.
    useConversationPanelPreferencesStore.setState({
      automationFilterMode: "all",
    });
  });

  it("clears a selected automation name when the mode leaves only-automations", () => {
    // Self-healing: a hidden name row must never keep narrowing the list.
    const store = useConversationPanelPreferencesStore.getState();
    store.setAutomationFilterMode("only-automations");
    store.toggleAutomationName("Nightly Audit");
    expect(
      useConversationPanelPreferencesStore.getState().selectedAutomationNames,
    ).toEqual(["Nightly Audit"]);

    store.setAutomationFilterMode("hide-automations");
    expect(
      useConversationPanelPreferencesStore.getState().selectedAutomationNames,
    ).toEqual([]);

    // Restore defaults so later tests in this file see a pristine store.
    useConversationPanelPreferencesStore.setState({
      automationFilterMode: "all",
      selectedAutomationNames: [],
    });
  });

  it("toggles selected tag facets and persists them to localStorage", () => {
    const store = useConversationPanelPreferencesStore.getState();
    store.toggleTagFacet("origin=slack");
    store.toggleTagFacet("owner=alice");
    store.toggleTagFacet("origin=slack");

    const next = useConversationPanelPreferencesStore.getState();
    // Toggling twice removes the facet again; the other selection stays.
    expect(next.selectedTagFacets).toEqual(["owner=alice"]);

    const persisted = JSON.parse(
      window.localStorage.getItem(STORAGE_KEY) ?? "{}",
    );
    expect(persisted.state.selectedTagFacets).toEqual(["owner=alice"]);

    // Restore defaults so later tests in this file see a pristine store.
    useConversationPanelPreferencesStore.setState({
      selectedTagFacets: [],
    });
  });

  it("removes the legacy workspace grouping without losing other preferences", async () => {
    window.localStorage.setItem(
      STORAGE_KEY,
      JSON.stringify({
        state: {
          showOlderConversations: false,
          organizeMode: "grouped",
          groupFolderOrder: ["__none_workspace", "ws:/workspace/example"],
        },
        version: 0,
      }),
    );

    await useConversationPanelPreferencesStore.persist.rehydrate();

    const state = useConversationPanelPreferencesStore.getState();
    expect({
      showOlderConversations: state.showOlderConversations,
      showLlmProfiles: state.showLlmProfiles,
      conversationSort: state.conversationSort,
      threadScope: state.threadScope,
    }).toEqual({
      // Preserved from the legacy payload.
      showOlderConversations: false,
      // Filled with defaults for missing fields.
      showLlmProfiles: false,
      conversationSort: "updated",
      threadScope: "all",
    });
    const persisted = JSON.parse(window.localStorage.getItem(STORAGE_KEY)!);
    expect(persisted.version).toBe(1);
    expect(persisted.state).not.toHaveProperty("organizeMode");
    expect(persisted.state).not.toHaveProperty("groupFolderOrder");
  });

  it("preserves an explicitly enabled LLM-profiles preference from persisted storage", async () => {
    window.localStorage.setItem(
      STORAGE_KEY,
      JSON.stringify({
        state: {
          showOlderConversations: true,
          showLlmProfiles: true,
        },
        version: 0,
      }),
    );

    await useConversationPanelPreferencesStore.persist.rehydrate();

    expect(
      useConversationPanelPreferencesStore.getState().showLlmProfiles,
    ).toBe(true);
  });
});
