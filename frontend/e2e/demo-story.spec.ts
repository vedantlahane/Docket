import fs from "node:fs";
import path from "node:path";
import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";

const ARTIFACTS_DIR = path.resolve(import.meta.dirname, "..", "e2e-artifacts");

async function installMockConfig(page: Page, showMockMarkers = true) {
  await page.route("**/config.js", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/javascript",
      body: `window.__DOCKET_CONFIG__ = { API_URL: "/api/v1", MOCK_MODE: "true", DEMO_MODE: "true", SHOW_MOCK_MARKERS: "${showMockMarkers ? "true" : "false"}" };`,
    });
  });
}

async function signInAs(page: Page, email: string, password: string) {
  await page.goto("/login");
  await page.getByLabel(/Email/).fill(email);
  await page.getByLabel(/Password/).fill(password);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await expect(page.getByRole("heading", { name: "What's waiting for me?" })).toBeVisible();
}

async function setThemeViaMenu(page: Page, theme: "Light" | "Dark") {
  await page.getByRole("button", { name: /Rohan Kapoor|Meera Iyer|Ananya Mehta|Menu/ }).click();
  await expect(page.getByRole("button", { name: theme, exact: true })).toBeVisible();
  await page.getByRole("button", { name: theme, exact: true }).click();
  await expect(page.locator("html")).toHaveAttribute(
    "data-theme",
    theme === "Light" ? "light" : "dark",
  );
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toBeHidden();
}

