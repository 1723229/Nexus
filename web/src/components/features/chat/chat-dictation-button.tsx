import React from "react";
import { Loader2, Mic, Square, X } from "lucide-react";
import { VoiceCapabilitiesContext } from "./voice-provider";
import { useTranslation } from "react-i18next";
import { I18nKey } from "#/i18n/declaration";
import { useDictation, type DictationStatus } from "#/hooks/chat/use-dictation";
import { displayErrorToast } from "#/utils/custom-toast-handlers";
import { chatInputIconButtonClassName } from "#/utils/form-control-classes";
import { cn } from "#/utils/utils";

const STATUS_ICONS: Record<DictationStatus, typeof Mic> = {
  idle: Mic,
  starting: Loader2,
  recording: Square,
  transcribing: Loader2,
};

const STATUS_LABELS: Record<DictationStatus, I18nKey> = {
  idle: I18nKey.CHAT_INTERFACE$START_DICTATION,
  starting: I18nKey.CHAT_INTERFACE$START_DICTATION,
  recording: I18nKey.CHAT_INTERFACE$STOP_DICTATION,
  transcribing: I18nKey.VOICE$TRANSCRIBING,
};

export interface ChatDictationButtonProps {
  onTranscript: (text: string) => void;
  disabled?: boolean;
}

export function ChatDictationButton(props: ChatDictationButtonProps) {
  const { asr } = React.useContext(VoiceCapabilitiesContext);
  if (asr === undefined) return null;
  return <DictationControl key={String(asr)} {...props} enabled={asr} />;
}

function DictationControl({
  onTranscript,
  disabled = false,
  enabled,
}: ChatDictationButtonProps & { enabled: boolean }) {
  const { t } = useTranslation("nexus");
  const { status, isSupported, toggle, cancel } = useDictation({
    onTranscript,
    onError: () =>
      displayErrorToast(t(I18nKey.CHAT_INTERFACE$DICTATION_FAILED)),
  });

  const isRecording = status === "recording";
  const isBusy = status === "starting" || status === "transcribing";
  // Stopping stays possible even if the text field turned read-only.
  const isDisabled =
    !enabled ||
    !isSupported ||
    (!isRecording && (disabled || status !== "idle"));
  const Icon = STATUS_ICONS[status];
  const label = t(
    !enabled
      ? I18nKey.VOICE$ASR_DISABLED
      : !isSupported
        ? I18nKey.VOICE$RECORDING_UNAVAILABLE
        : STATUS_LABELS[status],
  );

  return (
    <>
      <button
        type="button"
        className={cn(
          chatInputIconButtonClassName,
          "shrink-0 size-8",
          isRecording && "text-danger",
          isDisabled && "cursor-not-allowed text-text-subtle",
        )}
        aria-label={label}
        title={label}
        aria-pressed={isRecording}
        aria-busy={isBusy}
        data-testid="chat-dictation-button"
        onClick={toggle}
        disabled={isDisabled}
      >
        <Icon
          className={cn("size-4", isBusy && "animate-spin")}
          fill={isRecording ? "currentColor" : "none"}
          aria-hidden
        />
      </button>
      {status !== "idle" && (
        <button
          type="button"
          data-testid="cancel-dictation"
          aria-label={t(I18nKey.VOICE$CANCEL)}
          title={t(I18nKey.VOICE$CANCEL)}
          className={cn(chatInputIconButtonClassName, "size-8")}
          onClick={cancel}
        >
          <X size={15} />
        </button>
      )}
    </>
  );
}
