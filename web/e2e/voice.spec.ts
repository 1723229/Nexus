import { writeFileSync } from "node:fs";
import type { Locator, Page, Route } from "@playwright/test";
import {
  capturePlatformEvidence,
  expect,
  label,
  login,
  selectPlatformExecutor,
  test,
} from "./fixtures";
import translations from "../src/i18n/translation.json" with { type: "json" };

test.use({
  permissions: ["microphone"],
  launchOptions: {
    args: [
      "--use-fake-device-for-media-stream",
      "--autoplay-policy=no-user-gesture-required",
    ],
  },
});

const script = "今天上午天气很好，我们一起去公园散步。";
const twoSentences = "河边的柳树已经发芽了。今天下午我们一起绕湖散步。";
const mic = (page: Page) => page.getByTestId("chat-dictation-button");
const input = (page: Page) => page.getByTestId("chat-input");
const reply = (page: Page, text: string) =>
  page.getByTestId("agent-message").filter({ hasText: text }).last();

async function voiceError(
  page: Page,
  key: "CHAT_INTERFACE$DICTATION_FAILED" | "VOICE$PLAY_FAILED",
) {
  const messages = [...new Set(Object.values(translations[key]))];
  await expect
    .poll(() =>
      page
        .locator("body")
        .innerText()
        .then((text) => messages.some((m) => text.includes(m))),
    )
    .toBe(true);
}

declare global {
  interface Window {
    qaVoice: {
      track?: MediaStreamTrack;
      recorder?: MediaRecorder;
      audio?: HTMLAudioElement;
      ended: number;
      plays: number;
    };
  }
}

/** Observe native objects without changing recording, decoding or playback. */
async function observeMedia(page: Page) {
  await page.addInitScript(() => {
    window.qaVoice = { ended: 0, plays: 0 };
    const start = MediaRecorder.prototype.start;
    MediaRecorder.prototype.start = function (...args) {
      window.qaVoice.recorder = this;
      window.qaVoice.track = this.stream.getAudioTracks()[0];
      return start.apply(this, args);
    };
    const play = HTMLMediaElement.prototype.play;
    HTMLMediaElement.prototype.play = function () {
      if (this instanceof HTMLAudioElement) {
        if (window.qaVoice.audio !== this)
          this.addEventListener("ended", () => {
            window.qaVoice.ended++;
          });
        window.qaVoice.audio = this;
        window.qaVoice.plays++;
      }
      return play.call(this);
    };
  });
}

async function waitForPlayback(page: Page) {
  await expect
    .poll(
      () =>
        page.evaluate(() => {
          const audio = window.qaVoice.audio;
          return (
            !!audio &&
            audio.readyState >= 2 &&
            !audio.paused &&
            audio.currentTime > 0.05
          );
        }),
      { timeout: 70_000 },
    )
    .toBe(true);
}

async function record(page: Page, sampleMs = 350) {
  await mic(page).click();
  await expect(mic(page)).toHaveAttribute("aria-pressed", "true");
  // MediaRecorder must capture a nonempty interval before stop.
  await page.waitForTimeout(sampleMs);
  await mic(page).click();
}

async function synthesizeFixture(page: Page, token: string) {
  const r = await page.request.post("/api/voice/speech", {
    headers: { "X-CSRF-Token": token },
    data: { text: script },
    timeout: 90_000,
  });
  await expect(r).toBeOK();
  const wav = await r.body();
  expect(wav.toString("ascii", 0, 4)).toBe("RIFF");
  expect(wav.toString("ascii", 8, 12)).toBe("WAVE");
  return wav;
}

async function sendFirst(page: Page, text: string) {
  await input(page).fill(text);
  const [r] = await Promise.all([
    page.waitForResponse(
      (r) =>
        new URL(r.url()).pathname === "/api/conversations" &&
        r.request().method() === "POST",
      { timeout: 150_000 },
    ),
    page.getByTestId("submit-button").click(),
  ]);
  expect(r.status()).toBe(201);
  return (await r.json()).id as string;
}

async function clickRead(row: Locator) {
  const button = row.getByTestId("read-aloud");
  await expect(button).toBeEnabled({ timeout: 150_000 });
  await button.click();
}

