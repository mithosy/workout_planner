import { expect, test } from "@playwright/test";
import { E2E_ADMIN } from "../playwright.config";

const API = `http://localhost:${process.env.E2E_API_PORT ?? "8000"}`;

/**
 * The single MVP journey (brief §2): configure a location → generate → start → log sets →
 * refresh (sets persist) → finish → history. Runs on a desktop and a 375 px mobile viewport.
 */
test("configure → generate → log sets → refresh → history", async ({ page }, testInfo) => {
  const name = `E2E ${testInfo.project.name} ${Date.now()}`;

  // 1. sign in and create a location
  await page.goto("/locations");
  await expect(page.getByRole("heading", { name: "Sign in to continue." })).toBeVisible();
  await page.getByLabel("Username").fill(E2E_ADMIN.username);
  await page.getByLabel("Password").fill(E2E_ADMIN.password);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("banner").getByRole("button", { name: "Account menu" })).toBeVisible();
  await page.getByRole("button", { name: "Add a location" }).click();
  const sheet = page.getByRole("dialog", { name: "Add a location" });
  await sheet.getByLabel("Name").fill(name);
  await sheet.getByLabel("Search equipment").fill("dumb");
  await expect(sheet.getByRole("checkbox", { name: /^Mat/ })).toHaveCount(0);
  await sheet.getByRole("checkbox", { name: /^Dumbbells/ }).check();
  await sheet.getByRole("button", { name: "Clear search" }).click();
  await sheet.getByRole("checkbox", { name: /^Mat/ }).check();
  await expect(sheet.getByRole("button", { name: "Remove Mat" })).toBeVisible();
  await sheet.getByRole("button", { name: "Add location" }).click();
  const card = page.getByRole("region", { name });
  await expect(card).toBeVisible();
  await expect(card.getByText("Dumbbells · Mat")).toBeVisible();

  // 2. "Plan a workout here" opens the plan form with the location selected; 30-minute plan
  await card.getByRole("button", { name: "Plan a workout here" }).click();
  await expect(page).toHaveURL(/\/plan$/);
  await expect(page.getByRole("radio", { name: new RegExp(name) })).toBeChecked();
  await page.getByLabel("Time available").fill("30");
  await page.getByRole("button", { name: "Build my workout" }).click();
  await expect(page.getByRole("heading", { name: /Your workout/ })).toBeVisible();
  await expect(page.getByRole("navigation", { name: "Main" })).toBeVisible();
  await expect(page.getByRole("link", { name: /Guide on YouTube/ }).first()).toHaveAttribute(
    "href",
    /^https:\/\/www\.youtube\.com\/results\?search_query=.+/,
  );
  const planned = await page.locator(".exercise-list .exercise").count();
  expect(planned).toBeGreaterThanOrEqual(3);

  // 3. start it: the session overview lists every exercise; open the first one, time a set,
  //    finish the exercise and correct the numbers in the review (issues #37, #38)
  await page.getByRole("button", { name: "Start this workout" }).click();
  await expect(page).toHaveURL(/\/sessions\/\d+$/);
  await expect(page.getByText(/0 of \d+ exercises completed/)).toBeVisible();
  const rows = page.locator(".session-list .session-row");
  expect(await rows.count()).toBeGreaterThanOrEqual(3);
  // the warm-up is the first row (issue #42); the journey times the first main exercise
  await expect(rows.first()).toContainText("Warm-up");
  const mainRows = rows.filter({ hasNotText: "Warm-up" });
  await expect(mainRows.first()).toContainText("Not yet");
  await mainRows.first().click();
  await page.getByRole("button", { name: "Start set" }).click();
  await page.waitForTimeout(1300); // the set has to be timed to count
  await page.getByRole("button", { name: "Finish exercise" }).click();
  await expect(page.getByRole("heading", { name: "Nice work." })).toBeVisible();
  await expect(page.getByText(/1 of \d+ sets recorded/)).toBeVisible();
  const firstSet = page.locator(".review-set").first();
  await firstSet.getByLabel(/Reps|Seconds/).fill("8");
  await firstSet.getByLabel("Weight kg").fill("12.5");
  await firstSet.getByLabel("Effort").selectOption("7");
  await page.getByLabel("Add a note (optional)").fill("Felt strong");
  await page.getByRole("button", { name: "Save and back to session" }).click();
  await expect(page.getByText(/1 of \d+ exercises completed/)).toBeVisible();
  await expect(mainRows.first()).toContainText("Completed · 1 set");

  // 4. refresh: the timed set, its numbers and the note are still there (loaded from the API)
  await page.reload();
  const reloadedRows = page.locator(".session-list .session-row").filter({ hasNotText: "Warm-up" });
  await expect(reloadedRows.first()).toContainText("Completed · 1 set");
  await reloadedRows.first().click();
  await expect(page.getByText(/8 reps · 12\.5 kg · effort 7\/10|8s hold · 12\.5 kg · effort 7\/10/)).toBeVisible();
  await expect(page.getByText(/0:0[1-9] active · 0:00 rest/)).toBeVisible();
  await expect(page.getByText("How it felt: Felt strong")).toBeVisible();
  await page.getByRole("button", { name: "Session" }).click();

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
  await expect(page.getByRole("radio", { name: new RegExp(name) })).toBeChecked();
  await page.getByLabel("Time available").fill("15");
  await page.getByRole("button", { name: "Build my workout" }).click();
  // the mobile project runs after desktop on the same database, so 1 or more sessions
  await expect(page.getByText(/varied against your last [1-3] sessions?/)).toBeVisible();
});

/**
 * Limits (#87): a limit set in the profile applies to every workout and shows as a dashed chip
 * on the plan form; a body area ticked for the day is excluded as well. Both are checked against
 * the catalog's primary muscles of the plan the API returned.
 */
