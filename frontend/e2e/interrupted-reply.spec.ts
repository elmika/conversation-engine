import { expect, test, type Page } from "@playwright/test";
import { finishedReplies, isSetupSummary404, seedLearner, watchForProblems } from "./support/seed-learner";

// A Tutor reply that doesn't finish: the learner presses Stop halfway (#65). Real frontend and
// API, fixed Tutor replies (e2e/replies/); the Core reply streams slowly enough to press Stop.

const QUESTION = "How do I load a CSV file of payments";
const FIRST_SENTENCE = /Let's look at how pandas reads a file\./;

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