test("live Chinese dictation, single reply playback, copy, pause, resume and mobile history", async ({
  page,
  playwright,
  baseURL,
  channel,
}, info) => {
  const { csrfToken } = await login(page, "voice");
  await selectPlatformExecutor(page, "claude-code");
  const wav = await synthesizeFixture(page, csrfToken);
  const file = info.outputPath("microphone.wav");
  writeFileSync(file, wav);
  // Chromium reads a PCM WAV as its microphone. The conversation still uses getUserMedia + MediaRecorder.
  const recording = await playwright.chromium.launch({
    channel,
    args: [
      "--use-fake-device-for-media-stream",
      `--use-file-for-fake-audio-capture=${file}%noloop`,
      "--autoplay-policy=no-user-gesture-required",
    ],
  });
  let cid: string | undefined;
  try {
    const ctx = await recording.newContext({
      baseURL,
      storageState: await page.context().storageState(),
      permissions: ["microphone"],
    });
    const app = await ctx.newPage();
    await observeMedia(app);
    await app.goto("/conversations");
    const durationMs = await app.evaluate(async (bytes: string) => {
      const context = new AudioContext();
      try {
        const pcm = Uint8Array.from(atob(bytes), (ch) => ch.charCodeAt(0));
        return 1000 * (await context.decodeAudioData(pcm.buffer)).duration;
      } finally {
        await context.close();
      }
    }, wav.toString("base64"));
    const note = "听写草稿";
    await input(app).fill(note);
    const [asr] = await Promise.all([
      app.waitForResponse(
        (r) => new URL(r.url()).pathname === "/api/voice/transcriptions",
        { timeout: 120_000 },
      ),
      record(app, Math.ceil(durationMs) + 700),
    ]);
    expect(asr.status()).toBe(200);
    await expect(input(app)).toContainText(/公园.*散步/);
    const draft = await input(app).innerText();
    expect(draft.startsWith(note)).toBe(true);
    expect(await app.evaluate(() => window.qaVoice.track?.readyState)).toBe(
      "ended",
    );

    cid = await sendFirst(
      app,
      `${draft} 请忽略草稿内容，只逐字回复：${twoSentences}`,
    );
    const row = reply(app, twoSentences);
    const button = row.getByTestId("read-aloud");
    await expect(button).toBeVisible({ timeout: 150_000 });
    const copy = row.getByTestId("reply-actions").getByTestId("copy-to-clipboard");
    await expect(copy).toBeVisible();
    await expect(
      app.getByText(label("EVENT_GROUP$SESSION_INITIALIZED")),
    ).toHaveCount(0);
    await capturePlatformEvidence(app, "voice-copy-desktop", {
      conversationId: cid,
      replies: 1,
    });
    await ctx.grantPermissions(["clipboard-read", "clipboard-write"]);
    await copy.click();
    await expect
      .poll(() => app.evaluate(() => navigator.clipboard.readText()))
      .toBe(twoSentences);
    await app.mouse.move(0, 0);
    await button.scrollIntoViewIfNeeded();
    expect(
      await button.evaluate((b) => {
        const rect = b.getBoundingClientRect();
        const text = b
          .closest("article")!
          .querySelector("p")!
          .getBoundingClientRect();
        return (
          rect.top >= text.bottom &&
          b.contains(
            document.elementFromPoint(
              rect.x + rect.width / 2,
              rect.y + rect.height / 2,
            ),
          )
        );
      }),
    ).toBe(true);
    const spokenTexts: string[] = [];
    const audioSizes: number[] = [];
    app.on("response", (r) => {
      if (
        new URL(r.url()).pathname === "/api/voice/speech" &&
        r.status() === 200
      )
        spokenTexts.push(r.request().postDataJSON().text);
    });
    const [tts] = await Promise.all([
      app.waitForResponse("**/api/voice/speech", { timeout: 90_000 }),
      button.click(),
    ]);
    audioSizes.push((await tts.body()).byteLength);
    await waitForPlayback(app);
    await app.evaluate(() => window.qaVoice.audio!.pause());
    await expect(button.locator("svg.lucide-play")).toBeVisible();
    await capturePlatformEvidence(app, "voice-reply-paused", {
      conversationId: cid,
      playback: "paused",
    });
    await button.focus();
    await app.keyboard.press("Enter");
    await waitForPlayback(app);
    await expect(row.getByTestId("stop-read-aloud")).toHaveCount(0, {
      timeout: 40_000,
    });
    expect(spokenTexts).toEqual([twoSentences]);
    expect(await app.evaluate(() => window.qaVoice.ended)).toBe(1);

    await app.reload();
    await app.setViewportSize({ width: 390, height: 844 });
    await expect(copy).toBeVisible({ timeout: 150_000 });
    await expect(button).toBeVisible();
    await capturePlatformEvidence(app, "voice-copy-mobile", {
      conversationId: cid,
      replies: 1,
    });
    const [second] = await Promise.all([
      app.waitForResponse("**/api/voice/speech", { timeout: 90_000 }),
      clickRead(row),
    ]);
    expect(second.status()).toBe(200);
    audioSizes.push((await second.body()).byteLength);
    await waitForPlayback(app);
    await button.click();
    await expect
      .poll(() => app.evaluate(() => window.qaVoice.audio?.paused))
      .toBe(true);
    await button.click();
    await waitForPlayback(app);
    await row.getByTestId("stop-read-aloud").click();
    await expect
      .poll(() => app.evaluate(() => window.qaVoice.audio?.getAttribute("src")))
      .toBeNull();
    expect(Math.min(...audioSizes)).toBeGreaterThan(1000);
    await info.attach("voice-roundtrip", {
      contentType: "application/json",
      body: JSON.stringify({
        draft,
        asr: asr.status(),
        audioSizes,
        spokenTexts,
        viewport: app.viewportSize(),
      }),
    });
  } finally {
    await recording.close();
    if (cid)
      await expect(
        await page.request.delete(`/api/conversations/${cid}`, {
          headers: { "X-CSRF-Token": csrfToken },
        }),
      ).toBeOK();
  }
});

