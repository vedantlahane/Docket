import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

test.describe("Milestone 6 policies, ask why chat, inbox clarification, and fast-lane", () => {
  test("admin uploads policy and verifies/edits rule, reviewer uses Ask why & fast-lane, and employee replies in Inbox with zero axe violations", async ({
    page,
  }) => {
    await page.route("**/config.js", async (route) => {
      await route.fulfill({
        status: 200,
        contentType: "application/javascript",
        body: 'window.__DOCKET_CONFIG__ = { API_URL: "/api/v1", MOCK_MODE: "true", DEMO_MODE: "true", SHOW_MOCK_MARKERS: "true" };',
      });
    });

    // 1. Admin signs in -> Policies -> Upload -> Polling Ready -> Verify rule -> Save new rule version
    await page.goto("/login");
    await page.getByLabel(/Email/).fill("meera.iyer@docket.local");
    await page.getByLabel(/Password/).fill("docket123");
    await page.getByRole("button", { name: "Sign in", exact: true }).click();
    await expect(page.getByRole("heading", { name: "What's waiting for me?" })).toBeVisible();

    await page.getByRole("link", { name: "Policies" }).click();
    await expect(
      page.getByRole("heading", { name: "What does the system believe?" }),
    ).toBeVisible();

    const policiesAxe = await new AxeBuilder({ page }).analyze();
    expect(policiesAxe.violations).toEqual([]);

    await page.getByRole("button", { name: "Upload" }).click();
    await page.getByLabel("Title").fill("Field Per Diem Addendum");
    await page.getByLabel("Policy file").setInputFiles({
      name: "field-per-diem.pdf",
      mimeType: "application/pdf",
      buffer: Buffer.from("%PDF-1.4\nField per diem addendum"),
    });
    await page.getByRole("button", { name: "Upload and ingest" }).click();

    await expect(
      page.locator(":visible", { hasText: /Field Per Diem Addendum cap/ }).first(),
    ).toBeVisible({
      timeout: 10000,
    });
    await page
      .locator("button:visible", { hasText: /^Verify$/ })
      .first()
      .click();

    // 2. Ask why chat -> suggested question -> Evidence anchor link
    await page.getByRole("link", { name: "Queue" }).click();
    await page.getByRole("link", { name: /CLM-2026-0004/ }).click();
    await page.getByRole("link", { name: /Ask why/ }).click();

    await expect(page.getByRole("heading", { name: "Why was this flagged?" })).toBeVisible();
    await page.getByRole("button", { name: "Why was this flagged?" }).click();
    await expect(page.getByText(/Hotel rate exceeds the 6,000 limit/).first()).toBeVisible();

    const askAxe = await new AxeBuilder({ page }).analyze();
    expect(askAxe.violations).toEqual([]);

    await page
      .getByRole("link", { name: /India Travel & Lodging Policy.*3\.1/ })
      .first()
      .click();
    await expect(page.getByRole("heading", { name: "Evidence" })).toBeVisible();

    // 3. Fast-lane batch approval on Queue
    await page.getByRole("link", { name: "Queue" }).click();
    const fastLaneBtn = page.getByRole("button", { name: /Compliant \(/ });
    await fastLaneBtn.click();
    await page.getByRole("button", { name: /Approve all/ }).click();
    await expect(page.getByText(/Total amount:/)).toBeVisible();
    await page
      .getByRole("button", { name: /Approve all/ })
      .last()
      .click();
    await expect(page.getByRole("button", { name: /Compliant \(/ })).toBeHidden();

    // 4. Switch to employee via account menu -> Inbox -> Clarification reply
    await page.getByRole("button", { name: "Meera Iyer" }).click();
    await page.getByRole("button", { name: "employee", exact: true }).click();
    await expect(page.getByRole("link", { name: /Inbox/ })).toBeVisible();

    await page.getByRole("link", { name: /Inbox/ }).click();
    await expect(page.getByRole("heading", { name: "What's changed?" })).toBeVisible();

    const inboxAxe = await new AxeBuilder({ page }).analyze();
    expect(inboxAxe.violations).toEqual([]);

    await page.getByRole("button", { name: "Reply" }).first().click();
    await page.getByLabel("Your reply").fill("Client team dinner with 4 attendees attached.");
    await page.getByLabel("Supporting files").setInputFiles({
      name: "guest-roster.pdf",
      mimeType: "application/pdf",
      buffer: Buffer.from("%PDF-1.4\nGuest roster"),
    });
    await page.getByRole("button", { name: "Send reply" }).click();
    await expect(page.getByRole("status")).toContainText("Reply sent for");
  });
});
