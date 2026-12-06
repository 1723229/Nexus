import React from "react";
import { Loader2, Pause, Play, Square, Volume2 } from "lucide-react";
import { useTranslation } from "react-i18next";
import { I18nKey } from "#/i18n/declaration";
import { chatInputIconButtonClassName } from "#/utils/form-control-classes";
import { ReadAloudContext, VoiceCapabilitiesContext } from "./voice-provider";

export function ReadAloudButton({
  id,
  message,
}: {
  id: string;
  message: string;
}) {
  const { t } = useTranslation("nexus");
  const { tts } = React.useContext(VoiceCapabilitiesContext);
  const player = React.useContext(ReadAloudContext);
  if (!tts || !player || !message.trim()) return null;
  const status = player.playback?.id === id ? player.playback.status : null;
  const label =
    status === "playing"
      ? I18nKey.VOICE$PAUSE
      : status === "paused"
        ? I18nKey.VOICE$RESUME
        : I18nKey.VOICE$READ;
  const Icon =
    status === "playing"
      ? Pause
      : status === "paused"
        ? Play
        : status === "loading"
          ? Loader2
          : Volume2;
  return (
    <>
      <button
        type="button"
        data-testid="read-aloud"
        data-voice-active={status ? "" : undefined}
        disabled={status === "loading"}
        aria-busy={status === "loading"}
        aria-label={t(label)}
        title={t(label)}
        className={`${chatInputIconButtonClassName} size-8 [@media(pointer:coarse)]:size-11 disabled:cursor-wait`}
        onClick={() => {
          if (status === "playing") player.pause();
          else if (status === "paused") player.resume();
          else player.start(id, message);
        }}
      >
        <Icon
          size={16}
          className={status === "loading" ? "animate-spin" : undefined}
        />
      </button>
      {status && (
        <button
          type="button"
          data-testid="stop-read-aloud"
          className={`${chatInputIconButtonClassName} size-8 [@media(pointer:coarse)]:size-11`}
          aria-label={t(I18nKey.VOICE$STOP)}
          title={t(I18nKey.VOICE$STOP)}
          onClick={player.stop}
        >
          <Square size={15} />
        </button>
      )}
    </>
  );
}
