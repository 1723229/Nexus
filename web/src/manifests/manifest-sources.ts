/**
 * The one place that decides which setup manifests this host is offered.
 *
 * There is no published catalog behind this host any more: automations are
 * created from the Dashboard, not from templates, so the registry is empty.
 * It stays a registry so the setup code keeps one shape to ask.
 */

import { createSetupRegistry, type SetupRegistry } from "./manifest-registry";
import type { InterfaceManifest } from "./types";

export const SETUP_REGISTRY: SetupRegistry = createSetupRegistry([]);

/**
 * The automation interface this host serves: cron schedules only, a Dashboard
 * as the one sub-page, no templates, no event sources, no featured or
 * responder lists. It is a local constant now; there is no package to publish
 * it and nothing to validate it against.
 */
export const AUTOMATION_INTERFACE: InterfaceManifest = {
  version: "1.0",
  routes: {
    list: "/automations",
    setup: "/automations/new/:automationId",
    detail: "/automations/:automationId",
  },
  navigation: {
    sidebar: { label: "Automate" },
    commandMenu: {
      title: "Automations",
      description: "Review scheduled automations.",
      keywords: "automate cron schedule jobs",
    },
    subPages: [{ page: "list", label: "Dashboard", icon: "layout-dashboard" }],
  },
  pages: {
    list: {
      title: "Dashboard",
      subtitle:
        "Health, activity, and run performance across your automations.",
      overview: {
        label: "Automation overview",
        tiles: [
          {
            metric: "automations",
            label: "Automations",
            detail: "{{active}} active",
            icon: "bot",
          },
          {
            metric: "needs-attention",
            label: "Needs attention",
            detail: "Latest run failed",
            zeroDetail: "No latest-run failures",
            icon: "circle-alert",
          },
          {
            metric: "total-runs",
            label: "Total runs",
            detail: "Across loaded automations",
            icon: "activity",
          },
          {
            metric: "average-duration",
            label: "Average duration",
            detail: "Recent completed runs",
            icon: "timer",
          },
        ],
      },
      filters: [
        {
          id: "status",
          label: "Filter by status",
          options: [
            { value: "all", label: "All statuses" },
            { value: "active", label: "Active" },
            { value: "failing", label: "Needs attention" },
            { value: "disabled", label: "Disabled" },
          ],
        },
        { id: "tag", label: "Filter by tag", allLabel: "All tags" },
      ],
      sort: {
        label: "Sort automations",
        default: "last-run",
        options: [
          { value: "last-run", label: "Latest run" },
          { value: "runs", label: "Most runs" },
          { value: "name", label: "Name" },
        ],
      },
      insights: {
        health: {
          healthy: "Healthy",
          failing: "Failing",
          running: "Running",
          disabled: "Disabled",
          neverRun: "Never run",
          checking: "Checking",
        },
        lastRun: { label: "Last run", never: "Never", justNow: "Just now" },
        stats: {
          runs: "Runs",
          recentSuccess: "Recent success",
          averageDuration: "Avg. duration",
        },
      },
    },
    detail: { backLabel: "Back to Automations" },
    edit: { title: "Edit automation" },
  },
  docsUrl: "/docs/automations",
  attributes: {
    name: { type: "text", label: "Name", required: true },
    prompt: {
      type: "textarea",
      label: "Prompt",
      help: "Edits apply to future runs only.",
      required: false,
    },
    timeout: {
      type: "number",
      label: "Timeout (seconds)",
      help: "Maximum time a single run may take. Leave empty for the default of 600 seconds (10 minutes); maximum 1800 seconds (30 minutes).",
      required: false,
      constraints: { min: 1, max: 1800 },
    },
    schedule: { type: "schedule", label: "Frequency", required: false },
  },
  importExport: {
    fileKind: "automation",
    fileVersion: 1,
    filenameSuffix: ".automation.json",
    importDefaults: {
      repoProvider: "github",
      placeholderEventSource: "nexus-import",
    },
  },
  endpoints: {
    list: "/v1",
    detail: "/v1/{id}",
    dispatch: "/v1/{id}/dispatch",
    runs: "/v1/{id}/runs",
    tarball: "/v1/{id}/tarball",
    health: "/health",
    capabilities: "/v1/capabilities",
    validate: "/v1/validate",
    createPrompt: "/v1/preset/prompt",
    createPlugin: "",
    createBundle: "/v1",
    uploads: "/v1/uploads",
    tags: "/v1/tags",
    webhooks: "/v1/webhooks",
  },
  featuredAutomationIds: [],
  responderIntegrationIds: [],
};

/**
 * The interface manifest this host serves. Kept as its own export so a test
 * can pin another one by mocking this module.
 */
export const AUTOMATION_INTERFACE_CANDIDATE: unknown = AUTOMATION_INTERFACE;
