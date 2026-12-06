import { capturePlatformEvidence, expect, label, test } from "./fixtures";
import { finish, openReplyFixture, prompt } from "./reply-browser-fixture";

const subject = "整理供应商的交付风险";

test("an old unnamed conversation uses its first question in the header and sidebar", async ({
  page,
}) => {
  const replay = await openReplyFixture(page, {
    title: null,
    records: [prompt(subject), finish("已经整理完成。")],
  });
  const heading = page.getByTestId("conversation-name");
  await expect(heading.getByText(subject, { exact: true })).toBeVisible();
  await expect(
    page.getByRole("complementary").getByText(subject, { exact: true }),
  ).toBeVisible();
  await expect(page.getByText(/^Conversation [\da-f]{5}$/i)).toHaveCount(0);
  await expect
    .poll(() => replay.titleUpdates)
    .toEqual([{ fallback_title: subject }]);
  await page.reload();
  await expect(heading.getByText(subject, { exact: true })).toBeVisible();
  await capturePlatformEvidence(page, "chat-title-first-question", {
    scenario: "saved history",
  });
});

test("an attachment-only conversation uses its first filename", async ({
  page,
}) => {
  const replay = await openReplyFixture(page, {
    title: null,
    files: ["供应商合同.pdf"],
    records: [prompt("已添加新文件: 供应商合同.pdf"), finish("已经读取。")],
  });
  await expect(page.getByTestId("conversation-name")).toContainText(
    "供应商合同.pdf",
  );
  await expect
    .poll(() => replay.titleUpdates)
    .toEqual([{ fallback_title: "供应商合同.pdf" }]);
  await capturePlatformEvidence(page, "chat-title-attachment", {
    scenario: "attached file only",
  });
});

test("existing custom titles take priority over the first question", async ({
  page,
}) => {
  const custom = "用户手动改名";
  const replay = await openReplyFixture(page, {
    title: custom,
    records: [prompt(subject), finish("已经整理完成。")],
  });
  await expect(page.getByTestId("conversation-name")).toContainText(custom);
  await expect(
    page.getByRole("complementary").getByText(custom, { exact: true }),
  ).toBeVisible();
  expect(replay.titleUpdates).toEqual([]);
  await capturePlatformEvidence(page, "chat-title-preserve-rename", {
    scenario: "named history",
  });
});

test("loading only the end of an old chat cannot persist a follow-up as its title", async ({
  page,
}) => {
  const replay = await openReplyFixture(page, {
    title: null,
    olderCount: 2,
    records: [
      prompt(subject),
      finish("给出初步结果。", undefined, "first-reply"),
      { ...prompt("请继续检查第二项"), id: "follow-up" },
      finish(
        Array.from(
          { length: 28 },
          (_, index) => `第二项结果 ${index + 1}。`,
        ).join("\n\n"),
      ),
    ],
  });
  const heading = page.getByTestId("conversation-name");
  await expect(heading).toContainText(label("CONVERSATION$UNTITLED"));
  await expect(
    page.getByText("请继续检查第二项", { exact: true }),
  ).toBeVisible();
  expect(replay.titleUpdates).toEqual([]);
  await capturePlatformEvidence(page, "chat-title-history-tail", {
    olderLoaded: false,
  });
  const scroll = page.getByTestId("chat-scroll-container");
  await scroll.hover();
  await page.mouse.wheel(0, -4000);
  await expect(heading).toContainText(subject);
  await expect
    .poll(() => replay.titleUpdates)
    .toEqual([{ fallback_title: subject }]);
  await capturePlatformEvidence(page, "chat-title-history-start", {
    olderLoaded: true,
  });
});

test("the generated title replaces a provisional title after metadata is refreshed", async ({
  page,
}) => {
  const replay = await openReplyFixture(page, {
    title: null,
    fallbackTitle: subject,
    records: [prompt(subject), finish("已经整理完成。")],
  });
  const heading = page.getByTestId("conversation-name");
  await expect(heading).toContainText(subject);
  replay.setTitle("供应商交付风险清单");
  await page.reload();
  await expect(heading).toContainText("供应商交付风险清单");
  await expect(
    page
      .getByRole("complementary")
      .getByText("供应商交付风险清单", { exact: true }),
  ).toBeVisible();
  expect(replay.titleUpdates).toEqual([]);
  await capturePlatformEvidence(page, "chat-title-generated", {
    scenario: "automatic title",
  });
});

test("a long Chinese subject stays readable and never displays an internal ID", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const firstMessage = "核对供应商交付承诺与采购合同的差异。".repeat(8);
  const abbreviated = `${firstMessage.slice(0, 63)}…`;
  const replay = await openReplyFixture(page, {
    title: null,
    records: [prompt(firstMessage), finish("已核对。")],
  });
  const heading = page.getByTestId("conversation-name-title");
  await expect(heading).toHaveText(abbreviated);
  await expect(heading).toHaveAttribute("title", abbreviated);
  await expect
    .poll(() => replay.titleUpdates)
    .toEqual([{ fallback_title: abbreviated }]);
  await expect(page.getByText(/^Conversation [\da-f]{5}$/i)).toHaveCount(0);
  await capturePlatformEvidence(page, "chat-title-long-chinese-mobile", {
    scenario: "first question on a narrow screen",
  });
});
