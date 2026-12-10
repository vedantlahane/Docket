import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

test.describe("Milestone 4 evidence, document viewer, and trace", () => {
  test("navigates Evidence, Document with bounding boxes and zoom, and Trace timeline with zero axe violations", async ({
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

    // Open hotel over limit seeded claim from the review queue
    await page.getByRole("link", { name: /CLM-2026-0004/ }).click();
    await expect(page.getByRole("link", { name: /Evidence/ })).toBeVisible();

    // 1. Evidence
    await page.getByRole("link", { name: /Evidence/ }).click();
    await expect(page.getByRole("heading", { name: "Evidence" })).toBeVisible();
    await expect(page.getByText("Domestic lodging rate cap")).toBeVisible();
    await expect(page.getByText(/capped at INR 6,000 per night/i)).toBeVisible();
    await expect(page.getByText("version in force on claim date")).toBeVisible();

    const evidenceAxe = await new AxeBuilder({ page }).analyze();
    expect(evidenceAxe.violations).toEqual([]);

    // 2. Document
    await page.getByRole("link", { name: /Back to claim/ }).click();
    await page.getByRole("link", { name: /Document/ }).click();
    await expect(page.getByRole("heading", { name: "Document" })).toBeVisible();
    await expect(page.getByRole("link", { name: "Download original" })).toBeVisible();

    await page.getByRole("button", { name: "Zoom in" }).click();
    await page.getByRole("button", { name: /Total amount/ }).click();
    await expect(page.getByTestId("doc-bbox-total_amount")).toBeVisible();

    const documentAxe = await new AxeBuilder({ page }).analyze();
    expect(documentAxe.violations).toEqual([]);

    // 3. Trace
    await page.getByRole("link", { name: /Back to claim/ }).click();
    await page.getByRole("link", { name: /Trace/ }).click();
    await expect(page.getByRole("heading", { name: "Trace" })).toBeVisible();
    await expect(page.getByText("fetch_from_s3")).toBeVisible();
    await expect(page.getByText(/Parallel execution/)).toBeVisible();

    await page.getByRole("button", { name: "Show" }).first().click();
    await expect(page.getByText("Input")).toBeVisible();

    const traceAxe = await new AxeBuilder({ page }).analyze();
    expect(traceAxe.violations).toEqual([]);
  });
});