test.describe("Milestone 7 capstone demo story, keyboard-only review, and light/dark a11y", () => {
  test("records full capstone demo walkthrough with video and screenshots", async ({
    browser,
  }, testInfo) => {
    test.skip(
      testInfo.project.name !== "desktop",
      "Capstone walkthrough recording runs once on the desktop viewport.",
    );
    test.setTimeout(60_000);

    fs.mkdirSync(ARTIFACTS_DIR, { recursive: true });
    const rawVideoDir = path.join(ARTIFACTS_DIR, "tmp-video");
    fs.mkdirSync(rawVideoDir, { recursive: true });

    const context = await browser.newContext({
      viewport: { width: 1280, height: 800 },
      recordVideo: {
        dir: rawVideoDir,
        size: { width: 1280, height: 800 },
      },
    });
    const page = await context.newPage();
    await installMockConfig(page, false);

    try {
      await signInAs(page, "rohan.kapoor@docket.local", "docket123");

      // 1. Capture baseline Insights count (40 audited)
      await page.getByRole("link", { name: "Insights" }).click();
      await expect(page.getByRole("heading", { name: "How is it doing?" })).toBeVisible();
      await expect(page.getByText("40", { exact: true }).first()).toBeVisible();
      await page.screenshot({ path: path.join(ARTIFACTS_DIR, "demo-01-insights-before.png") });

      // 2. Upload messy sample batch and watch processing stream
      await page.getByRole("link", { name: "Submit" }).click();
      await expect(page.getByRole("heading", { name: "What are you sending?" })).toBeVisible();
      await page.getByRole("button", { name: "Load sample batch" }).click();
      await expect(page.getByText("3 files selected")).toBeVisible();
      await page.getByRole("button", { name: "Send" }).click();

      await expect(page.getByRole("heading", { name: /^(Reading|Checking|Deciding)/ })).toBeVisible(
        { timeout: 10_000 },
      );
      await page.screenshot({ path: path.join(ARTIFACTS_DIR, "demo-02-processing.png") });

      // 3. Quality gate -> Fix fields with highlighter bbox
      await expect(page.getByRole("heading", { name: "What did we misread?" })).toBeVisible({
        timeout: 25_000,
      });
      const invoiceDateInput = page.getByLabel("Invoice date");
      await invoiceDateInput.click();
      await expect(page.getByTestId("bbox-invoice_date")).toBeVisible();
      await page.screenshot({ path: path.join(ARTIFACTS_DIR, "demo-03-fix-fields.png") });

      await invoiceDateInput.fill("2026-12-08");
      await page.getByRole("button", { name: "Save and re-check" }).click();

      // 4. Processing finishes -> open flagged hotel claim
      await expect(page.getByRole("heading", { name: "Done. 1 needs you." })).toBeVisible({
        timeout: 25_000,
      });
      await page.getByRole("link", { name: /Review Oberoi Trident Mumbai/ }).click();
      await expect(page.getByText(/Hotel rate exceeds the 6,000 limit/)).toBeVisible();
      await page.screenshot({ path: path.join(ARTIFACTS_DIR, "demo-04-claim-review.png") });

      // 5. Inspect Evidence policy citation with highlighter mark
      await page.getByRole("link", { name: /Evidence/ }).click();
      await expect(page.getByRole("heading", { name: "Evidence" })).toBeVisible();
      await expect(page.getByText("Domestic lodging rate cap")).toBeVisible();
      await expect(page.getByText(/capped at INR 6,000 per night/i)).toBeVisible();
      await page.screenshot({ path: path.join(ARTIFACTS_DIR, "demo-05-evidence-citation.png") });

      // 6. Return to Claim -> Reject with reason -> allow 5s undo commit
      await page.getByRole("link", { name: /Back to claim/ }).click();
      await expect(page.getByRole("button", { name: /Reject/ })).toBeVisible();
      await page.getByRole("button", { name: /Reject/ }).click();
      await expect(page.getByRole("heading", { name: "Reject claim" })).toBeVisible();
      await page
        .getByLabel(/Reason/)
        .fill("Nightly hotel tariff INR 9,200 exceeds the INR 6,000 domestic policy limit.");
      await page.getByRole("button", { name: "Reject", exact: true }).last().click();

      await expect(page.getByText(/Rejected\./)).toBeVisible();
      await expect(page.getByText("Rejected", { exact: true })).toBeVisible({ timeout: 9_000 });
      await page.screenshot({ path: path.join(ARTIFACTS_DIR, "demo-06-claim-rejected.png") });

      // 7. Insights updates to reflect the 3 newly audited claims (40 -> 43)
      await page.getByRole("link", { name: "Insights" }).click();
      await expect(page.getByRole("heading", { name: "How is it doing?" })).toBeVisible();
      await expect(page.getByText("43", { exact: true }).first()).toBeVisible();
      await page.screenshot({ path: path.join(ARTIFACTS_DIR, "demo-07-insights-after.png") });

      // 8. Verify append-only audit log hash chain
      await page.getByRole("link", { name: "Log" }).click();
      await expect(
        page.getByRole("heading", { name: "What happened, and who decided?" }),
      ).toBeVisible();
      await expect(page.getByRole("table")).toBeVisible();
      await page.getByRole("button", { name: "Verify chain" }).click();
      await expect(page.getByText(/Chain intact/)).toBeVisible();
      await page.screenshot({ path: path.join(ARTIFACTS_DIR, "demo-08-log-chain.png") });
    } finally {
      const video = page.video();
      await context.close();
      if (video) {
        await video.saveAs(path.join(ARTIFACTS_DIR, "demo-story.webm"));
      }
      fs.rmSync(rawVideoDir, { recursive: true, force: true });
    }
  });

  test("passes axe accessibility and contrast checks across routes in both light and dark themes", async ({
    page,
  }) => {
    test.setTimeout(60_000);
    await installMockConfig(page, true);

    // Check /login in light theme first
    await page.goto("/login");
    await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
    await setThemeViaMenu(page, "Light");
    expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);

    // Sign in as admin to access every role route via in-app navigation
    await page.getByLabel(/Email/).fill("meera.iyer@docket.local");
    await page.getByLabel(/Password/).fill("docket123");
    await page.getByRole("button", { name: "Sign in", exact: true }).click();
    await expect(page.getByRole("heading", { name: "What's waiting for me?" })).toBeVisible();
    expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);

    // Switch to Dark theme and verify contrast + 0 axe violations across core & sub-routes
    await setThemeViaMenu(page, "Dark");
    expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);

    await page.getByRole("link", { name: /CLM-2026-0004/ }).click();
    await expect(page.getByRole("link", { name: /Evidence/ })).toBeVisible();
    expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);

    await page.getByRole("link", { name: /Evidence/ }).click();
    await expect(page.getByRole("heading", { name: "Evidence" })).toBeVisible();
    expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);

    await page.getByRole("link", { name: /Back to claim/ }).click();
    await page.getByRole("link", { name: /Document/ }).click();
    await expect(page.getByRole("heading", { name: "Document" })).toBeVisible();
    expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);

    await page.getByRole("link", { name: /Back to claim/ }).click();
    await page.getByRole("link", { name: /Trace/ }).click();
    await expect(page.getByRole("heading", { name: "Trace" })).toBeVisible();
    expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);

    await page.getByRole("link", { name: /Back to claim/ }).click();
    await page.getByRole("link", { name: /Ask why/ }).click();
    await expect(page.getByRole("heading", { name: "Why was this flagged?" })).toBeVisible();
    expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);

    await page.getByRole("link", { name: "Insights" }).click();
    await expect(page.getByRole("heading", { name: "How is it doing?" })).toBeVisible();
    expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);

    await page.getByRole("link", { name: "Policies" }).click();
    await expect(
      page.getByRole("heading", { name: "What does the system believe?" }),
    ).toBeVisible();
    expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);

    await page.getByRole("link", { name: "Log" }).click();
    await expect(
      page.getByRole("heading", { name: "What happened, and who decided?" }),
    ).toBeVisible();
    expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
  });

  test("reviewer processes a claim from Queue using keyboard only", async ({ page }) => {
    await installMockConfig(page, true);
    await signInAs(page, "rohan.kapoor@docket.local", "docket123");
    await expect(page.getByRole("list", { name: "Review queue" })).toBeVisible();

    // Navigate the queue with J / K / Enter (zero mouse clicks after sign-in)
    await page.keyboard.press("j");
    await page.keyboard.press("k");
    await page.keyboard.press("Enter");

    await expect(page.getByRole("link", { name: /Evidence/ })).toBeVisible();

    // Trigger Reject with 'r', type reason, move focus via Tab to submit button, press Enter
    await page.keyboard.press("r");
    await expect(page.getByRole("heading", { name: "Reject claim" })).toBeVisible();
    await page.keyboard.type("Rate exceeds domestic hotel cap without approval.");
    await page.keyboard.press("Tab"); // Cancel button
    await page.keyboard.press("Tab"); // Reject submit button
    await page.keyboard.press("Enter");

    await expect(page.getByText(/Rejected\./)).toBeVisible();
    await expect(page.getByText("Rejected", { exact: true })).toBeVisible({ timeout: 9_000 });

    // Esc returns to Queue cleanly
    await page.keyboard.press("Escape");
    await expect(page.getByRole("heading", { name: "What's waiting for me?" })).toBeVisible();
  });
});
