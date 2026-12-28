import { expect, type Page } from "@playwright/test";

// A new learner set up through the UI, so a spec can start from a first Session without
// depending on another spec's data. The Tutor's replies are fixed files (e2e/replies/).

export const CHAT_URL = /\/u\/([0-9a-f-]{36})\/chat\/([0-9a-f-]{36})$/;

const SETUP_ANSWERS = [
  "Alex",
  "I'm a backend engineer at a payments company",
  "pandas, to spot fraud in transactions",
  "30 minutes",
];

/** Collect everything that should never happen during a clean run. */
export function watchForProblems(page: Page): string[] {
  const problems: string[] = [];
  page.on("pageerror", (error) => problems.push(`page error: ${error.message}`));
  page.on("console", (message) => {
    if (message.type() !== "error") return;
    problems.push(`console error: ${message.text()} ${message.location().url}`);
  });
  page.on("response", (response) => {
    if (response.status() >= 400) problems.push(`HTTP ${response.status()}: ${response.url()}`);
  });
  return problems;
}

export function chatIds(page: Page): { userId: string; conversationId: string } {
  const [, userId, conversationId] = CHAT_URL.exec(page.url()) ?? [];
  return { userId, conversationId };
}

/** Only a finished Tutor reply has a Copy button; one still streaming doesn't. */
export function finishedReplies(page: Page) {
  return page.getByRole("button", { name: "Copy", exact: true });
}

/**
 * Consent, the four Setup answers, then Let's start. Ends in the first Session, its opening shown.
 * Returns the Setup conversation's ids, whose summary 404 is expected (see course-setup.spec.ts).
 */
export async function seedLearner(page: Page): Promise<{ userId: string; conversationId: string }> {
  await page.goto("/");
  await page.getByRole("checkbox").check();
  await page.getByRole("button", { name: "Continue" }).click();
  await page.waitForURL(CHAT_URL);
  const setup = chatIds(page);

  for (const [i, answer] of SETUP_ANSWERS.entries()) {
    await expect(finishedReplies(page)).toHaveCount(i + 1);
    await page.getByPlaceholder("Type a message…").fill(answer);
    await page.keyboard.press("Enter");
  }

  const letsStart = page.getByRole("button", { name: "Let's start" });
  await letsStart.click();
  await page.waitForURL((url) => CHAT_URL.test(url.href) && !url.href.includes(setup.conversationId));
  await expect(finishedReplies(page)).toHaveCount(1);
  return setup;
}

/** The 404 the app gets, by design, when it asks for the Setup conversation's summary. */
export function isSetupSummary404(problem: string, setup: { userId: string; conversationId: string }) {
  const url = `/api/u/${setup.userId}/conversations/${setup.conversationId}/summary`;
  return problem.includes("404") && problem.endsWith(url);
}
