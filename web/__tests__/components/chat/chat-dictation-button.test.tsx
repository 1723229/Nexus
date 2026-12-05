import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ChatDictationButton } from "#/components/features/chat/chat-dictation-button";
import { VoiceCapabilitiesContext } from "#/components/features/chat/voice-provider";
import { transcribeRecording } from "#/api/voice-service";
import { displayErrorToast } from "#/utils/custom-toast-handlers";

vi.mock("#/api/voice-service", () => ({ transcribeRecording: vi.fn() }));
vi.mock("#/utils/custom-toast-handlers", () => ({
  displayErrorToast: vi.fn(),
}));

class Recorder {
  mimeType = "audio/webm";
  state = "inactive";
  ondataavailable?: (event: { data: Blob }) => void;
  onstop?: () => void;
  start() {
    this.state = "recording";
  }
  stop() {
    this.state = "inactive";
    this.ondataavailable?.({ data: new Blob(["recording"]) });
    this.onstop?.();
  }
}
const stopTrack = vi.fn();
const track = Object.assign(new EventTarget(), { stop: stopTrack });
const stream = { getTracks: () => [track] };
const getUserMedia = vi.fn();
const onTranscript = vi.fn();
const button = () => screen.getByTestId("chat-dictation-button");
const element = (key = "one", enabled = true, disabled = false) => (
  <VoiceCapabilitiesContext.Provider value={{ asr: enabled, tts: false }}>
    <ChatDictationButton
      key={key}
      onTranscript={onTranscript}
      disabled={disabled}
    />
  </VoiceCapabilitiesContext.Provider>
);
beforeEach(() => {
  vi.resetAllMocks();
  getUserMedia.mockResolvedValue(stream);
  vi.stubGlobal("navigator", { mediaDevices: { getUserMedia } });
  vi.stubGlobal("MediaRecorder", Recorder);
});
afterEach(() => vi.unstubAllGlobals());
async function record() {
  fireEvent.click(button());
  await waitFor(() => expect(button()).toHaveAttribute("aria-pressed", "true"));
}

describe("platform dictation", () => {
  it("shows why the mic is disabled for the platform or browser", () => {
    const ui = render(element("one", false));
    expect(button()).toBeDisabled();
    const platformReason = button().title;
    expect(platformReason).toBeTruthy();
    vi.stubGlobal("MediaRecorder", undefined);
    ui.rerender(element());
    expect(button()).toBeDisabled();
    expect(button().title).toBeTruthy();
    expect(button().title).not.toBe(platformReason);
  });
  it("returns one transcript and releases the microphone even if input becomes read-only", async () => {
    vi.mocked(transcribeRecording).mockResolvedValue("你好");
    const ui = render(element());
    await record();
    ui.rerender(element("one", true, true));
    fireEvent.click(button());
    await waitFor(() =>
      expect(onTranscript).toHaveBeenCalledExactlyOnceWith("你好"),
    );
    expect(vi.mocked(transcribeRecording).mock.calls[0][0].type).toBe(
      "audio/webm",
    );
    expect(stopTrack).toHaveBeenCalledOnce();
  });
  it("cancels a pending permission request and releases a late microphone grant", async () => {
    let grant!: (value: typeof stream) => void;
    getUserMedia.mockReturnValue(
      new Promise((resolve) => {
        grant = resolve;
      }),
    );
    render(element());
    fireEvent.click(button());
    fireEvent.click(button());
    fireEvent.click(screen.getByTestId("cancel-dictation"));
    await act(async () => grant(stream));
    expect(stopTrack).toHaveBeenCalledOnce();
    expect(getUserMedia).toHaveBeenCalledOnce();
    expect(transcribeRecording).not.toHaveBeenCalled();
  });
  it.each(["cancel", "navigate"])(
    "discards a late result after %s",
    async (how) => {
      let finish!: (value: string) => void;
      vi.mocked(transcribeRecording).mockReturnValue(
        new Promise((resolve) => {
          finish = resolve;
        }),
      );
      const ui = render(element());
      await record();
      fireEvent.click(button());
      if (how === "cancel")
        fireEvent.click(screen.getByTestId("cancel-dictation"));
      else ui.rerender(element("two"));
      expect(vi.mocked(transcribeRecording).mock.calls[0][1].aborted).toBe(
        true,
      );
      await act(async () => finish("previous conversation"));
      expect(onTranscript).not.toHaveBeenCalled();
      expect(displayErrorToast).not.toHaveBeenCalled();
    },
  );
  it("recovers from denied microphone permission", async () => {
    getUserMedia.mockRejectedValue(new Error("NotAllowedError"));
    render(element());
    fireEvent.click(button());
    await waitFor(() => expect(displayErrorToast).toHaveBeenCalledOnce());
    expect(button()).toBeEnabled();
  });
  it("can discard a recording before upload", async () => {
    render(element());
    await record();
    fireEvent.click(screen.getByTestId("cancel-dictation"));
    expect(transcribeRecording).not.toHaveBeenCalled();
    expect(stopTrack).toHaveBeenCalled();
  });
  it("releases the microphone when ASR is disabled during capture", async () => {
    const ui = render(element());
    await record();
    ui.rerender(element("one", false));
    expect(button()).toBeDisabled();
    expect(stopTrack).toHaveBeenCalled();
    expect(transcribeRecording).not.toHaveBeenCalled();
  });
  it("discards interrupted input when the device reports its track ended", async () => {
    render(element());
    await record();
    act(() => {
      track.dispatchEvent(new Event("ended"));
    });
    await waitFor(() => expect(displayErrorToast).toHaveBeenCalledOnce());
    expect(button()).toHaveAttribute("aria-pressed", "false");
    expect(transcribeRecording).not.toHaveBeenCalled();
    await record();
  });
});
