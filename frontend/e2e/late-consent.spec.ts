import { expect, test } from "@playwright/test";

// Someone with an Agent invite opens the chat before accepting, and accepts after. The chat has
// cached a status from before their Consent, and must not start a conversation from it. Only a
// path without a page load shows that: a load empties the cache.

test("accepting after opening the chat ends at the panel, and starts nothing", async ({ page }) => {
  const starts: number[] = [];
  page.on("response", (response) => {
    if (response.request().method() === "POST" && response.url().includes("/conversations")) {
      starts.push(response.status());
    }
  });
  const accept = page.getByRole("checkbox");

  await test.step("open the invite link, and leave without accepting", async () => {
    await page.goto("/new?engine=agent");
    await expect(accept).toBeVisible();
    await page.goto("/");
    await expect(accept).toBeVisible();
    // Gone after a page load, so it shows at the end that there was none from here on.
    await page.evaluate(() => Object.assign(window, { sameLoad: true }));
  });

  await test.step("the nav's Chat link is refused, and leads back to the consent screen", async () => {
    const chat = page.getByRole("link", { name: "Chat", exact: true });
    // It points at "/" until the page has read the stored id.
    await expect(chat).toHaveAttribute("href", /\/u\/[0-9a-f-]{36}\/chat$/);
    const refused = page.waitForResponse((response) => response.url().endsWith("/init-stream"));
    await chat.click();
    expect((await refused).status()).toBe(403);
    await page.waitForURL((url) => url.pathname === "/");
  });

  await test.step("accept, then the panel", async () => {
    await accept.check();
    await page.getByRole("button", { name: "Continue" }).click();
    await page.waitForURL(/\/u\/[0-9a-f-]{36}\/chat$/);
    await expect(page.getByText("Your tutor isn't available yet.")).toBeVisible();
    await expect(page.getByPlaceholder("Type a message…")).toBeDisabled();
  });

  expect(await page.evaluate(() => "sameLoad" in window)).toBe(true);
  expect(starts).toEqual([403]);
});
