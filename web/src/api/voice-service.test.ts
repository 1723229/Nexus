import { afterEach, expect, it, vi } from "vitest";
import { clearCsrfToken, setCsrfToken } from "@nexus/client";
import {
  getVoiceCapabilities,
  synthesizeSpeech,
  transcribeRecording,
} from "./voice-service";

vi.mock("./agent-server-client-options", () => ({
  getAgentServerClientOptions: () => ({ host: "https://voice.example" }),
}));

afterEach(() => {
  clearCsrfToken();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

it("sends recorded multipart audio and receives a speech Blob using the session transport", async () => {
  const send = vi
    .fn<typeof fetch>()
    .mockResolvedValueOnce(
      Response.json({
        text: "raw",
        segments: [{ text: "Hello" }, { text: "world" }],
      }),
    )
    .mockResolvedValueOnce(
      new Response("audio", { headers: { "Content-Type": "audio/wav" } }),
    );
  vi.stubGlobal("fetch", send);
  const timeout = vi.spyOn(AbortSignal, "timeout");
  setCsrfToken("voice-test-csrf");
  const { signal } = new AbortController();

  const recording = new Blob(["recording"], { type: "audio/webm;codecs=opus" });
  expect(await transcribeRecording(recording, signal)).toBe("Hello world");
  const [url, upload] = send.mock.calls[0];
  expect(url).toBe("https://voice.example/api/voice/transcriptions");
  expect(upload?.credentials).toBe("include");
  expect(new Headers(upload?.headers).get("X-CSRF-Token")).toBe(
    "voice-test-csrf",
  );
  expect(new Headers(upload?.headers).has("Content-Type")).toBe(false);
  const file = (upload?.body as FormData).get("file") as File;
  expect(file.name).toBe("dictation.webm");
  expect(file.size).toBe(recording.size);
  expect(timeout).toHaveBeenCalledWith(8 * 60 * 60 * 1000);

  const speech = await synthesizeSpeech("Read this", signal);
  expect(speech.type).toBe("audio/wav");
  expect(speech.size).toBe(5);
  expect(send.mock.calls[1][1]?.body).toBe(
    JSON.stringify({ text: "Read this" }),
  );
  expect(timeout).toHaveBeenCalledWith(600_000);
});

it("propagates caller cancellation to the in-flight fetch", async () => {
  const send = vi.fn<typeof fetch>(
    (_, init) =>
      new Promise<Response>((_, reject) => {
        init!.signal!.addEventListener(
          "abort",
          () => reject(init!.signal!.reason),
          { once: true },
        );
      }),
  );
  vi.stubGlobal("fetch", send);
  const controller = new AbortController();
  const request = getVoiceCapabilities(controller.signal);
  controller.abort();
  expect(send.mock.calls[0][1]?.signal?.aborted).toBe(true);
  await expect(request).rejects.toMatchObject({ name: "AbortError" });
});
