import { expect, test, type Page } from "@playwright/test";
import { E2E_ADMIN } from "../playwright.config";

/**
 * Issue #72: the admin creates a member → the member signs in with the temporary password, sets
 * their own, adds a location and generates a plan → neither user sees anything of the other →
 * the admin deactivates the member → the member is signed out on the next request. Two browser
 * contexts, one backend.
 */

async function signIn(page: Page, username: string, password: string) {
  await expect(page.getByRole("heading", { name: "Sign in to continue." })).toBeVisible();
  await page.getByLabel("Username").fill(username);
  await page.getByLabel("Password").fill(password);
  await page.getByRole("button", { name: "Sign in" }).click();
}

test("admin creates a member → isolated data → deactivation signs the member out", async ({
  browser,
  page: admin,
}, testInfo) => {
  const stamp = `${testInfo.project.name}-${Date.now()}`;
  const username = `member-${stamp}`;
  const ownPassword = `own-password-${stamp}`;
  const adminLocation = `Admin HQ ${stamp}`;
  const memberLocation = `Member gym ${stamp}`;

  // 1. the admin signs in, lands on the admin page and creates the member
  await admin.goto("/admin");
  await signIn(admin, E2E_ADMIN.username, E2E_ADMIN.password);
  await expect(admin.getByRole("heading", { name: "Manage users." })).toBeVisible();
  await expect(admin.getByRole("row", { name: `@${E2E_ADMIN.username}` })).toContainText("admin");
  await admin.getByLabel("Username").fill(username);
  await admin.getByLabel("Display name (optional)").fill("E2E Member");
  await admin.getByRole("button", { name: "Create user" }).click();
  await expect(admin.getByRole("heading", { name: `Account created for @${username}` })).toBeVisible();
  const temporary = (await admin.getByTestId("temporary-password").textContent())?.trim() ?? "";
  expect(temporary.length).toBeGreaterThanOrEqual(12);
  await admin.getByRole("button", { name: "Done" }).click();
  const memberRow = admin.getByRole("row", { name: `@${username}` });
  await expect(memberRow).toContainText("temporary password");
  // the admin's own row has no deactivate / demote
  const ownRow = admin.getByRole("row", { name: `@${E2E_ADMIN.username}` });
  await expect(ownRow.getByRole("button", { name: "Deactivate" })).toBeDisabled();
  await expect(ownRow.getByRole("button", { name: "Make member" })).toBeDisabled();

  // the admin also has a location of their own
  await admin.goto("/locations");
  await admin.getByRole("button", { name: "Add a location" }).click();
  const adminSheet = admin.getByRole("dialog", { name: "Add a location" });
  await adminSheet.getByLabel("Name").fill(adminLocation);
  await adminSheet.getByRole("checkbox", { name: /^Mat/ }).check();
  await adminSheet.getByRole("button", { name: "Add location" }).click();
  await expect(admin.getByRole("region", { name: adminLocation })).toBeVisible();

  // 2. the member, in a second browser: temporary password → own password → the app
  const memberContext = await browser.newContext(testInfo.project.use);
  const member = await memberContext.newPage();
  await member.goto("/locations");
  await signIn(member, username, temporary);
  await expect(member.getByRole("heading", { name: "Set a new password." })).toBeVisible();
  await expect(member.getByRole("navigation", { name: "Main" })).toHaveCount(0);
  await member.getByLabel("Temporary password").fill(temporary);
  await member.getByLabel(/New password/).fill(ownPassword);
  await member.getByLabel("Repeat the new password").fill(ownPassword);
  await member.getByRole("button", { name: "Set password and continue" }).click();
  await expect(member.getByRole("banner").getByRole("button", { name: "Account menu" })).toBeVisible();

  // nothing of the admin's, and no admin page
  await expect(member.getByRole("region", { name: adminLocation })).toHaveCount(0);
  await member.getByRole("button", { name: "Account menu" }).click();
  await expect(member.getByRole("dialog", { name: "Account" })).toContainText(`@${username}`);
  await expect(member.getByRole("link", { name: "Manage users" })).toHaveCount(0);
  await member.keyboard.press("Escape");
  await member.goto("/admin");
  await expect(member.getByRole("heading", { name: "Manage users." })).toHaveCount(0);
  await expect(member.getByText(/could not be found|not found/i).first()).toBeVisible();

  // the member adds a location and generates a plan there
  await member.goto("/locations");
  await member.getByRole("button", { name: "Add a location" }).click();
  const sheet = member.getByRole("dialog", { name: "Add a location" });
  await sheet.getByLabel("Name").fill(memberLocation);
  await sheet.getByRole("checkbox", { name: /^Dumbbells/ }).check();
  await sheet.getByRole("button", { name: "Add location" }).click();
  const card = member.getByRole("region", { name: memberLocation });
  await expect(card).toBeVisible();
  await card.getByRole("button", { name: "Plan a workout here" }).click();
  await member.getByLabel("Time available").fill("30");
  await member.getByRole("button", { name: "Build my workout" }).click();
  await expect(member.getByRole("heading", { name: /Your workout/ })).toBeVisible();

  // 3. the admin sees none of it (list and plan form), even after a reload
  await admin.reload();
  await expect(admin.getByRole("region", { name: adminLocation })).toBeVisible();
  await expect(admin.getByRole("region", { name: memberLocation })).toHaveCount(0);
  await admin.goto("/plan");
  await expect(admin.getByRole("radio", { name: new RegExp(memberLocation) })).toHaveCount(0);

  // 4. the admin deactivates the member → the member's next request ends their session
  await admin.goto("/admin");
  await admin.getByRole("row", { name: `@${username}` }).getByRole("button", { name: "Deactivate" }).click();
  await expect(admin.getByRole("row", { name: `@${username}` })).toContainText("deactivated");
  await member.goto("/locations");
  await expect(member.getByRole("heading", { name: "Sign in to continue." })).toBeVisible();
  await signIn(member, username, ownPassword);
  await expect(member.getByText("This account has been deactivated")).toBeVisible();

  // 5. reactivate: the member's data is still theirs
  await admin.getByRole("row", { name: `@${username}` }).getByRole("button", { name: "Reactivate" }).click();
  await expect(admin.getByRole("row", { name: `@${username}` })).toContainText("active");
  await member.getByRole("button", { name: "Sign in" }).click();
  await expect(member.getByRole("region", { name: memberLocation })).toBeVisible();
  await memberContext.close();
});
