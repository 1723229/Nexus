import { AgentServerClient } from "@nexus/client/clients";
import { getAgentServerClientOptions } from "./agent-server-client-options";

export interface VoiceCapabilities {
  asr: boolean;
  tts: boolean;
  tts_max_chars: number;
  tts_max_text_bytes: number;
}

const client = () => new AgentServerClient(getAgentServerClientOptions());

export async function getVoiceCapabilities(signal: AbortSignal) {
  return client().get<VoiceCapabilities>("/api/voice/capabilities", { signal });
}

export async function transcribeRecording(audio: Blob, signal: AbortSignal) {
  const form = new FormData();
  const extension = audio.type.split(/[/;]/)[1] || "webm";
  form.append("file", audio, `dictation.${extension}`);
  const data = await client().post<{
    text: string;
    segments?: { text: string }[];
  }>("/api/voice/transcriptions", form, {
    signal,
    timeoutSeconds: 8 * 60 * 60,
  });
  // MOSS includes timecodes and speaker labels in text. Segments carry the words alone.
  return (
    data.segments
      ?.map((s) => s.text.trim())
      .filter(Boolean)
      .join(" ") || data.text.trim()
  );
}

export async function synthesizeSpeech(text: string, signal: AbortSignal) {
  return client().post<Blob>(
    "/api/voice/speech",
    { text },
    { responseType: "blob", signal, timeoutSeconds: 600 },
  );
}
