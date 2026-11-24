import { readFileSync } from "node:fs";
import { join } from "node:path";
import { expect, test } from "@playwright/test";
import { E2E_ADMIN } from "../playwright.config";

/**
 * Issue #62: a location's photos. Add one from the sheet's Add tile → it is staged, saved with
 * the location and becomes the cover on the card and the plan form; the viewer shows it; a
 * second photo can be made the cover; deleting leaves the equipment alone.
 */

const PHOTO = {
  name: "room.jpg",
  mimeType: "image/jpeg",
  buffer: readFileSync(join(__dirname, "fixtures", "room.jpg")),
};

test("add a photo → cover on the card and plan form → viewer, cover change, delete", async ({
  page,
}, testInfo) => {
  const name = `Photo room ${testInfo.project.name} ${Date.now()}`;
  await page.goto("/locations");
  await page.getByLabel("Username").fill(E2E_ADMIN.username);
  await page.getByLabel("Password").fill(E2E_ADMIN.password);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(
    page.getByRole("banner").getByRole("button", { name: "Account menu" }),
  ).toBeVisible();

  // 1. a new location with one photo added by hand
  await page.getByRole("button", { name: "Add a location" }).click();
  const sheet = page.getByRole("dialog", { name: "Add a location" });
  await sheet.getByLabel("Name").fill(name);
  await expect(sheet.getByText("None yet")).toBeVisible();
  await sheet.getByLabel("Add a photo").setInputFiles(PHOTO);
  await expect(
    sheet.getByRole("listitem", { name: "Photo 1 of 1: Photo, cover, not saved yet" }),
  ).toBeVisible();
  await sheet.getByRole("checkbox", { name: /^Mat/ }).check();
  await sheet.getByRole("button", { name: "Add location" }).click();

  const card = page.getByRole("region", { name });
  await expect(card).toBeVisible();
  const cover = card.getByRole("img", { name: `Photo of ${name}` });
  await expect(cover).toBeVisible();
  await expect(cover).toHaveJSProperty("naturalWidth", 256); // the server-made thumbnail
  await expect(card.getByText("1 photo")).toBeVisible();

  // 2. the same cover on the plan form's location choice
  await card.getByRole("button", { name: "Plan a workout here" }).click();
  await expect(page).toHaveURL(/\/plan$/);
  await expect(page.getByRole("img", { name: `Photo of ${name}` })).toBeVisible();
  await page.goBack();

  // 3. edit: the gallery lists the stored photo; add a second, make it the cover
  await page
    .getByRole("region", { name })
    .getByRole("button", { name: `Edit ${name}` })
    .click();
  const edit = page.getByRole("dialog", { name: "Edit location" });
  await expect(edit.getByRole("listitem", { name: "Photo 1 of 1: Photo, cover" })).toBeVisible();
  await edit.getByLabel("Add a photo").setInputFiles(PHOTO);
  await expect(
    edit.getByRole("listitem", { name: "Photo 2 of 2: Photo, not saved yet" }),
  ).toBeVisible();
  await edit.getByRole("listitem", { name: "Photo 2 of 2: Photo, not saved yet" }).click();
  const viewer = page.getByRole("dialog", { name: /Photo 2 of 2 at/ });
  await expect(viewer).toBeVisible();
  await expect(viewer.getByText("Not saved yet — saved with the location")).toBeVisible();
  await viewer.getByRole("button", { name: "Set as cover" }).click();
  await expect(viewer.getByRole("button", { name: "This is the cover" })).toBeDisabled();
  await viewer.getByRole("button", { name: "Close photo viewer" }).click();
  await edit.getByRole("button", { name: "Save changes" }).click();
  await expect(page.getByRole("region", { name }).getByText("2 photos")).toBeVisible();

  // 4. the viewer on a stored photo: date, caption, delete; equipment untouched
  await page
    .getByRole("region", { name })
    .getByRole("button", { name: `Edit ${name}` })
    .click();
  await expect(edit.getByRole("listitem", { name: "Photo 2 of 2: Photo, cover" })).toBeVisible();
  await edit.getByRole("listitem", { name: "Photo 1 of 2: Photo" }).click();
  const stored = page.getByRole("dialog", { name: /Photo 1 of 2 at/ });
  await expect(stored.getByText(/^Added /)).toBeVisible();
  await expect(stored.getByText("No caption")).toBeVisible();
  page.once("dialog", (d) => d.accept());
  await stored.getByRole("button", { name: "Delete" }).click();
  await expect(page.getByRole("dialog", { name: /Photo 1 of 1 at/ })).toBeVisible();
  await page.getByRole("button", { name: "Close photo viewer" }).click();
  await expect(edit.getByRole("listitem", { name: "Photo 1 of 1: Photo, cover" })).toBeVisible();
  await expect(edit.getByRole("button", { name: "Remove Mat" })).toBeVisible();
  await edit.getByRole("button", { name: "Close" }).click();
  await expect(page.getByRole("region", { name }).getByText("1 photo")).toBeVisible();
  await expect(page.getByRole("region", { name }).getByText("Mat")).toBeVisible();
});
