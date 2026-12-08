import styles from "#/components/features/chat/composer.module.css";
import { useConversationProjectFilter } from "#/stores/conversation-project-filter-store";
import React from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { useNavigation } from "#/context/navigation-context";
import { I18nKey } from "#/i18n/declaration";
import {
  homePromptDraftKey,
  useResourceChoices,
} from "#/stores/resource-choices";
import { InteractiveChatBox } from "#/components/features/chat/interactive-chat-box";
import { uploadFilesToConversation } from "#/api/conversation-file-upload.api";
import AgentServerConversationService from "#/api/conversation-service/agent-server-conversation-service.api";
import { convertImageToBase64 } from "#/utils/convert-image-to-base-64";
import { useConversationStore } from "#/stores/conversation-store";
import { useCreateConversation } from "#/hooks/mutation/use-create-conversation";
import { useModelStatus } from "#/hooks/query/use-model-status";
import { useCurrentUser } from "#/hooks/query/use-current-user";
import { toAcpEffortChoices } from "#/constants/acp-providers";
import NexusConversationService from "#/api/nexus-conversation/nexus-conversation.api";
import {
  useConversationLaunchStore,
  waitForLaunchSocket,
} from "#/stores/conversation-launch-store";
import { randomUUID } from "#/utils/random-uuid";
import { titleFromFirstMessage } from "#/utils/conversation-title";
import {
  isRetryableLaunchError,
  launchErrorMessage,
} from "#/utils/launch-error";

