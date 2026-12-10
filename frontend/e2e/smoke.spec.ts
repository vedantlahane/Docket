import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

test.describe("Milestone 0 shell smoke and accessibility", () => {
  test("login shell, role preview navigation, command palette, and axe checks pass in light and dark mode", async ({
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
    await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();

    const loginAxe = await new AxeBuilder({ page }).analyze();
    expect(loginAxe.violations).toEqual([]);

    await page.getByRole("button", { name: "Sign in as reviewer" }).click();
    await expect(page.getByRole("heading", { name: "What's waiting for me?" })).toBeVisible();
    await expect(page.getByRole("list", { name: "Review queue" })).toBeVisible();

    const queueLightAxe = await new AxeBuilder({ page }).analyze();
    expect(queueLightAxe.violations).toEqual([]);

    await page.keyboard.press("Control+k");
    await expect(page.getByPlaceholder("Jump to a page, claim, or action...")).toBeVisible();
    await page.getByText("Use dark paper").click();
    await expect(page.getByRole("dialog")).toBeHidden();

    await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
    const queueDarkAxe = await new AxeBuilder({ page }).analyze();
    expect(queueDarkAxe.violations).toEqual([]);
  });

  test("default mixed mode with DEMO_MODE switches cleanly to mock demo mode and signs in", async ({
    page,
  }) => {
    await page.route("**/config.js", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/javascript",
        body: 'window.__DOCKET_CONFIG__ = { API_URL: "/api/v1", MOCK_MODE: "false", DEMO_MODE: "true", SHOW_MOCK_MARKERS: "true" };',
      });
    });

    await page.goto("/login");
    await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Sign in as admin" })).toBeHidden();

    await page.getByRole("button", { name: "Use mock demo data" }).click();
    await expect(page.getByRole("button", { name: "Sign in as admin" })).toBeVisible();

    await page.getByRole("button", { name: "Sign in as admin" }).click();
    await expect(page.getByRole("heading", { name: "What's waiting for me?" })).toBeVisible();
  });
});
