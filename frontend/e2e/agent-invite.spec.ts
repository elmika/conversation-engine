import { expect, test } from "@playwright/test";

// An invite link to an Agent Course, against the real frontend and API. The Agent Tutor isn't
// available yet, so the learner is onboarded and then waits: no conversation may start.

const NOT_AVAILABLE =
  "Your tutor isn't available yet. We're still getting it ready. Bookmark this page and come back soon: your place is saved.";

test("an Agent invite link ends at the not-available panel, and starts nothing", async ({ page }) => {
  const problems: string[] = [];
  const starts: string[] = [];
  page.on("pageerror", (error) => problems.push(`page error: ${error.message}`));
  page.on("response", (response) => {
    if (response.status() >= 400) problems.push(`HTTP ${response.status()}: ${response.url()}`);
  });
  page.on("request", (request) => {
    if (request.method() === "POST" && request.url().includes("/conversations")) {
      starts.push(request.url());
    }
  });
  const panel = page.getByText(NOT_AVAILABLE);

  await test.step("consent, then the panel", async () => {
    await page.goto("/new?engine=agent");
    await page.getByRole("checkbox").check();
    await page.getByRole("button", { name: "Continue" }).click();
    await page.waitForURL(/\/u\/[0-9a-f-]{36}\/chat$/);
    await expect(panel).toBeVisible();
    await expect(page.getByPlaceholder("Type a message…")).toBeDisabled();
  });

  await test.step("Check again asks the API, and the panel stays", async () => {
    const status = page.waitForResponse((response) => response.url().endsWith("/status"));
    await page.getByRole("button", { name: "Check again" }).click();
    expect((await status).status()).toBe(200);
    await expect(page.getByRole("button", { name: "Check again" })).toBeEnabled();
    await expect(panel).toBeVisible();
  });

  await test.step("coming back later shows it again", async () => {
    await page.reload();
    await expect(panel).toBeVisible();
  });

  expect(starts).toEqual([]);
  expect(problems).toEqual([]);
});