test("limits: a body area for today and a limit for every workout are both excluded", async ({
  page,
}, testInfo) => {
  const name = `Limits ${testInfo.project.name} ${Date.now()}`;
  await page.goto("/locations");
  await page.getByLabel("Username").fill(E2E_ADMIN.username);
  await page.getByLabel("Password").fill(E2E_ADMIN.password);
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.getByRole("button", { name: "Add a location" }).click();
  const sheet = page.getByRole("dialog", { name: "Add a location" });
  await sheet.getByLabel("Name").fill(name);
  await sheet.getByRole("checkbox", { name: /^Dumbbells/ }).check();
  await sheet.getByRole("checkbox", { name: /^Bench/ }).check();
  await sheet.getByRole("checkbox", { name: /^Mat/ }).check();
  await sheet.getByRole("button", { name: "Add location" }).click();
  await page.getByRole("region", { name }).getByRole("button", { name: "Plan a workout here" }).click();
  await expect(page).toHaveURL(/\/plan$/);

  // 1. profile: two limits for every workout; the band counts what stays available
  await page.goto("/profile");
  const card = page.getByRole("region", { name: "Limits for every workout" });
  await expect(card.getByRole("button", { name: /Limits for every workout/ })).toHaveAttribute(
    "aria-expanded",
    "true",
  );
  await card.getByRole("checkbox", { name: "Lower back", exact: true }).check();
  await card.getByRole("checkbox", { name: "Nothing overhead", exact: true }).check();
  await expect(card.getByText("2 set")).toBeVisible();
  await expect(card.getByRole("status")).toContainText(/\d+ of \d+ exercises at .* stay available/);
  await page.getByRole("button", { name: "Save profile" }).click();
  await expect(page.getByText("Saved ✓")).toBeVisible();
  // the collapsed state is remembered on this device
  await card.getByRole("button", { name: /Limits for every workout/ }).click();
  await page.reload();
  await expect(
    page
      .getByRole("region", { name: "Limits for every workout" })
      .getByRole("button", { name: /Limits for every workout/ }),
  ).toHaveAttribute("aria-expanded", "false");

  // 2. plan form: the profile limits are dashed and locked; a body area is ticked for today
  await page.goto("/plan");
  await expect(page.getByRole("radio", { name: new RegExp(name) })).toBeChecked();
  const toggle = page.getByRole("button", { name: /Anything to go easy on today/ });
  await expect(toggle).toContainText("2 always");
  await expect(page.getByLabel("Chosen limits")).toContainText("Lower back");
  await toggle.click();
  const fixed = page.locator(".chip-fixed", { hasText: "Lower back" });
  await expect(fixed).toContainText("· always");
  await expect(fixed.getByRole("checkbox")).toHaveCount(0); // not tickable on the day
  await expect(page.getByRole("checkbox", { name: "Lower back", exact: true })).toHaveCount(0);
  await expect(page.getByText("Dashed items apply to every workout")).toBeVisible();
  await expect(page.getByText(/Nothing skipped/)).toHaveCount(0);
  await page.getByRole("checkbox", { name: "Shoulders", exact: true }).check();
  await expect(toggle).toContainText("1 today · 2 always");
  // collapsed, the chosen items are previewed; expanded again for the build
  await toggle.click();
  const preview = page.getByLabel("Chosen limits");
  await expect(preview).toContainText("Shoulders");
  await expect(preview).toContainText("Lower back");
  await expect(preview).toContainText("Nothing overhead");

  // 3. build: both the day's and the profile's limits are excluded from the returned plan
  const [response] = await Promise.all([
    page.waitForResponse((r) => r.url().endsWith("/api/workouts/generate")),
    page.getByRole("button", { name: "Build my workout" }).click(),
  ]);
  const body = await response.json();
  expect(body.status).toBe("plan");
  expect(body.from_profile).toEqual({
    excluded_tags: ["overhead"],
    excluded_body_areas: ["lower_back"],
    excluded_exercise_ids: [],
  });
  expect(body.explanation[0]).toContain("rested body areas: lower back, shoulders");
  const catalog = await (await page.request.get(`${API}/api/exercises`)).json();
  const byId = new Map(catalog.exercises.map((e: { id: string }) => [e.id, e]));
  for (const ex of body.plan.exercises) {
    const cat = byId.get(ex.exercise_id) as { primary_muscles: string[]; tags: string[] };
    expect(cat.primary_muscles).not.toContain("shoulders");
    expect(cat.primary_muscles).not.toContain("lower back");
    expect(cat.tags).not.toContain("overhead");
  }
  await expect(page.getByRole("heading", { name: /Your workout/ })).toBeVisible();

  // 4. clear the profile limits again (the mobile project shares this account)
  await page.goto("/profile");
  const again = page.getByRole("region", { name: "Limits for every workout" });
  await again.getByRole("button", { name: /Limits for every workout/ }).click();
  await again.getByRole("checkbox", { name: "Lower back", exact: true }).uncheck();
  await again.getByRole("checkbox", { name: "Nothing overhead", exact: true }).uncheck();
  await page.getByRole("button", { name: "Save profile" }).click();
  await expect(page.getByText("Saved ✓")).toBeVisible();
});

test("every screen is behind the sign-in while the gate is on", async ({ page }) => {
  for (const path of ["/history", "/plan", "/locations", "/sessions/1", "/profile", "/admin"]) {
    await page.goto(path);
    await expect(page.getByRole("heading", { name: "Sign in to continue." })).toBeVisible();
    await expect(page.getByRole("navigation", { name: "Main" })).toHaveCount(0);
    await expect(page.locator(".history-list")).toHaveCount(0);
  }
});
