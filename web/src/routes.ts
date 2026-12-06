import {
  type RouteConfig,
  layout,
  index,
  route,
} from "@react-router/dev/routes";

export default [
  route("login", "routes/login.tsx"),
  route("forgot-password", "routes/account-link.tsx", {
    id: "forgot-password",
  }),
  route("verify-email", "routes/account-link.tsx", { id: "verify-email" }),
  route("confirm-email-change", "routes/account-link.tsx", {
    id: "confirm-email-change",
  }),
  route("reset-password", "routes/account-link.tsx", { id: "reset-password" }),
  layout("routes/root-layout.tsx", [
    index("routes/index-home.tsx"),
    route("conversations", "routes/home.tsx"),
    route(
      "conversations/:conversationId/panel",
      "routes/conversation-panel.tsx",
    ),
    route("conversations/:conversationId", "routes/conversation.tsx"),
    layout("routes/customize.tsx", [
      route("customize", "routes/skills-settings.tsx"),
      route("mcp", "routes/mcp.tsx"),
    ]),
    route("skills", "routes/legacy-skills.tsx"),
    route("projects", "routes/projects.tsx"),
    route("projects/:projectId", "routes/project.tsx"),
    route("settings", "routes/settings.tsx", [
      index("routes/settings-index.tsx"),
      route("llm", "routes/llm-settings.tsx"),
      route("agent-context", "routes/agent-context-settings.tsx"),
      route("account", "routes/account-security.tsx"),
      route("appearance", "routes/appearance.tsx"),
    ]),
    route("manage", "routes/settings.tsx", { id: "management" }, [
      index("routes/settings-index.tsx", { id: "management-index" }),
      route("executors", "routes/executors.tsx"),
      route("models", "routes/admin-models.tsx"),
      // Sandbox image profiles are temporarily hidden with their navigation entries.
      // route("sandbox", "routes/admin-sandbox.tsx"),
      route("users", "routes/users.tsx"),
    ]),
    route("automations", "routes/automations-list.tsx"),
    // Unknown URLs (including /settings/<x>) render inside the app shell.
    route("*", "routes/not-found.tsx"),
  ]),
] satisfies RouteConfig;
