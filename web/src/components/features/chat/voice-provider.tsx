import React from "react";
import { useLocation } from "react-router";
import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { getVoiceCapabilities, synthesizeSpeech } from "#/api/voice-service";
import { getAgentServerClientOptions } from "#/api/agent-server-client-options";
import { speechSegments } from "#/utils/speech-segments";
import { displayErrorToast } from "#/utils/custom-toast-handlers";
import { I18nKey } from "#/i18n/declaration";

export const VoiceCapabilitiesContext = React.createContext<{
  asr?: boolean;
  tts?: boolean;
}>({});
type Playback = { id: string; status: "loading" | "playing" | "paused" };
interface ReadAloud {
  playback: Playback | null;
  start: (id: string, message: string) => void;
  pause: () => void;
  resume: () => void;
  stop: () => void;
}
export const ReadAloudContext = React.createContext<ReadAloud | null>(null);

export function VoiceProvider({ children }: React.PropsWithChildren) {
  const { t } = useTranslation("nexus");
  const { pathname } = useLocation();
  const { host } = getAgentServerClientOptions();
  const { data } = useQuery({
    queryKey: ["voice-capabilities", host],
    queryFn: ({ signal }) => getVoiceCapabilities(signal),
    staleTime: 60_000,
  });
  const [playback, setPlayback] = React.useState<Playback | null>(null);
  const current = React.useRef<{
    controller: AbortController;
    audio: HTMLAudioElement;
    id: string;
  } | null>(null);

  const stop = React.useCallback(() => {
    const session = current.current;
    current.current = null;
    if (session) {
      session.controller.abort();
      session.audio.onended = null;
      session.audio.onerror = null;
      session.audio.onpause = null;
      session.audio.onplaying = null;
      session.audio.pause();
      if (session.audio.src) URL.revokeObjectURL(session.audio.src);
      session.audio.removeAttribute("src");
      session.audio.load();
    }
    setPlayback(null);
  }, []);
  React.useLayoutEffect(() => stop, [pathname, host, data?.tts, stop]);

  const fail = () => {
    stop();
    displayErrorToast(t(I18nKey.VOICE$PLAY_FAILED));
  };
  const resume = async () => {
    const session = current.current;
    if (!session) return;
    try {
      await session.audio.play();
      if (!session.controller.signal.aborted)
        setPlayback({ id: session.id, status: "playing" });
    } catch (error) {
      if (session.controller.signal.aborted) return;
      // Browsers requiring a fresh user gesture let the user start the ready audio.
      if (error instanceof DOMException && error.name === "NotAllowedError") {
        setPlayback({ id: session.id, status: "paused" });
      } else fail();
    }
  };
  const start = (id: string, message: string) => {
    stop();
    if (!data?.tts) return;
    const controller = new AbortController();
    const audio = new Audio();
    current.current = { controller, audio, id };
    const { signal } = controller;
    try {
      const chunks = speechSegments(
        message,
        data.tts_max_chars,
        data.tts_max_text_bytes,
      );
      if (!chunks.length) {
        stop();
        displayErrorToast(t(I18nKey.VOICE$NO_TEXT));
        return;
      }
      let nextIndex = 0;
      const next = async () => {
        if (signal.aborted) return;
        if (nextIndex >= chunks.length) {
          stop();
          return;
        }
        setPlayback({ id, status: "loading" });
        try {
          const blob = await synthesizeSpeech(chunks[nextIndex++], signal);
          if (signal.aborted) return;
          if (audio.src) URL.revokeObjectURL(audio.src);
          audio.src = URL.createObjectURL(blob);
          await resume();
        } catch {
          if (!signal.aborted) fail();
        }
      };
      audio.onerror = () => {
        if (!signal.aborted) fail();
      };
      audio.onpause = () => {
        if (
          !signal.aborted &&
          audio.paused &&
          !audio.ended &&
          audio.readyState > 0
        )
          setPlayback({ id, status: "paused" });
      };
      audio.onplaying = () => {
        if (!signal.aborted && !audio.paused)
          setPlayback({ id, status: "playing" });
      };
      audio.onended = next;
      void next();
    } catch {
      fail();
    }
  };
  const pause = () => {
    const session = current.current;
    if (session) {
      session.audio.pause();
      setPlayback({ id: session.id, status: "paused" });
    }
  };
  return (
    <VoiceCapabilitiesContext.Provider value={data ?? {}}>
      <ReadAloudContext.Provider
        value={{ playback, start, pause, resume, stop }}
      >
        {children}
      </ReadAloudContext.Provider>
    </VoiceCapabilitiesContext.Provider>
  );
}
