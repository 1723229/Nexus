import React from "react";
import { useTranslation } from "react-i18next";
import { useNavigation } from "#/context/navigation-context";
import { I18nKey } from "#/i18n/declaration";
import { Typography } from "#/ui/typography";
import { InteractiveChatBox } from "#/components/features/chat/interactive-chat-box";
import { uploadFilesToConversation } from "#/api/conversation-file-upload.api";
import AgentServerConversationService from "#/api/conversation-service/agent-server-conversation-service.api";
import { convertImageToBase64 } from "#/utils/convert-image-to-base-64";
import { useConversationStore } from "#/stores/conversation-store";
import { useCreateConversation } from "#/hooks/mutation/use-create-conversation";
import { useModelStatus } from "#/hooks/query/use-model-status";
import { useSandboxProfiles } from "#/hooks/query/use-sandbox-profiles";
import NexusConversationService, {
  AGENT_KINDS,
  getPreferredAgent,
  type AgentKind,
} from "#/api/nexus-conversation/nexus-conversation.api";
import { useConversationLaunchStore } from "#/stores/conversation-launch-store";
import { randomUUID } from "#/utils/random-uuid";
import {
  isRetryableLaunchError,
  launchErrorMessage,
} from "#/utils/launch-error";

interface KindStatus {
  agent_kind: string;
  source: string;
}

/** The agent is not a choice: the one used last if it has a key, else the first that has one. */
function pickAgent(status: KindStatus[] | undefined): AgentKind {
  const preferred = getPreferredAgent();
  const ready = (kind: AgentKind) =>
    (status ?? []).some(
      (item) => item.agent_kind === kind && item.source !== "none",
    );
  if (ready(preferred)) return preferred;
  return AGENT_KINDS.find(ready) ?? preferred;
}

/** Takes the first message and starts a conversation with it, like the original home composer. */
export function NewChat() {
  const { t } = useTranslation("nexus");
  const { navigate } = useNavigation();
  const { data: status } = useModelStatus();
  const [draft] = React.useState(
    () => useConversationLaunchStore.getState().homeDraft,
  );
  const [profileId, setProfileId] = React.useState<number | null>(
    draft?.profileId ?? null,
  );
  React.useEffect(() => {
    if (!draft) return;
    // Idempotent on purpose: StrictMode runs this effect, tears the composer
    // down (which clears its attachments) and runs it again, so the second run
    // must restore the files too. The draft is a snapshot taken at mount.
    useConversationLaunchStore.getState().setHomeDraft(undefined);
    const composer = useConversationStore.getState();
    composer.addFiles(draft.files);
    composer.addImages(draft.images);
  }, [draft]);
  const { data: listed } = useSandboxProfiles();
  const profiles = (listed ?? []).filter(
    (profile) => profile.build_status === "ready",
  );
  const { mutateAsync, isPending } = useCreateConversation({
    disableToast: true,
  });
  const agent = pickAgent(status);
  const submitting = React.useRef(false);
  const noKey =
    !!status && !status.some((item: KindStatus) => item.source !== "none");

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
    // Like the original home composer: go to the conversation at once and show
    // the first message while the sandbox starts, instead of waiting here.
    const launches = useConversationLaunchStore.getState();
    const launchId = launches.begin(trimmed);
    navigate(`/conversations/${launchId}`);
    let createdId =
      draft?.profileId === profileId ? draft.createdId : undefined;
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
      createdId ??= (await mutateAsync({ agent, sandboxProfileId: profileId }))
        .conversation_id;
      let text = pendingSend?.text ?? trimmed;
      if (files.length && !pendingSend) {
        const [conversation] =
          await AgentServerConversationService.batchGetAppConversations([
            createdId,
          ]);
        if (!conversation) throw new Error(t(I18nKey.NEWCHAT$FAILED));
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
      await NexusConversationService.send(
        createdId,
        text,
        urls,
        pendingSend.id,
      );
      useConversationLaunchStore
        .getState()
        .update(launchId, { targetId: createdId });
    } catch (error) {
      useConversationLaunchStore.getState().update(launchId, {
        error: launchErrorMessage(error, t(I18nKey.NEWCHAT$FAILED)),
        retryable: isRetryableLaunchError(error),
        retry: { images, files, profileId, createdId, pendingSend },
      });
    }
  };

  return (
    <div
      data-testid="new-chat"
      className="flex w-full flex-col items-center pt-[max(4rem,28vh)] pb-10"
    >
      <div className="flex w-full max-w-200 flex-col gap-4 md:px-4">
        <div className="flex w-full flex-col items-center gap-2 py-2">
          <Typography.H1 className="w-full text-center leading-normal">
            {t(I18nKey.NEWCHAT$TITLE)}
          </Typography.H1>
        </div>
        <div className="w-full">
          <InteractiveChatBox
            onSubmit={handleSubmit}
            disabled={isPending || noKey}
            placeholder={t(I18nKey.SUGGESTIONS$WHAT_TO_BUILD)}
          />
        </div>
        <div className="flex items-center justify-start gap-2">
          {profiles.length > 0 ? (
            <select
              data-testid="new-chat-sandbox"
              aria-label={t(I18nKey.SBOX$PICK_LABEL)}
              value={profileId ?? ""}
              disabled={isPending}
              onChange={(event) =>
                setProfileId(
                  event.target.value ? Number(event.target.value) : null,
                )
              }
              className="rounded-lg border border-border bg-transparent px-2 py-1 text-sm text-tertiary-light"
            >
              <option value="">{t(I18nKey.SBOX$PICK_DEFAULT)}</option>
              {profiles.map((profile) => (
                <option key={profile.id} value={profile.id}>
                  {profile.name}
                </option>
              ))}
            </select>
          ) : null}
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
