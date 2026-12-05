import React from "react";
import { transcribeRecording } from "#/api/voice-service";

export type DictationStatus =
  "idle" | "starting" | "recording" | "transcribing";

interface Session {
  controller: AbortController;
  recorder?: MediaRecorder;
  stream?: MediaStream;
  submit?: boolean;
}

export function useDictation({
  onTranscript,
  onError,
}: {
  onTranscript: (text: string) => void;
  onError: () => void;
}) {
  const [status, setStatus] = React.useState<DictationStatus>("idle");
  const current = React.useRef<Session | null>(null);
  const isSupported =
    typeof MediaRecorder !== "undefined" &&
    !!navigator.mediaDevices?.getUserMedia;

  const release = React.useCallback(() => {
    const session = current.current;
    current.current = null;
    if (!session) return;
    session.controller.abort();
    if (session.recorder?.state === "recording") session.recorder.stop();
    session.stream?.getTracks().forEach((track) => track.stop());
  }, []);
  React.useLayoutEffect(() => release, [release]);

  const cancel = () => {
    release();
    setStatus("idle");
  };

  const toggle = async () => {
    if (current.current) {
      if (current.current.recorder?.state === "recording") {
        current.current.submit = true;
        setStatus("transcribing");
        current.current.recorder.stop();
      }
      return;
    }
    const session: Session = { controller: new AbortController() };
    current.current = session;
    const { signal } = session.controller;
    const failed = () => {
      if (signal.aborted || current.current !== session) return;
      cancel();
      onError();
    };

    setStatus("starting");
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      if (signal.aborted) {
        stream.getTracks().forEach((track) => track.stop());
        return;
      }
      session.stream = stream;
      stream.getTracks().forEach((track) =>
        track.addEventListener(
          "ended",
          () => {
            if (!session.submit) failed();
          },
          { once: true, signal },
        ),
      );
      const recorder = new MediaRecorder(stream);
      session.recorder = recorder;
      const chunks: Blob[] = [];
      recorder.ondataavailable = ({ data }) => {
        if (data.size) chunks.push(data);
      };
      recorder.onerror = failed;
      recorder.onstop = async () => {
        stream.getTracks().forEach((track) => track.stop());
        if (signal.aborted) return;
        if (!session.submit) {
          failed();
          return;
        }
        setStatus("transcribing");
        try {
          const audio = new Blob(chunks, {
            type: recorder.mimeType || chunks[0]?.type,
          });
          if (!audio.size) throw new Error("Empty recording");
          const text = await transcribeRecording(audio, signal);
          if (signal.aborted) return;
          if (!text) throw new Error("Empty transcript");
          onTranscript(text);
          current.current = null;
          setStatus("idle");
        } catch {
          failed();
        }
      };
      recorder.start();
      setStatus("recording");
    } catch {
      failed();
    }
  };
  return { status, isSupported, toggle, cancel };
}