/** Takes the first message and starts a conversation with it, like the original home composer. */
export function NewChat() {
  const { t } = useTranslation("nexus");
  const { navigate } = useNavigation();
  const queryClient = useQueryClient();
  const { data: user } = useCurrentUser();
  const { data: status, refetch: refreshModelStatus } = useModelStatus();
  const [projectId] = React.useState(() => useConversationProjectFilter.getState().projectId);
  const [accountId] = React.useState(() => useResourceChoices.getState().accountId);
  const [draft] = React.useState(
    () => useConversationLaunchStore.getState().homeDrafts[projectId ?? "none"],
  );
  const [selection, setSelection] = React.useState(() => ({
    model: draft?.effortModel,
    value: draft?.acpEffort,
  }));
  const effortChoices = toAcpEffortChoices(status?.effort?.available_efforts);
  const acpEffort =
    selection.model === status?.model &&
    effortChoices.some(({ value }) => value === selection.value)
      ? selection.value
      : undefined;
  React.useEffect(() => {
    if (!draft) return;
    // Idempotent on purpose: StrictMode runs this effect, tears the composer
    // down (which clears its attachments) and runs it again, so the second run
    // must restore the files too. The draft is a snapshot taken at mount.
    useConversationStore.setState({
      files: draft.files,
      images: draft.images,
      imagesMarkedUploadAsFile: draft.imagesMarkedUploadAsFile ?? [],
      pastedImageNames: draft.pastedImageNames ?? [],
    });
  }, [draft]);
  const { mutateAsync, isPending } = useCreateConversation({
    disableToast: true,
  });
  const submitting = React.useRef(false);
  const selectionRef = React.useRef(selection);
  selectionRef.current = selection;
  React.useLayoutEffect(() => () => {
    if (submitting.current || useResourceChoices.getState().accountId !== accountId) return;
    const { files, images, imagesMarkedUploadAsFile, pastedImageNames } = useConversationStore.getState();
    const { model, value } = selectionRef.current;
    useConversationLaunchStore.getState().setHomeDraft(projectId, {
      ...draft,
      projectId,
      files,
      images,
      imagesMarkedUploadAsFile,
      pastedImageNames,
      effortModel: model,
      acpEffort: value,
    });
  }, [accountId, draft, projectId]);
  const noKey = status?.source === "none";

  const handleSubmit = async (
    message: string,
    images: File[],
    files: File[],
  ) => {
    const trimmed = message.trim();
    if (
      (!trimmed && !images.length && !files.length) ||
      submitting.current ||
      isPending ||
      noKey
    )
      return;
    submitting.current = true;
    const { choices } = useResourceChoices.getState();
    useResourceChoices.getState().clear();
    try {
      if (accountId != null)
        sessionStorage.removeItem(homePromptDraftKey(accountId, projectId));
    } catch {
      // The in-memory launch still owns the prompt when storage is unavailable.
    }
    // Like the original home composer: go to the conversation at once and show
    // the first message while the sandbox starts, instead of waiting here.
    const launches = useConversationLaunchStore.getState();
    launches.setHomeDraft(projectId);
    const fallbackTitle = titleFromFirstMessage(
      trimmed,
      files[0]?.name ?? images[0]?.name,
    );
    const launchId = launches.begin(
      trimmed,
      fallbackTitle,
      [...files, ...images].map((file) => file.name),
    );
    navigate(`/conversations/${launchId}`);
    let createdId =
      draft?.projectId === projectId &&
      choices.length === draft.choices?.length &&
      choices.every((item) =>
        draft.choices?.some(
          (previous) =>
            previous.kind === item.kind &&
            previous.resource_id === item.resource_id &&
            previous.version_id === item.version_id,
        ),
      )
        ? draft?.createdId
        : undefined;
    let appliedEffort = createdId ? draft?.appliedEffort : undefined;
    let pendingSend =
      createdId &&
      draft?.pendingSend?.prompt === trimmed &&
      files.length === draft.files.length &&
      files.every((file, i) => file === draft.files[i]) &&
      images.length === draft.images.length &&
      images.every((file, i) => file === draft.images[i])
        ? draft.pendingSend
        : undefined;
    try {
      const urls = await Promise.all(images.map(convertImageToBase64));
      const pins = (kind: "skill" | "mcp") =>
        choices
          .filter((item) => item.kind === kind)
          .map(({ resource_id, version_id }) => ({ resource_id, version_id }));
      if (!useConversationLaunchStore.getState().launches[launchId]) return;
      // While the image picker is hidden, the API chooses the sandbox image.
      if (!createdId) {
        createdId = (
          await mutateAsync({
            projectId,
            fallbackTitle,
            skillSelections: pins("skill"),
            mcpSelections: pins("mcp"),
            acpEffort,
          })
        ).conversation_id;
        appliedEffort = acpEffort;
      }
      if (!useConversationLaunchStore.getState().launches[launchId]) return;
      if (acpEffort && acpEffort !== appliedEffort) {
        await AgentServerConversationService.switchAcpEffort(
          createdId,
          acpEffort,
        );
        appliedEffort = acpEffort;
      }
      let text = pendingSend?.text ?? trimmed;
      if (files.length && !pendingSend) {
        const [conversation] =
          await AgentServerConversationService.batchGetAppConversations([
            createdId,
          ]);
        if (!conversation) throw new Error(t(I18nKey.NEWCHAT$FAILED));
        if (!useConversationLaunchStore.getState().launches[launchId]) return;
        const result = await uploadFilesToConversation(
          createdId,
          files,
          conversation,
        );
        if (result.skipped_files.length) {
          throw new Error(
            result.skipped_files
              .map((f) => `${f.name}: ${f.reason}`)
              .join("\n"),
          );
        }
        text = [
          text,
          `${t(I18nKey.CHAT_INTERFACE$AUGMENTED_PROMPT_FILES_TITLE)}: ${result.uploaded_files.join("\n\n")}`,
        ]
          .filter(Boolean)
          .join("\n\n");
      }
      pendingSend ??= { id: randomUUID(), prompt: trimmed, text };
      if (!useConversationLaunchStore.getState().launches[launchId]) return;
      await waitForLaunchSocket(launchId, createdId);
      if (!useConversationLaunchStore.getState().launches[launchId]) return;
      await NexusConversationService.send(
        createdId,
        text,
        urls,
        pendingSend.id,
      );
      const handoff = useConversationLaunchStore.getState();
      if (!handoff.launches[launchId]?.socketReady) {
        // HTTP succeeded without a live echo. Refresh the pre-send history snapshot.
        void queryClient.invalidateQueries({
          queryKey: ["conversation-history", createdId],
        });
      }
      handoff.update(launchId, { sent: true });
    } catch (error) {
      if (!createdId) void refreshModelStatus();
      useConversationLaunchStore.getState().update(launchId, {
        error: launchErrorMessage(error, t(I18nKey.NEWCHAT$FAILED)),
        retryable: isRetryableLaunchError(error),
        retry: {
          images,
          files,
          projectId,
          choices,
          acpEffort,
          effortModel: status?.model,
          appliedEffort,
          createdId,
          pendingSend,
        },
      });
    }
  };

  return (
    <div data-testid="new-chat" className={styles.home}>
      <div className={styles.homeColumn}>
        <header className={styles.homeHeading}>
          {user && (
            <h1>{t(I18nKey.NEWCHAT$TITLE, { username: user.username })}</h1>
          )}
        </header>
        <div className="w-full">
          <InteractiveChatBox
            home
            onSubmit={handleSubmit}
            disabled={isPending || noKey}
            effort={{
              choices: effortChoices,
              current: acpEffort ?? status?.effort?.current_effort ?? null,
              select: (value) => setSelection({ model: status?.model, value }),
              home: true,
            }}
            placeholder={t(I18nKey.SUGGESTIONS$WHAT_TO_BUILD)}
          />
        </div>
        {isPending ? (
          <p
            data-testid="new-chat-starting"
            className="text-center text-xs text-tertiary-light"
          >
            {t(I18nKey.NEWCHAT$STARTING_HINT)}
          </p>
        ) : null}
        {noKey ? (
          <p
            data-testid="new-chat-no-key"
            className="text-center text-sm text-tertiary-light"
          >
            {t(I18nKey.NEWCHAT$NO_KEY)}
          </p>
        ) : null}
      </div>
    </div>
  );
}
