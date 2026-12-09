import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

test.describe("Milestone 2 login, queue keyboard flow, and claim decisions", () => {
  test("reviewer signs in, moves queue with J/K/Enter, cancels undo, then commits reject with reason", async ({
    page,
  }) => {
    await page.route("**/config.js", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/javascript",
        body: 'window.__DOCKET_CONFIG__ = { API_URL: "/api/v1", MOCK_MODE: "true", DEMO_MODE: "true", SHOW_MOCK_MARKERS: "true" };',
      });
    });

    await page.goto("/login");
    await page.getByLabel(/Email/).fill("rohan.kapoor@docket.local");
    await page.getByLabel(/Password/).fill("docket123");
    await page.getByRole("button", { name: "Sign in", exact: true }).click();

    await expect(page.getByRole("heading", { name: "What's waiting for me?" })).toBeVisible();
    await expect(page.getByText("waiting", { exact: true })).toBeVisible();

    // Fast lane collapsed group expands and shows total amount in dialog
    const fastLaneBtn = page.getByRole("button", { name: /Compliant \(/ });
    await expect(fastLaneBtn).toBeVisible();
    await fastLaneBtn.click();
    await expect(page.getByRole("button", { name: /Approve all/ })).toBeVisible();
    await fastLaneBtn.click();

    // Move selection with J / K and open with Enter
    await page.keyboard.press("j");
    await page.keyboard.press("k");
    await page.keyboard.press("Enter");

    await expect(page.getByRole("link", { name: /Evidence/ })).toBeVisible();
    const claimAxe = await new AxeBuilder({ page }).analyze();
    expect(claimAxe.violations).toEqual([]);

    // Reject requires a reason -> enter 5s undo -> undo cancels before sending
    await page.keyboard.press("r");
    await expect(page.getByRole("heading", { name: "Reject claim" })).toBeVisible();
    await page.getByLabel(/Reason/).fill("Exceeds policy rate");
    await page.getByRole("button", { name: "Reject", exact: true }).last().click();

    await expect(page.getByText(/Rejected\./)).toBeVisible();
    await page.getByRole("button", { name: "Undo" }).click();
    await expect(page.getByText(/Rejected\./)).toBeHidden();

    // Reject again and allow 5s undo window to commit
    await page.keyboard.press("r");
    await page.getByLabel(/Reason/).fill("Confirmed duplicate / violation");
    await page.getByRole("button", { name: "Reject", exact: true }).last().click();
    await expect(page.getByText(/Rejected\./)).toBeVisible();

    await expect(page.getByText("Rejected", { exact: true })).toBeVisible({ timeout: 8000 });
  });
});
