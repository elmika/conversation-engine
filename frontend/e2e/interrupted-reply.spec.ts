import { expect, test, type Page } from "@playwright/test";
import { finishedReplies, isSetupSummary404, seedLearner, watchForProblems } from "./support/seed-learner";

// A Tutor reply that doesn't finish: the learner presses Stop halfway (#65), then edits the
// message they sent (#64). Real frontend and API, fixed Tutor replies (e2e/replies/); the Core
// reply streams slowly enough to press Stop.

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
