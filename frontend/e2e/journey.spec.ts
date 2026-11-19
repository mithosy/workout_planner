import { expect, test } from "@playwright/test";
import { E2E_SECRET } from "../playwright.config";

/**
 * The single MVP journey (brief §2): configure a location → generate → start → log sets →
 * refresh (sets persist) → finish → history. Runs on a desktop and a 375 px mobile viewport.
 */
test("configure → generate → log sets → refresh → history", async ({ page }, testInfo) => {
  const name = `E2E ${testInfo.project.name} ${Date.now()}`;

  // 1. sign in and create a location
  await page.goto("/locations");
  await expect(page.getByRole("heading", { name: "Sign in to continue." })).toBeVisible();
  await page.getByLabel("Access secret (required to save changes)").fill(E2E_SECRET);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("banner").getByRole("button", { name: "Account menu" })).toBeVisible();
  await page.getByLabel("Name").fill(name);
  await page.locator("#new-dumbbells").check();
  await page.locator("#new-mat").check();
  await page.getByRole("button", { name: "Add location" }).click();
  await expect(page.locator(".location-list").getByText(name)).toBeVisible();

  // 2. generate a 30-minute beginner plan for it
  await page.goto("/plan");
  await page.getByLabel("Location").selectOption({ label: `${name} — bodyweight, dumbbells, mat` });
  await page.getByText("30 min").click();
  await page.getByRole("button", { name: "Generate workout" }).click();
  await expect(page.getByRole("heading", { name: /Your workout/ })).toBeVisible();
  await expect(page.getByRole("navigation", { name: "Main" })).toBeVisible();
  await expect(page.getByRole("link", { name: /Guide on YouTube/ }).first()).toHaveAttribute(
    "href",
    /^https:\/\/www\.youtube\.com\/results\?search_query=.+/,
  );
  const planned = await page.locator(".exercise-list .exercise").count();
  expect(planned).toBeGreaterThanOrEqual(3);

  // 3. start it and log the first set of the first exercise
  await page.getByRole("button", { name: "Start this workout" }).click();
  await expect(page).toHaveURL(/\/sessions\/\d+$/);
  await expect(page.getByText("started", { exact: true })).toBeVisible();
  const firstForm = page.locator("form.set-row").first();
  await firstForm.getByLabel(/Reps|Seconds/).fill("8");
  await firstForm.getByLabel("Weight kg").fill("12.5");
  await firstForm.getByLabel("Effort").selectOption("7");
  await firstForm.getByRole("button", { name: "Save set" }).click();
  await expect(firstForm.getByRole("button", { name: "Update" })).toBeVisible();
  await expect(page.getByText("1 set logged")).toBeVisible();
  const note = page.getByLabel("How did it feel? (optional)").first();
  await note.fill("Felt strong");
  await page.getByRole("button", { name: "Save note" }).first().click();
  await expect(page.getByText("Note saved ✓").first()).toBeVisible();

  // 4. refresh: the logged set is still there (loaded from the API)
  await page.reload();
  const reloaded = page.locator("form.set-row").first();
  await expect(reloaded.getByLabel(/Reps|Seconds/)).toHaveValue("8");
  await expect(reloaded.getByLabel("Weight kg")).toHaveValue("12.5");
  await expect(reloaded.getByLabel("Effort")).toHaveValue("7");
  await expect(page.getByLabel("How did it feel? (optional)").first()).toHaveValue("Felt strong");
  await expect(page.getByText("1 set logged")).toBeVisible();

  // 5. finish → immutable, then listed in history
  await page.getByRole("button", { name: "Finish workout" }).click();
  await expect(page.getByText("completed", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Finish workout" })).toHaveCount(0);
  await expect(page.getByText("How it felt: Felt strong")).toBeVisible();

  await page.goto("/history");
  const item = page.locator(".history-list > li", { hasText: name }).first();
  await expect(item).toBeVisible();
  await expect(item).toContainText(/1 set\b/);
  // progress summary (issue #15): tiles and the weekly chart reflect the logged workout
  await expect(page.getByRole("heading", { name: "Progress" })).toBeVisible();
  await expect(page.getByRole("group", { name: /Workouts per week/ })).toBeVisible();
  await expect(page.getByRole("img", { name: /Week of .*: [1-9]\d* workouts?, / })).toHaveCount(1);

  // 6. Today dashboard: the finished workout is the last workout; Start workout opens the plan
  //    form with the remembered location; the next plan is varied
  await page.goto("/");
  await expect(page.getByRole("heading", { name: /Ready when/ })).toBeVisible();
  await expect(page.getByRole("group", { name: /Daily workout time/ })).toBeVisible();
  await expect(page.getByRole("link", { name: /^Last workout:/ })).toContainText(name);
  await page.getByRole("link", { name: "Start workout" }).click();
  await expect(page).toHaveURL(/\/plan$/);
  await expect(page.getByLabel("Location").locator("option:checked")).toHaveText(new RegExp(name));
  await page.getByText("15 min").click();
  await page.getByRole("button", { name: "Generate workout" }).click();
  // the mobile project runs after desktop on the same database, so 1 or more sessions
  await expect(page.getByText(/varied against your last [1-3] sessions?/)).toBeVisible();
});

test("every screen is behind the sign-in while the gate is on", async ({ page }) => {
  for (const path of ["/history", "/plan", "/locations", "/sessions/1", "/profile"]) {
    await page.goto(path);
    await expect(page.getByRole("heading", { name: "Sign in to continue." })).toBeVisible();
    await expect(page.getByRole("navigation", { name: "Main" })).toHaveCount(0);
    await expect(page.locator(".history-list")).toHaveCount(0);
  }
});
