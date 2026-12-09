import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

test.describe("Milestone 3 submit, processing stream, and fix fields quality gate", () => {
  test("uploads sample batch, resolves OCR quality gate with bounding box highlight, resumes stream, and reaches flagged hotel claim", async ({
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

    await page.getByRole("link", { name: "Submit" }).click();
    await expect(page.getByRole("heading", { name: "What are you sending?" })).toBeVisible();

    const submitAxe = await new AxeBuilder({ page }).analyze();
    expect(submitAxe.violations).toEqual([]);

    await page.getByRole("button", { name: "Load sample batch" }).click();
    await expect(page.getByText("3 files selected")).toBeVisible();
    await page.getByRole("button", { name: "Send" }).click();

    await expect(page.getByRole("heading", { name: "What did we misread?" })).toBeVisible({
      timeout: 20000,
    });

    const fixFieldsAxe = await new AxeBuilder({ page }).analyze();
    expect(fixFieldsAxe.violations).toEqual([]);

    const invoiceDateInput = page.getByLabel("Invoice date");
    await invoiceDateInput.click();
    await expect(page.getByTestId("bbox-invoice_date")).toBeVisible();
    await invoiceDateInput.fill("2026-12-08");

    await page.getByRole("button", { name: "Save and re-check" }).click();

    await expect(page.getByRole("heading", { name: "Done. 1 needs you." })).toBeVisible({
      timeout: 20000,
    });

    await page.getByRole("link", { name: /Review Oberoi Trident Mumbai/ }).click();
    await expect(page.getByText(/Hotel rate exceeds the 6,000 limit/)).toBeVisible();
  });
});
