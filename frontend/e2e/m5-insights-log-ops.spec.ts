import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

test.describe("Milestone 5 insights, audit log, and ops console", () => {
  test("admin reviews insights, runs evaluation, verifies audit hash chain, and retries failed jobs on Ops with zero axe violations", async ({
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
    await page.getByLabel(/Email/).fill("meera.iyer@docket.local");
    await page.getByLabel(/Password/).fill("docket123");
    await page.getByRole("button", { name: "Sign in", exact: true }).click();
    await expect(page.getByRole("heading", { name: "What's waiting for me?" })).toBeVisible();

    // 1. Insights
    await page.getByRole("link", { name: "Insights" }).click();
    await expect(page.getByRole("heading", { name: "How is it doing?" })).toBeVisible();
    await expect(page.getByRole("img", { name: "Flagged claim rate over time" })).toBeVisible();

    const insightsAxe = await new AxeBuilder({ page }).analyze();
    expect(insightsAxe.violations).toEqual([]);

    await page.getByRole("button", { name: "Run evaluation" }).click();
    await expect(page.getByText(/95% precision, 92% recall/)).toBeVisible();

    // 2. Log -> Audit
    await page.getByRole("link", { name: "Log" }).click();
    await expect(
      page.getByRole("heading", { name: "What happened, and who decided?" }),
    ).toBeVisible();
    await expect(page.getByRole("table")).toBeVisible();

    await page.getByRole("button", { name: "Verify chain" }).click();
    await expect(page.getByRole("status")).toContainText("Chain intact");

    const auditAxe = await new AxeBuilder({ page }).analyze();
    expect(auditAxe.violations).toEqual([]);

    // 3. Log -> Ops
    await page.getByRole("tab", { name: "Ops" }).click();
    await expect(page.getByRole("list", { name: "Failed jobs" })).toBeVisible();

    const simSwitch = page.getByRole("switch", { name: "Simulate failure" });
    await simSwitch.click();
    await expect(simSwitch).toHaveAttribute("aria-checked", "true");
    await simSwitch.click();

    const retryButtons = page.getByRole("button", { name: "Retry" });
    const initialCount = await retryButtons.count();
    expect(initialCount).toBeGreaterThan(0);
    await retryButtons.first().click();
    await expect(page.getByRole("button", { name: "Retry" })).toHaveCount(initialCount - 1);

    const opsAxe = await new AxeBuilder({ page }).analyze();
    expect(opsAxe.violations).toEqual([]);
  });
});