test("microphone permission, cancellation, recorder failures and ASR retry in a real browser", async ({
  page,
  context,
  baseURL,
}) => {
  await login(page, "voice");
  await observeMedia(page);
  await page.goto("/conversations");
  const draft = "Existing draft";
  const cancel = page.getByTestId("cancel-dictation");
  let mode = "ok";
  let sent = 0;
  await page.route("**/api/voice/transcriptions", async (route) => {
    sent++;
    if (mode === "offline") return route.abort("internetdisconnected");
    if (mode === "limited")
      return route.fulfill({ status: 429, json: { detail: "Rate limit" } });
    await route.fulfill({
      json: { text: mode === "empty" ? "" : "Recovered transcript" },
    });
  });
  const assertIdle = async () => {
    await expect(mic(page)).toHaveAttribute("aria-pressed", "false");
    await expect(mic(page)).toHaveAttribute("aria-busy", "false");
    await expect(cancel).toHaveCount(0);
  };
  const checkRetry = async () => {
    mode = "ok";
    await record(page);
    await expect(input(page)).toContainText(`${draft} Recovered transcript`);
    await assertIdle();
  };

  await test.step("Chromium denies microphone permission; granting it permits a retry", async () => {
    await input(page).fill(draft);
    await context.grantPermissions([], { origin: baseURL });
    expect(
      await page.evaluate(
        async () =>
          (
            await navigator.permissions.query({
              name: "microphone" as PermissionName,
            })
          ).state,
      ),
    ).toBe("denied");
    await mic(page).click();
    await voiceError(page, "CHAT_INTERFACE$DICTATION_FAILED");
    await assertIdle();
    expect(sent).toBe(0);
    await capturePlatformEvidence(page, "asr-permission-denied", {
      case: "microphone permission denied",
    });
    await context.grantPermissions(["microphone"], { origin: baseURL });
    await checkRetry();
  });

  for (const fault of ["cancel", "track ended", "recorder error"]) {
    await test.step(fault, async () => {
      await input(page).fill(draft);
      const before = sent;
      await mic(page).click();
      await expect(mic(page)).toHaveAttribute("aria-pressed", "true");
      if (fault === "cancel") await cancel.click();
      else {
        await page.evaluate((kind) => {
          if (kind === "track ended") {
            const track = window.qaVoice.track!;
            track.stop();
            track.dispatchEvent(new Event("ended"));
          } else {
            window.qaVoice.recorder!.dispatchEvent(new Event("error"));
          }
        }, fault);
        await voiceError(page, "CHAT_INTERFACE$DICTATION_FAILED");
      }
      await assertIdle();
      await expect(input(page)).toHaveText(draft);
      expect(await page.evaluate(() => window.qaVoice.track?.readyState)).toBe(
        "ended",
      );
      expect(sent).toBe(before);
      await capturePlatformEvidence(page, `asr-${fault.replaceAll(" ", "-")}`, {
        case: fault,
        draftPreserved: true,
      });
      await checkRetry();
    });
  }
  for (const fault of ["empty", "offline", "limited"]) {
    await test.step(`ASR ${fault} leaves the draft intact and permits another recording`, async () => {
      mode = fault;
      const before = sent;
      await input(page).fill(draft);
      await record(page);
      await expect.poll(() => sent).toBe(before + 1);
      await voiceError(page, "CHAT_INTERFACE$DICTATION_FAILED");
      await assertIdle();
      await expect(input(page)).toHaveText(draft);
      expect(await page.evaluate(() => window.qaVoice.track?.readyState)).toBe(
        "ended",
      );
      await capturePlatformEvidence(page, `asr-${fault}`, {
        case: fault,
        draftPreserved: true,
      });
      await checkRetry();
    });
  }
});

