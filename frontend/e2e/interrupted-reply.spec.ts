import { expect, test, type Page } from "@playwright/test";
import { chatIds, finishedReplies, isSetupSummary404, seedLearner, watchForProblems } from "./support/seed-learner";

// A Tutor reply that doesn't finish: the learner presses Stop halfway (#65), edits the message
// they sent (#64), or the stream closes before its `done` event (#66). Real frontend and API,
// fixed Tutor replies (e2e/replies/); the Core reply streams slowly enough to press Stop.

const QUESTION = "How do I load a CSV file of payments";
const EDITED = "How do I look at the first rows of a DataFrame";
const FIRST_SENTENCE = /Let's look at how pandas reads a file\./;
const LAST_SENTENCE = /what type did pandas give it\?/;

/** Send a message, wait until the reply has started but not finished, and press Stop. */
async function stopHalfway(page: Page, text: string): Promise<void> {
  await page.getByPlaceholder("Type a message…").fill(text);
  await page.keyboard.press("Enter");
  await expect(page.getByText(FIRST_SENTENCE)).toBeVisible();
  await expect(finishedReplies(page)).toHaveCount(1); // only the opening has finished
  const stop = page.getByRole("button", { name: "Stop generating" });
  await stop.click();
  await expect(stop).toHaveCount(0);
}

test("Stop keeps the part of the reply already shown (#65)", async ({ page }) => {
  const problems = watchForProblems(page);
  const setup = await seedLearner(page);

  await stopHalfway(page, QUESTION);

  await expect(page.getByText(FIRST_SENTENCE)).toBeVisible();
  await expect(page.getByText("You stopped this reply.")).toBeVisible();
  await expect(finishedReplies(page)).toHaveCount(1); // the stopped reply isn't a finished one
  await expect(page.getByText(QUESTION, { exact: true })).toHaveCount(1);
  expect(problems.filter((p) => !isSetupSummary404(p, setup))).toEqual([]);
});

test("editing a message after Stop replaces it, and a reload agrees (#64)", async ({ page }) => {
  const problems = watchForProblems(page);
  const setup = await seedLearner(page);
  await stopHalfway(page, QUESTION);

  await test.step("edit the stopped message and wait for the new reply", async () => {
    await page.getByRole("button", { name: "Edit and resend" }).click();
    // Editing focuses the message's own textbox, which has no label of its own.
    const editBox = page.getByRole("textbox").and(page.locator(":focus"));
    await expect(editBox).toHaveValue(QUESTION);
    await editBox.fill(EDITED);
    await page.getByRole("button", { name: "Resend" }).click();
    await expect(page.getByText(LAST_SENTENCE)).toBeVisible();
    await expect(finishedReplies(page)).toHaveCount(2);
  });

  await test.step("after a reload, only the edited message is there", async () => {
    await page.reload();
    await expect(page.getByText(EDITED, { exact: true })).toHaveCount(1);
    await expect(page.getByText(QUESTION, { exact: true })).toHaveCount(0);
  });
  expect(problems.filter((p) => !isSetupSummary404(p, setup))).toEqual([]);
});

/** Cut the next reply stream before its `done` event: the real API answers, the page gets the cut body. */
async function cutNextStream(page: Page, userId: string, conversationId: string): Promise<void> {
  await page.route(`**/api/u/${userId}/conversations/${conversationId}/stream`, async (route) => {
    const response = await route.fetch();
    const body = await response.text();
    const cut = body.indexOf("event: done");
    expect(cut).toBeGreaterThan(0);
    await route.fulfill({ response, body: body.slice(0, cut) });
  }, { times: 1 });
}

/**
 * Hold the first messages GET sent after the stream started, until the test releases it, so the
 * test can check what the stream alone left on screen. `held` resolves once a GET is held.
 */
async function holdMessagesRefetch(page: Page, userId: string, conversationId: string) {
  let release!: () => void;
  const released = new Promise<void>((resolve) => (release = resolve));
  let markHeld!: () => void;
  const held = new Promise<void>((resolve) => (markHeld = resolve));
  let streamStarted = false;
  let holding = false;
  page.on("request", (req) => {
    if (req.url().endsWith(`/conversations/${conversationId}/stream`)) streamStarted = true;
  });
  await page.route(`**/api/u/${userId}/conversations/${conversationId}/messages`, async (route) => {
    if (!streamStarted || holding || route.request().method() !== "GET") return route.continue();
    holding = true;
    markHeld();
    await released;
    await route.continue();
  });
  return { held, release };
}

test("a reply whose stream closes before `done` isn't shown as complete (#66)", async ({ page }) => {
  const problems = watchForProblems(page);
  const setup = await seedLearner(page);
  const { userId, conversationId } = chatIds(page);
  const banner = page.getByText(/reply was cut off/);
  await cutNextStream(page, userId, conversationId);
  const refetch = await holdMessagesRefetch(page, userId, conversationId);

  await test.step("the cut stream alone: the text, marked unfinished, and the banner", async () => {
    await page.getByPlaceholder("Type a message…").fill(QUESTION);
    await page.keyboard.press("Enter");
    // The cut body still holds every delta, so the whole text arrives; only `done` is missing.
    await expect(page.getByText(LAST_SENTENCE)).toBeVisible();
    await expect(page.getByText("This reply didn't finish.")).toBeVisible();
    await expect(finishedReplies(page)).toHaveCount(1); // the opening only
    await expect(banner).toBeVisible();
    await refetch.held; // the hook asked for the messages, and the test is holding that GET
  });

  await test.step("the refetch has the server's finished reply: the banner goes away", async () => {
    refetch.release();
    await expect(finishedReplies(page)).toHaveCount(2);
    await expect(banner).toHaveCount(0);
    await expect(page.getByText("This reply didn't finish.")).toHaveCount(0);
  });

  await test.step("a reload shows the same list", async () => {
    await page.reload();
    await expect(page.getByText(LAST_SENTENCE)).toBeVisible();
    await expect(finishedReplies(page)).toHaveCount(2);
    await expect(page.getByText(QUESTION, { exact: true })).toHaveCount(1);
  });
  expect(problems.filter((p) => !isSetupSummary404(p, setup))).toEqual([]);
});
