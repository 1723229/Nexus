import { useTranslation } from "react-i18next";
import { useActiveConversation } from "#/hooks/query/use-active-conversation";
import { useSettings } from "#/hooks/query/use-settings";
import { useModelStatus } from "#/hooks/query/use-model-status";
import { getPreferredAgent } from "#/api/nexus-conversation/nexus-conversation.api";
import {
  type AcpModelContext,
  useAcpModelContext,
} from "#/hooks/use-acp-model-context";
import { useActiveAcpProfileDetail } from "#/hooks/query/use-active-acp-profile-detail";
import { useOptionalConversationId } from "#/hooks/use-conversation-id";
import { useAcpModelDiscovery } from "#/hooks/query/use-acp-model-discovery";
import { useConversationMetrics } from "#/hooks/query/use-conversation-metrics";
import {
  useAcpSessionEffort,
  useAcpSessionModels,
} from "#/hooks/query/use-acp-session-models";
import {
  acpEffortOf,
  getAcpPreferredDefaultModel,
  getAcpProvider,
  labelForAcpEffort,
  labelForAcpModel,
  resolveEffectiveAcpModel,
  type ACPEffortChoice,
  type ACPModelOption,
} from "#/constants/acp-providers";
import { I18nKey } from "#/i18n/declaration";

export interface ChatInputModelState {
  isAcpContext: boolean;
  displayModel: string | null;
  currentModelId: string | null;
  /** The saved choice the picker marks; null is the agent's own default. */
  selectedModelId: string | null;
  availableAcpModels: ACPModelOption[];
  /** The picker's Agent default row, or null when it isn't offered. */
  agentDefaultLabel: string | null;
  /** Effort levels the picker offers for the selected model; empty hides them. */
  effortChoices: ACPEffortChoice[];
  /** The effort the picker marks; null is the agent's own. */
  selectedEffort: string | null;
  /** The effort row's Agent default chip, or null when it isn't offered. */
  agentDefaultEffortLabel: string | null;
  showAcpPicker: boolean;
  switchConversationId: string | null;
  destinationPath: AcpModelContext["destinationPath"];
  destinationLabel: string;
}

