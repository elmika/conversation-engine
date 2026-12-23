import { expect, test, type Page } from "@playwright/test";
import { CHAT_URL, chatIds, finishedReplies, isSetupSummary404, seedLearner, watchForProblems } from "./support/seed-learner";

// A whole first Session, against the real frontend and API with fixed Tutor replies
// (e2e/replies/): teaching turns, Closure once the Module Objective is met, End Session, the
// summary card, and the next Session opening on the next module. Closure by the clock is
// covered by the backend tests, not here.

// The objective guard needs max(4, 10 // 2) = 5 learner turns in a 10-minute Session. The hidden
// "start" that opens a Session is never stored, so only the messages below count: the guard runs
// after turn 5 and says YES, and turn 6 gets the Closure reply.
// None of these may mention a duration or keeping going, or they'd call other prompts.
const LENGTH_ANSWER = "10 minutes works for me";
const TEACHING_ANSWERS = [
  "The amount column holds floats",
  "I see the first rows now",
  "info lists each column with its type",
  "That makes sense to me",
];
const AFTER_OBJECTIVE = "Great, thanks for the help";
const CLOSURE = /You have met this module's objective/;
const NEXT_MODULE = /Next, we'll move on to Module 2/;

/** Send a message and wait until its stream has closed, after-turn checks included. */
async function takeTurn(page: Page, text: string): Promise<void> {
  const { userId, conversationId } = chatIds(page);
  const stream = page.waitForResponse(
    (response) =>
      response.request().method() === "POST" &&
      response.url().endsWith(`/api/u/${userId}/conversations/${conversationId}/stream`),
  );
  const repliesBefore = await finishedReplies(page).count();
  await page.getByPlaceholder("Type a message…").fill(text);
  await page.keyboard.press("Enter");
  // The API runs the after-turn checks (length, objective guard) after the reply's `done`
  // event, before it closes the stream. The next turn reads what they saved.
  await (await stream).finished();
  await expect(finishedReplies(page)).toHaveCount(repliesBefore + 1);
}

/** Record every conversation the page starts from now on. */
function watchForStarts(page: Page): string[] {
  const starts: string[] = [];
  page.on("request", (request) => {
    if (request.method() === "POST" && request.url().includes("/conversations")) {
      starts.push(request.url());
    }
  });
  return starts;
}

test("a full Session closes on its objective, ends, and the next one opens on Module 2", async ({ page }) => {
  const problems = watchForProblems(page);
  const summaryHeading = page.getByRole("heading", { name: "Session complete" });

  const setup = await test.step("a new learner reaches the first Session", () => seedLearner(page));
  const first = chatIds(page);
  await expect(page.getByText(NEXT_MODULE)).toHaveCount(0);

  await test.step("teaching turns until the Module Objective is met", async () => {
    for (const answer of [LENGTH_ANSWER, ...TEACHING_ANSWERS]) {
      await takeTurn(page, answer);
      await expect(page.getByText(CLOSURE)).toHaveCount(0);
    }
  });

  await test.step("the next reply is the Closure", async () => {
    await takeTurn(page, AFTER_OBJECTIVE);
    await expect(page.getByText(CLOSURE)).toBeVisible();
  });

  await test.step("End Session shows the card: Module 1 done, Module 2 current", async () => {
    await page.getByRole("button", { name: "End Session" }).click();
    await expect(summaryHeading).toBeVisible();
    await expect(page.getByText("✓ 1.", { exact: true })).toBeVisible();
    await expect(page.getByText("→ 2.", { exact: true })).toBeVisible();
  });

  await test.step("Close hides the card and starts nothing", async () => {
    const starts = watchForStarts(page);
    await page.getByRole("button", { name: "Close", exact: true }).click();
    await expect(summaryHeading).toHaveCount(0);
    await expect(page.getByText("Session ended.")).toBeVisible();
    expect(page.url()).toContain(first.conversationId);
    expect(starts).toEqual([]);
  });

  await test.step("Start next session opens on Module 2", async () => {
    await page.getByRole("button", { name: "View summary" }).click();
    await page.getByRole("button", { name: "Start next session" }).click();
    await page.waitForURL((url) => CHAT_URL.test(url.href) && !url.href.includes(first.conversationId));
    await expect(summaryHeading).toHaveCount(0);
    await expect(finishedReplies(page)).toHaveCount(1);
    await expect(page.getByText(NEXT_MODULE)).toBeVisible();
  });

  expect(problems.filter((p) => !isSetupSummary404(p, setup))).toEqual([]);
});
