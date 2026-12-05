import { Boxes, Brain, KeyRound } from "lucide-react";
import CircuitIcon from "#/icons/u-circuit.svg?react";

export interface SettingsNavItem {
  icon: React.ReactElement;
  to: string;
  text: string;
  /** Short grey subline under the page title (`settings.tsx`). */
  subtitle: string;
  /** Listed for platform administrators only. */
  adminOnly?: boolean;
}

export const OSS_NAV_ITEMS: SettingsNavItem[] = [
  {
    icon: <CircuitIcon width={16} height={16} />,
    to: "/settings/llm",
    text: "SETTINGS$NAV_LLM",
    subtitle: "SETTINGS$PAGE_LLM_SUBLINE",
  },
  {
    // The agent's ``agent_context`` section, whatever the schema exposes in it
    // — today only persistent memory (``agent_context.load_memory``). Not
    // ``disabledByAcp``: the agent-server stamps the stored flag onto every
    // profile-resolved agent, ACP included.
    icon: <Brain className="size-4" strokeWidth={2} aria-hidden />,
    to: "/settings/agent-context",
    text: "SETTINGS$NAV_AGENT_CONTEXT",
    subtitle: "SETTINGS$PAGE_AGENT_CONTEXT_SUBLINE",
  },
  {
    icon: <KeyRound className="size-4" strokeWidth={2} aria-hidden />,
    to: "/settings/admin-models",
    text: "MEP$NAV",
    subtitle: "MEP$PAGE_SUBLINE",
    adminOnly: true,
  },
  {
    icon: <Boxes className="size-4" strokeWidth={2} aria-hidden />,
    to: "/settings/admin-sandbox",
    text: "SBOX$NAV",
    subtitle: "SBOX$PAGE_SUBLINE",
    adminOnly: true,
  },
];