export function useChatInputModelState(): ChatInputModelState {
  const { t } = useTranslation("nexus");
  const { data: conversation } = useActiveConversation();
  const { data: settings } = useSettings();
  const { conversationId } = useOptionalConversationId();
  // The active ACP AgentProfile's own fields are the conversation launch
  // source (activation never writes agent_settings, so the global settings
  // may describe a different provider). Null in a conversation, while
  // loading, when the active profile isn't ACP, or on legacy backends
  // without the profiles surface — settings are the fallback in that window.
  const activeAcpProfile = useActiveAcpProfileDetail();
  const {
    isActiveAcpConversation,
    isHomeAcp,
    isAcpContext,
    destinationPath,
    destinationLabel,
  } = useAcpModelContext();

  const settingsAcpServerKey =
    typeof settings?.agent_settings?.acp_server === "string"
      ? settings.agent_settings.acp_server
      : null;
  const acpServerKey = isActiveAcpConversation
    ? conversation?.acp_server
    : isHomeAcp
      ? (activeAcpProfile?.acp_server ?? settingsAcpServerKey)
      : null;
  const acpProvider = isAcpContext ? getAcpProvider(acpServerKey) : undefined;
  // The agent's models depend on the secrets it may use: the ones the
  // conversation launched with, or the next launch's from the active profile.
  const managedSession =
    isActiveAcpConversation && !!conversation?.runtime_managed;
  const discovered = useAcpModelDiscovery(acpProvider ? acpServerKey : null, {
    enabled: !managedSession && (isActiveAcpConversation || !!activeAcpProfile),
    secretRefs:
      (isActiveAcpConversation
        ? conversation?.launched_agent_profile?.secret_refs
        : activeAcpProfile?.secret_refs) ?? null,
  });
  // The session's own list arrives only after it starts.
  const metrics = useConversationMetrics(
    conversation?.id,
    conversation?.conversation_url,
    conversation?.session_api_key,
    managedSession,
  );
  const runtime = managedSession ? metrics.runtime : undefined;
  const savedModels = useAcpSessionModels(
    isActiveAcpConversation ? conversation : null,
  );
  const sessionModels = runtime?.available_models.length
    ? runtime.available_models
    : savedModels;
  const liveModels = sessionModels.length ? sessionModels : discovered.models;
  const sessionEffort = useAcpSessionEffort(
    isActiveAcpConversation ? conversation : null,
  );

  const settingsAcpModel =
    typeof settings?.agent_settings?.acp_model === "string"
      ? settings.agent_settings.acp_model
      : null;
  // Home: read the model from the same source as the server key — mixing the
  // profile's provider with a stale settings model could pair e.g. a codex
  // provider with a claude model.
  const acpConfiguredModel =
    isHomeAcp && activeAcpProfile
      ? activeAcpProfile.acp_model
      : settingsAcpModel;

  // Home shows the model the next conversation really runs on: the account's own or the platform default.
  const { data: modelStatus } = useModelStatus();
  const preferredAgent = getPreferredAgent();
  const readyStatus = (modelStatus ?? []).filter(
    (item) => item.source !== "none",
  );
  const homeStatus =
    readyStatus.find((item) => item.agent_kind === preferredAgent) ??
    readyStatus[0];
  const homeStatusModel = homeStatus?.model ?? null;

  let currentModelId: string | null = null;
  let selectedModelId: string | null = null;
  if (isActiveAcpConversation) {
    // The settings may name another provider's model, so never fall back to them.
    currentModelId =
      runtime?.current_model_id ??
      conversation?.llm_model ??
      getAcpPreferredDefaultModel(acpServerKey);
    selectedModelId = currentModelId;
  } else if (isHomeAcp) {
    selectedModelId = resolveEffectiveAcpModel({
      configured: acpConfiguredModel,
      // Preferred default (Vertex-safe for Gemini) — must match what the
      // start request would substitute for an unconfigured model.
      providerDefault: getAcpPreferredDefaultModel(acpServerKey),
    });
    currentModelId = selectedModelId ?? discovered.defaultModelId;
  } else {
    currentModelId = conversation?.llm_model ?? homeStatusModel;
  }

  let effortChoices: ACPEffortChoice[] = [];
  let selectedEffort: string | null = null;
  let agentDefaultEffortLabel: string | null = null;
  if (isActiveAcpConversation) {
    effortChoices = runtime?.available_efforts ?? sessionEffort.efforts;
    selectedEffort = runtime
      ? (runtime.current_effort ?? null)
      : sessionEffort.currentEffort;
  } else if (isHomeAcp) {
    effortChoices = discovered.effortsFor(selectedModelId);
    const configuredEffort = acpEffortOf(
      activeAcpProfile ?? settings?.agent_settings ?? null,
    );
    selectedEffort = effortChoices.some(
      ({ value }) => value === configuredEffort,
    )
      ? configuredEffort
      : null;
    const defaultEffort =
      selectedModelId === null || selectedModelId === discovered.defaultModelId
        ? labelForAcpEffort(discovered.defaultEffort, effortChoices)
        : null;
    agentDefaultEffortLabel = defaultEffort
      ? t(I18nKey.SETTINGS$AGENT_MODEL_AGENT_DEFAULT_IS, {
          model: defaultEffort,
        })
      : t(I18nKey.SETTINGS$AGENT_MODEL_AGENT_DEFAULT);
  }

  let displayModel = currentModelId;
  if (isAcpContext) {
    displayModel =
      labelForAcpModel(currentModelId, liveModels) ??
      // The next conversation starts on a default no one has reported yet.
      (isHomeAcp ? t(I18nKey.SETTINGS$AGENT_MODEL_AGENT_DEFAULT) : null);
    const effortLabel = labelForAcpEffort(selectedEffort, effortChoices);
    if (displayModel && effortLabel) {
      displayModel = `${displayModel} · ${effortLabel}`;
    }
  }
  const availableAcpModels = isAcpContext ? liveModels : [];
  const showAcpPicker = isAcpContext && availableAcpModels.length > 0;
  let agentDefaultLabel: string | null = null;
  if (isHomeAcp && acpProvider && !getAcpPreferredDefaultModel(acpServerKey)) {
    const defaultModelLabel = labelForAcpModel(
      discovered.defaultModelId,
      liveModels,
    );
    agentDefaultLabel = defaultModelLabel
      ? t(I18nKey.SETTINGS$AGENT_MODEL_AGENT_DEFAULT_IS, {
          model: defaultModelLabel,
        })
      : t(I18nKey.SETTINGS$AGENT_MODEL_AGENT_DEFAULT);
  }
  const switchConversationId = isActiveAcpConversation
    ? (conversationId ?? null)
    : null;

  return {
    isAcpContext,
    displayModel,
    currentModelId,
    selectedModelId,
    availableAcpModels,
    agentDefaultLabel,
    effortChoices: showAcpPicker ? effortChoices : [],
    selectedEffort,
    agentDefaultEffortLabel,
    showAcpPicker,
    switchConversationId,
    destinationPath,
    destinationLabel,
  };
}
