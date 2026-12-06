import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { Link, MemoryRouter } from "react-router";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { getVoiceCapabilities, synthesizeSpeech } from "#/api/voice-service";
import { VoiceProvider } from "#/components/features/chat/voice-provider";
import { ReadAloudButton } from "#/components/features/chat/read-aloud-button";
import { speechSegments } from "#/utils/speech-segments";

vi.mock("#/api/voice-service", () => ({
  getVoiceCapabilities: vi.fn(),
  synthesizeSpeech: vi.fn(),
}));
const caps = {
  asr: true,
  tts: true,
  tts_max_chars: 300,
  tts_max_text_bytes: 32000,
};
const navigationLabel = "next";
class Player {
  static last: Player;
  src = "";
  onended?: () => void;
  onpause?: () => void;
  onplaying?: () => void;
  paused = false;
  ended = false;
  readyState = 4;
  play = vi.fn().mockResolvedValue(undefined);
  pause = vi.fn();
  load = vi.fn();
  removeAttribute = vi.fn();
  constructor() {
    Player.last = this;
  }
}
function mount(queries = new QueryClient()) {
  return render(
    <QueryClientProvider client={queries}>
      <MemoryRouter>
        <VoiceProvider>
          <ReadAloudButton id="a" message="甲。乙。" />
          <ReadAloudButton id="b" message="下一条。" />
          <Link to="/elsewhere">{navigationLabel}</Link>
        </VoiceProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}
beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(getVoiceCapabilities).mockResolvedValue(caps);
  vi.mocked(synthesizeSpeech).mockResolvedValue(new Blob(["audio"]));
  vi.stubGlobal("Audio", Player);
  vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:test");
  vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => {});
});
afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});
it("excludes reasoning and Markdown markup, bounds Unicode and escaped JSON", () => {
  const chunks = speechSegments(
    "<think>hidden</think>**中文😀**。\n[link](https://example.com)",
    4,
    7,
  );
  expect(chunks.join("")).toBe("中文😀。link");
  for (const s of chunks) {
    expect(Array.from(s).length).toBeLessThanOrEqual(4);
    expect(
      new TextEncoder().encode(JSON.stringify(s)).length - 2,
    ).toBeLessThanOrEqual(7);
  }
});
it("reads code and image descriptions and omits thought-only messages", () => {
  expect(speechSegments("```js\nconst count = 1\n```", 300, 32000)).toEqual([
    "const count = 1",
  ]);
  expect(speechSegments("![图表](figure.png)", 300, 32000)).toEqual(["图表"]);
  expect(speechSegments("<think>hidden</think>", 300, 32000)).toEqual([]);
});
it.each([
  ["Alpha beta gamma.", 10, 40, ["Alpha beta", "gamma."]],
  ["第一句话。第二句话。", 8, 100, ["第一句话。", "第二句话。"]],
  ['"甲" "乙" "丙"', 30, 10, ['"甲"', '"乙"', '"丙"']],
  ["one. two words", 9, 40, ["one.", "two words"]],
])(
  "preserves sentence or word boundaries for %s",
  (text, chars, bytes, expected) => {
    expect(speechSegments(text, chars, bytes)).toEqual(expected);
  },
);
it("reflects a pause and resume from the native player", async () => {
  mount();
  const [a] = await screen.findAllByTestId("read-aloud");
  fireEvent.click(a);
  await waitFor(() => expect(Player.last.play).toHaveBeenCalledOnce());
  const playingLabel = a.getAttribute("aria-label");
  act(() => {
    Player.last.paused = true;
    Player.last.onpause?.();
  });
  expect(a).not.toHaveAttribute("aria-label", playingLabel);
  act(() => {
    Player.last.paused = false;
    Player.last.onplaying?.();
  });
  expect(a).toHaveAttribute("aria-label", playingLabel);
  expect(synthesizeSpeech).toHaveBeenCalledOnce();
});
it("synthesizes multiple sentences as one continuous audio when they fit", async () => {
  mount();
  const [a] = await screen.findAllByTestId("read-aloud");
  fireEvent.click(a);
  await waitFor(() => expect(Player.last.play).toHaveBeenCalledOnce());
  expect(synthesizeSpeech).toHaveBeenCalledExactlyOnceWith(
    "甲。乙。",
    expect.any(AbortSignal),
  );
  await act(async () => Player.last.onended?.());
  expect(synthesizeSpeech).toHaveBeenCalledOnce();
  expect(screen.queryByTestId("stop-read-aloud")).toBeNull();
});

it("plays requests split by the provider limit in order and resumes without synthesizing twice", async () => {
  vi.mocked(getVoiceCapabilities).mockResolvedValue({
    ...caps,
    tts_max_chars: 2,
  });
  mount();
  const [a] = await screen.findAllByTestId("read-aloud");
  fireEvent.click(a);
  await waitFor(() => expect(Player.last.play).toHaveBeenCalledTimes(1));
  fireEvent.click(a);
  expect(Player.last.pause).toHaveBeenCalledOnce();
  fireEvent.click(a);
  await waitFor(() => expect(Player.last.play).toHaveBeenCalledTimes(2));
  expect(synthesizeSpeech).toHaveBeenCalledTimes(1);
  await act(async () => Player.last.onended?.());
  expect(vi.mocked(synthesizeSpeech).mock.calls.map(([s]) => s)).toEqual([
    "甲。",
    "乙。",
  ]);
  fireEvent.click(screen.getByTestId("stop-read-aloud"));
  expect(screen.queryByTestId("stop-read-aloud")).toBeNull();
  expect(URL.revokeObjectURL).toHaveBeenCalled();
});
it("stops active playback when the server disables TTS", async () => {
  const queries = new QueryClient();
  mount(queries);
  fireEvent.click((await screen.findAllByTestId("read-aloud"))[0]);
  await waitFor(() => expect(Player.last.play).toHaveBeenCalledOnce());
  act(() => {
    queries.setQueriesData(
      { queryKey: ["voice-capabilities"] },
      {
        ...caps,
        tts: false,
      },
    );
  });
  await waitFor(() => expect(screen.queryByTestId("read-aloud")).toBeNull());
  expect(Player.last.pause).toHaveBeenCalledOnce();
  expect(URL.revokeObjectURL).toHaveBeenCalledOnce();
  expect(vi.mocked(synthesizeSpeech).mock.calls[0][1].aborted).toBe(true);
});
it.each(["another reply", "navigation", "stop"])(
  "cancels delayed audio upon %s",
  async (why) => {
    let finish!: (audio: Blob) => void;
    vi.mocked(synthesizeSpeech).mockReturnValueOnce(
      new Promise((resolve) => {
        finish = resolve;
      }),
    );
    mount();
    const [a, b] = await screen.findAllByTestId("read-aloud");
    fireEvent.click(a);
    const old = Player.last;
    if (why === "another reply") fireEvent.click(b);
    else if (why === "navigation")
      fireEvent.click(screen.getByRole("link", { name: navigationLabel }));
    else fireEvent.click(screen.getByTestId("stop-read-aloud"));
    await act(async () => finish(new Blob(["old"])));
    expect(vi.mocked(synthesizeSpeech).mock.calls[0][1].aborted).toBe(true);
    expect(old.play).not.toHaveBeenCalled();
  },
);
