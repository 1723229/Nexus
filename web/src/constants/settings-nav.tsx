import {
  Boxes,
  Brain,
  KeyRound,
  Users,
  Cpu,
  Palette,
  ShieldCheck,
} from "lucide-react";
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
    icon: <ShieldCheck size={16} />,
    to: "/settings/account",
    text: "ACCOUNT$SECURITY",
    subtitle: "",
  },
  {
    icon: <Palette size={16} />,
    to: "/settings/appearance",
    text: "ACCOUNT$APPEARANCE",
    subtitle: "",
  },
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
    icon: <Cpu size={16} />,
    to: "/manage/executors",
    text: "ACCOUNT$EXECUTORS",
    subtitle: "",
    adminOnly: true,
  },
  {
    icon: <Users size={16} />,
    to: "/manage/users",
    text: "ACCOUNT$USERS",
    subtitle: "",
    adminOnly: true,
  },
  {
    icon: <Boxes className="size-4" strokeWidth={2} aria-hidden />,
    to: "/manage/sandbox",
    text: "SBOXADM$NAV",
    subtitle: "SBOXADM$SUBLINE",
    adminOnly: true,
  },
  {
    icon: <KeyRound className="size-4" strokeWidth={2} aria-hidden />,
    to: "/manage/models",
    text: "MEP$NAV",
    subtitle: "MEP$PAGE_SUBLINE",
    adminOnly: true,
  },
];