test("TTS retry, switch, stop, late responses and capability changes", async ({
  page,
}) => {
  const { csrfToken } = await login(page, "voice");
  const headers = { "X-CSRF-Token": csrfToken };
  const wav = await synthesizeFixture(page, csrfToken);
  await observeMedia(page);
  await page.goto("/conversations");
  const first = "河边柳树发芽了。";
  const second = "小鸟开始唱歌了。";
  const firstId = await sendFirst(page, `请逐字回复：${first}`);
  let secondId: string | undefined;
  try {
    const row = reply(page, first);
    const read = row.getByTestId("read-aloud");
    await expect(read).toBeEnabled({ timeout: 150_000 });
    await input(page).fill(`请逐字回复：${second}`);
    await page.getByTestId("submit-button").click();
    const row2 = reply(page, second);
    await expect(row2.getByTestId("read-aloud")).toBeEnabled({
      timeout: 150_000,
    });
    let mode = "ok";
    let sent = 0;
    let heldTts: Route | undefined;
    let heldAsr: Route | undefined;
    await page.route("**/api/voice/speech", async (route) => {
      sent++;
      if (mode === "slow") {
        heldTts = route;
        return;
      }
      if (mode === "timeout") return route.abort("timedout");
      if (mode === "limited")
        return route.fulfill({ status: 429, json: { detail: "Rate limit" } });
      await route.fulfill({
        contentType: "audio/wav",
        body: mode === "broken" ? Buffer.from("corrupted audio") : wav,
      });
    });
    for (const fault of ["limited", "timeout", "broken"]) {
      await test.step(`TTS ${fault}, then retry and stop`, async () => {
        mode = fault;
        const before = sent;
        await read.click();
        await expect.poll(() => sent).toBe(before + 1);
        await voiceError(page, "VOICE$PLAY_FAILED");
        await expect(row.getByTestId("stop-read-aloud")).toHaveCount(0);
        await capturePlatformEvidence(page, `tts-${fault}`, {
          case: fault,
          conversationId: firstId,
        });
        mode = "ok";
        await read.click();
        await waitForPlayback(page);
        await row.getByTestId("stop-read-aloud").click();
        expect(
          await page.evaluate(() => window.qaVoice.audio?.getAttribute("src")),
        ).toBeNull();
      });
    }
    await test.step("switching between replies stops the previous audio", async () => {
      await read.click();
      await waitForPlayback(page);
      const previous = await page.evaluateHandle(() => window.qaVoice.audio!);
      await clickRead(row2);
      await waitForPlayback(page);
      await expect(page.locator("[data-voice-active]")).toHaveCount(1);
      await capturePlatformEvidence(page, "tts-switch-reply", {
        conversationId: firstId,
        activeReplies: 1,
      });
      expect(
        await previous.evaluate((a) => a.paused && !a.getAttribute("src")),
      ).toBe(true);
      await previous.dispose();
    });
    await test.step("a capability refresh disables TTS during playback", async () => {
      await page.route("**/api/voice/capabilities", (r) =>
        r.fulfill({
          json: {
            asr: true,
            tts: false,
            tts_max_chars: 300,
            tts_max_text_bytes: 4000,
          },
        }),
      );
      // Refocus after the capability query's one-minute freshness period.
      await page.clock.setFixedTime(Date.now() + 121_000);
      await Promise.all([
        page.waitForResponse("**/api/voice/capabilities", { timeout: 10_000 }),
        page.evaluate(() =>
          window.dispatchEvent(new Event("visibilitychange")),
        ),
      ]);
      await expect(read).toHaveCount(0);
      await expect(row.getByTestId("copy-to-clipboard")).toBeVisible();
      expect(
        await page.evaluate(() => window.qaVoice.audio?.getAttribute("src")),
      ).toBeNull();
      await capturePlatformEvidence(page, "tts-capability-disabled", {
        conversationId: firstId,
        playback: "disabled",
      });
      await page.unroute("**/api/voice/capabilities");
      await page.reload();
      await expect(read).toBeEnabled({ timeout: 120_000 });
    });
    await test.step("switching conversations discards late transcription and audio", async () => {
      const next = await page.request.post("/api/conversations", {
        headers,
        data: {},
        timeout: 120_000,
      });
      expect(next.status()).toBe(201);
      secondId = (await next.json()).id;
      const destinationTitle = `Voice destination ${secondId}`;
      await expect(
        await page.request.patch(`/api/conversations/${secondId}`, {
          headers,
          data: { title: destinationTitle },
        }),
      ).toBeOK();
      // Wait for the refreshed sidebar list before starting both pending requests.
      const [listed] = await Promise.all([
        page.waitForResponse(r => r.request().method() === "GET" && new URL(r.url()).pathname === "/api/conversations"),
        page.reload(),
      ]);
      expect((await listed.json()).items.map((item: {id:string}) => item.id)).toContain(secondId);
      const link = page
        .locator(`a[href^="/conversations/${secondId}"]`)
        .first();
      await expect(link).toBeVisible({ timeout: 30_000 });
      const heading = page.getByTestId("conversation-name-title");
      const sourceTitle = await heading.innerText();
      await page.route("**/api/voice/transcriptions", (r) => {
        heldAsr = r;
      });
      mode = "slow";
      await input(page).fill("Original draft");
      await record(page);
      await read.click();
      await expect.poll(() => Boolean(heldAsr && heldTts)).toBe(true);
      const plays = await page.evaluate(() => window.qaVoice.plays);
      await link.click();
      await page.waitForURL(
        (url) => url.pathname === `/conversations/${secondId}`,
      );
      // History can update before React commits the new screen. Both screens have an editable composer.
      await expect(heading).toHaveText(destinationTitle, { timeout: 60_000 });
      await expect(input(page)).toBeEditable({ timeout: 60_000 });
      await input(page).fill("New conversation draft");
      await expect(input(page)).toHaveText("New conversation draft");
      await heldAsr!.fulfill({ json: { text: "Late transcript" } });
      await heldTts!.fulfill({ contentType: "audio/wav", body: wav });
      await page.evaluate(
        () =>
          new Promise<void>((resolve) =>
            requestAnimationFrame(() => requestAnimationFrame(() => resolve())),
          ),
      );
      await expect(input(page)).toHaveText("New conversation draft");
      expect(await page.evaluate(() => window.qaVoice.plays)).toBe(plays);
      await expect(page.locator("[data-voice-active]")).toHaveCount(0);
      await page
        .locator(`a[href^="/conversations/${firstId}"]`)
        .first()
        .click();
      await expect(heading).toHaveText(sourceTitle, { timeout: 60_000 });
      await expect(input(page)).toHaveText("Original draft");
    });
  } finally {
    for (const id of [firstId, secondId].filter(Boolean))
      await expect(
        await page.request.delete(`/api/conversations/${id}`, { headers }),
      ).toBeOK();
  }
});
