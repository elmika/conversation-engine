import { expect, test, type Page } from "@playwright/test";

// Course setup as a new learner sees it: QA Test 1 in docs/qa-test-suite.md, against the real
// frontend and API. The Tutor's replies are fixed files (e2e/replies/ at the repo root), so this
// checks the flow, not what a model writes.

const CHAT_URL = /\/u\/([0-9a-f-]{36})\/chat\/([0-9a-f-]{36})$/;

const FRAMING = [
  { question: /your name\?/, answer: "Alex" },
  { question: /do for work\?/, answer: "I'm a backend engineer at a payments company" },
  { question: /like to learn/, answer: "pandas, to spot fraud in transactions" },
  { question: /have for a learning session\?/, answer: "30 minutes" },
];

/** Collect everything that should never happen during a clean run. */
function watchForProblems(page: Page): string[] {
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

function chatIds(page: Page): { userId: string; conversationId: string } {
  const [, userId, conversationId] = CHAT_URL.exec(page.url()) ?? [];
  return { userId, conversationId };
}

test("a new learner sets up a course and lands in the first session", async ({ page, isMobile }) => {
  const problems = watchForProblems(page);
  // Only a finished Tutor reply has a Copy button; one still streaming doesn't.
  const tutorReplies = page.getByRole("button", { name: "Copy", exact: true });
  const letsStart = page.getByRole("button", { name: "Let's start" });

  await test.step("consent comes first", async () => {
    await page.goto("/");
    const continueButton = page.getByRole("button", { name: "Continue" });
    await expect(continueButton).toBeDisabled();
    await page.getByRole("checkbox").check();
    await continueButton.click();
    await page.waitForURL(CHAT_URL);
  });
  const setup = chatIds(page);

  await test.step("the Tutor opens, then asks one question per answer", async () => {
    for (const [i, { question, answer }] of FRAMING.entries()) {
      await expect(tutorReplies).toHaveCount(i + 1);
      await expect(page.getByText(question)).toHaveCount(1);
      await expect(letsStart).toHaveCount(0);

      await page.getByPlaceholder("Type a message…").fill(answer);
      await page.keyboard.press("Enter");
      await expect(page.getByText(answer, { exact: true })).toBeVisible();
    }
  });

  await test.step("the wait for the outline shows it's still working", async () => {
    await expect(page.getByText("Compiling your personalised course…")).toBeVisible();
    await expect(letsStart).toHaveCount(0);
    const elapsed = page.getByText(/^\d+s elapsed$/);
    const seconds = async () => parseInt(await elapsed.innerText(), 10);
    const first = await seconds();
    await expect.poll(seconds).toBeGreaterThan(first);
  });

  await test.step("the outline arrives with one way forward, in view", async () => {
    await expect(tutorReplies).toHaveCount(FRAMING.length + 1);
    await expect(page.locator("ol > li")).toHaveCount(5);
    await expect(letsStart).toHaveCount(1);
    await expect(letsStart).toBeInViewport({ ratio: 1 });
  });

  await test.step("Let's start opens the first session", async () => {
    await letsStart.click();
    await page.waitForURL((url) => CHAT_URL.test(url.href) && !url.href.includes(setup.conversationId));
    await expect(page.getByText(/30-minute sessions/)).toBeVisible();
    await expect(tutorReplies).toHaveCount(1);
    await expect(letsStart).toHaveCount(0);
  });
  const session = chatIds(page);
  expect(session.userId).toBe(setup.userId);

  await test.step("History holds the two conversations, only the new one Active", async () => {
    if (isMobile) {
      await page.getByRole("link", { name: "History" }).click();
      await page.waitForURL(/\/history$/);
    }
    const history = page.getByRole("link").and(page.locator(`a[href^="/u/${setup.userId}/chat/"]`));
    await expect(history).toHaveCount(2);
    // Names are numbered across learners, so a second run gets "… (2)".
    await expect(history.filter({ hasText: /^Setup — Profile & Goal/ })).toHaveCount(1);
    await expect(history.filter({ hasText: /^Pandas for Fraud Detection/ })).toHaveCount(1);
    const active = history.filter({ hasText: "Active" });
    await expect(active).toHaveCount(1);
    await expect(active).toHaveAttribute("href", `/u/${session.userId}/chat/${session.conversationId}`);
  });

  // Setup has no session summary. The app asks for one when the conversation ends, and the API
  // documents the 404 as the normal answer (fetchSessionSummary in lib/api-client.ts).
  const noSetupSummary = `/api/u/${setup.userId}/conversations/${setup.conversationId}/summary`;
  const unexpected = problems.filter((p) => !(p.includes("404") && p.endsWith(noSetupSummary)));
  expect(unexpected).toEqual([]);
});
