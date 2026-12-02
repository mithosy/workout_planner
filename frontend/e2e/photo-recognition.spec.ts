import { readFileSync } from "node:fs";
import { join } from "node:path";
import { expect, test, type Page } from "@playwright/test";
import { E2E_ADMIN } from "../playwright.config";

/**
 * Issue #50: upload a photo → (mocked) recognition → correct the suggestions → save the
 * location → the plan form offers only the compatible exercises. The e2e backend has no
 * Roboflow key, so the two recognition endpoints are answered by Playwright route mocks; the
 * location save and the catalog are real.
 */

// a 96×72 synthetic JPEG; the recognition mock never looks at it, but since #62 the real backend
// stores it in the location's gallery when "Keep this photo" stays ticked, so it must be a
// readable photo of at least 64 px
const PHOTO = {
  name: "room.jpg",
  mimeType: "image/jpeg",
  buffer: readFileSync(join(__dirname, "fixtures", "room.jpg")),
};

// #77: the vision model (the configured AI provider) answers first; the Roboflow detector runs
// alongside in mode `both`, which is what this mocked response shows
const ROBOFLOW_MODEL = "gym-equipment-ersfc-ae34r/1";
const INFO = {
  configured: true,
  mode: "both",
  provider: "openai",
  model_id: "gpt-6-luna",
  model_url: "https://universe.roboflow.com/trainers-workspace/gym-equipment-ersfc-ae34r",
  model_license: "CC BY 4.0",
  mapping_version: 1,
  confidence_threshold: 0.4,
  threshold_note: "Provisional",
  max_upload_bytes: 10485760,
  accepted_types: ["image/jpeg", "image/png", "image/webp"],
  privacy_note:
    "The photo is sent to OpenAI (vision model gpt-6-luna) and Roboflow (hosted inference, " +
    `model ${ROBOFLOW_MODEL}) to recognise gym equipment.`,
  labels: [],
  vision: {
    provider: "openai",
    vendor: "OpenAI",
    model_id: "gpt-6-luna",
    prompt_version: "v1",
    vocabulary_size: 76,
  },
  roboflow: {
    model_id: ROBOFLOW_MODEL,
    model_url: "https://universe.roboflow.com/trainers-workspace/gym-equipment-ersfc-ae34r",
    model_license: "CC BY 4.0",
    mapping_version: 1,
    classes: 13,
  },
};

const box = (x: number) => ({ x, y: 300, width: 260, height: 420 });
const RESULT = {
  provider: { name: "openai", model_id: "gpt-6-luna", inference_id: "resp-e2e", latency_ms: 2100 },
  providers: [
    {
      name: "openai",
      model_id: "gpt-6-luna",
      latency_ms: 2100,
      inference_id: "resp-e2e",
      input_tokens: 2400,
      output_tokens: 90,
      failed: null,
    },
    {
      name: "roboflow",
      model_id: ROBOFLOW_MODEL,
      latency_ms: 120,
      inference_id: "inf-e2e",
      input_tokens: null,
      output_tokens: null,
      failed: null,
    },
  ],
  mode: "both",
  mapping_version: 1,
  confidence_threshold: 0.4,
  image: { width: 1024, height: 768 },
  detections: [
    { id: 1, label: "Lat pulldown machine", confidence: 0.93, box: box(200), kind: "equipment" },
    // named by the vision model without a place: no box is drawn for it
    { id: 2, label: "Smith machine", confidence: 0.81, box: null, kind: "equipment" },
    { id: 3, label: "reg curl machine", confidence: 0.7, box: box(820), kind: "ambiguous" },
    { id: 4, label: "Lat Pull Down", confidence: 0.55, box: box(260), kind: "equipment" },
    { id: 5, label: "lateral raises machine", confidence: 0.5, box: box(900), kind: "unsupported" },
  ],
  suggestions: [
    {
      equipment: "lat_pulldown_machine",
      confidence: 0.93,
      detection_ids: [1, 4],
      labels: ["Lat pulldown machine", "Lat Pull Down"],
      note: null,
      source: "both",
    },
    {
      equipment: "smith_machine",
      confidence: 0.81,
      detection_ids: [2],
      labels: ["Smith machine"],
      note: "bar on vertical rails",
      source: "vision",
    },
  ],
  ambiguous: [
    {
      detection_id: 3,
      label: "reg curl machine",
      confidence: 0.7,
      candidates: ["leg_curl_machine", "seated_leg_curl_machine"],
      question: "Is it a lying (face-down) leg curl or a seated leg curl machine?",
      note: null,
    },
  ],
  unsupported: [
    {
      detection_id: 5,
      label: "lateral raises machine",
      confidence: 0.5,
      reason: "The exercise dataset has no lateral-raise-machine exercise.",
    },
  ],
  unknown: [],
  below_threshold: 1,
  dropped_unknown_ids: 0,
  notes: ["Suggestions only: nothing is added until you confirm."],
};

async function mockRecognition(page: Page, recognize: { status: number; body: unknown }) {
  await page.route("**/api/equipment/recognition", (route) => route.fulfill({ json: INFO }));
  await page.route("**/api/equipment/recognize", (route) =>
    route.fulfill({ status: recognize.status, json: recognize.body }),
  );
}

async function signInAndOpenSheet(page: Page, name: string) {
  await page.goto("/locations");
  await page.getByLabel("Username").fill(E2E_ADMIN.username);
  await page.getByLabel("Password").fill(E2E_ADMIN.password);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(
    page.getByRole("banner").getByRole("button", { name: "Account menu" }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Add a location" }).click();
  const sheet = page.getByRole("dialog", { name: "Add a location" });
  await sheet.getByLabel("Name").fill(name);
  return sheet;
}

test("photo → mocked recognition → correction → saved location → compatible exercises", async ({
  page,
}, testInfo) => {
  const name = `Photo gym ${testInfo.project.name} ${Date.now()}`;
  await mockRecognition(page, { status: 200, body: RESULT });
  const sheet = await signInAndOpenSheet(page, name);

  // a manual pick first: it must survive the photo step untouched
  await sheet.getByRole("checkbox", { name: /^Dumbbells/ }).check();
  await expect(sheet.getByRole("button", { name: "Remove Dumbbells" })).toBeVisible();

  await sheet.getByRole("button", { name: "Identify equipment from photo" }).click();
  await expect(sheet.getByText(/sent to OpenAI \(vision model gpt-6-luna\) and Roboflow/)).toBeVisible();
  await sheet.getByLabel("Equipment photo").setInputFiles(PHOTO);

  // the photo, its boxes and the editable suggestions
  await expect(sheet.getByRole("img", { name: "Your equipment photo" })).toBeVisible();
  await expect(sheet.locator(".photo-boxes rect")).toHaveCount(4); // the Smith machine was named without a box
  const lat = sheet.getByRole("checkbox", { name: /^Lat pulldown machine/ });
  const smith = sheet.getByRole("checkbox", { name: /^Smith machine/ });
  await expect(lat).toBeChecked();
  await expect(smith).toBeChecked();
  await expect(sheet.getByText("93% · box 1, 4")).toBeVisible(); // duplicates merged
  await expect(sheet.getByText(/lateral raises machine \(50%\)/)).toBeVisible(); // unsupported
  // nothing is applied yet: the chips still show only the manual pick
  await expect(sheet.getByRole("button", { name: "Remove Dumbbells" })).toBeVisible();
  await expect(sheet.getByRole("button", { name: "Remove Lat pulldown machine" })).toHaveCount(0);

  // correct the suggestions: drop the Smith machine, answer the leg curl question
  const add = sheet.getByRole("button", { name: /Add \d to location|Nothing to add/ });
  await expect(add).toBeDisabled(); // the ambiguity has to be answered first
  await smith.uncheck();
  await sheet.getByRole("radio", { name: /^Seated leg curl machine/ }).check();
  await expect(add).toHaveText(/Add 2 to location/);
  await add.click();

  // merged into the picked chips; the manual pick is still there
  for (const chip of ["Dumbbells", "Lat pulldown machine", "Seated leg curl machine"]) {
    await expect(sheet.getByRole("button", { name: `Remove ${chip}` })).toBeVisible();
  }
  await expect(sheet.getByRole("button", { name: "Remove Smith machine" })).toHaveCount(0);
  // the list is back and the machines are ticked there too (manual entry still works)
  await expect(sheet.getByRole("checkbox", { name: /^Lat pulldown machine/ })).toBeChecked();
  await expect(sheet.getByRole("checkbox", { name: /^Smith machine/ })).not.toBeChecked();
  await sheet.getByRole("checkbox", { name: /^Mat/ }).check();

  // #62: the photo waits in the strip, captioned with what was added, until the location is saved
  await expect(
    sheet.getByRole("listitem", {
      name: "Photo 1 of 1: Lat pulldown machine, Seated leg curl machine, cover, not saved yet",
    }),
  ).toBeVisible();

  await sheet.getByRole("button", { name: "Add location" }).click();
  const card = page.getByRole("region", { name });
  await expect(card).toBeVisible();
  await expect(
    card.getByText("Dumbbells · Mat · Lat pulldown machine · Seated leg curl machine"),
  ).toBeVisible();
  // the kept photo became the cover and is served by the API
  const cover = card.getByRole("img", { name: `Photo of ${name}` });
  await expect(cover).toBeVisible();
  await expect(cover).toHaveJSProperty("naturalWidth", 256);
  await expect(card.getByText("1 photo")).toBeVisible();

  // the plan form lists only what is compatible: pulldowns and the seated leg curl, not the
  // lying leg curl, Smith machine lifts or any other cable/machine exercise
  await card.getByRole("button", { name: "Plan a workout here" }).click();
  await expect(page).toHaveURL(/\/plan$/);
  // the exercises row lives inside the collapsible Limits section (#87)
  await page.getByRole("button", { name: /Anything to go easy on today/ }).click();
  await page.getByRole("button", { name: "Skip some exercises" }).click();
  const skip = page.getByRole("dialog", { name: "Skip some exercises" });
  await skip.getByPlaceholder(/Search/).fill("pulldown");
  await expect(skip.getByRole("checkbox", { name: "Skip Wide-Grip Lat Pulldown" })).toBeVisible();
  await skip.getByPlaceholder(/Search/).fill("leg curl");
  await expect(skip.getByRole("checkbox", { name: "Skip Seated Leg Curl" })).toBeVisible();
  await expect(skip.getByRole("checkbox", { name: "Skip Lying Leg Curls" })).toHaveCount(0);
  await skip.getByPlaceholder(/Search/).fill("smith");
  await expect(skip.getByRole("checkbox")).toHaveCount(0);
  await skip.getByPlaceholder(/Search/).fill("cable");
  await expect(skip.getByRole("checkbox", { name: "Skip Seated Cable Rows" })).toHaveCount(0);
});

test("cancelling the photo step leaves the picked equipment unchanged", async ({
  page,
}, testInfo) => {
  await mockRecognition(page, { status: 200, body: RESULT });
  const sheet = await signInAndOpenSheet(page, `Cancel ${testInfo.project.name} ${Date.now()}`);
  await sheet.getByRole("checkbox", { name: /^Bench/ }).check();
  await sheet.getByRole("button", { name: "Identify equipment from photo" }).click();
  await sheet.getByLabel("Equipment photo").setInputFiles(PHOTO);
  await expect(sheet.getByRole("checkbox", { name: /^Lat pulldown machine/ })).toBeChecked();
  await expect(sheet.getByRole("checkbox", { name: /^Keep this photo/ })).toBeChecked();
  await sheet.getByRole("button", { name: "Cancel" }).click();
  await expect(sheet.getByRole("button", { name: "Remove Bench" })).toBeVisible();
  await expect(sheet.getByText("None yet")).toBeVisible(); // #62: no photo kept on cancel
  await expect(sheet.getByRole("button", { name: "Remove Lat pulldown machine" })).toHaveCount(0);
  await expect(sheet.getByRole("checkbox", { name: /^Lat pulldown machine/ })).not.toBeChecked();
});

test("a provider failure is explained and manual entry keeps working", async ({
  page,
}, testInfo) => {
  await mockRecognition(page, {
    status: 504,
    body: {
      detail:
        "The recognition service did not answer in time. You can still pick the equipment by hand.",
    },
  });
  const sheet = await signInAndOpenSheet(page, `Timeout ${testInfo.project.name} ${Date.now()}`);
  await sheet.getByRole("button", { name: "Identify equipment from photo" }).click();
  await sheet.getByLabel("Equipment photo").setInputFiles(PHOTO);
  await expect(sheet.getByRole("alert")).toContainText("did not answer in time");
  await sheet.getByRole("button", { name: "Back to the list" }).click();
  await sheet.getByRole("checkbox", { name: /^Leg press machine/ }).check();
  await expect(sheet.getByRole("button", { name: "Remove Leg press machine" })).toBeVisible();
});

test("without a server key the photo button is disabled and says so", async ({
  page,
}, testInfo) => {
  // no route mock: the e2e backend really has no key
  const sheet = await signInAndOpenSheet(page, `No key ${testInfo.project.name} ${Date.now()}`);
  await expect(sheet.getByRole("button", { name: "Identify equipment from photo" })).toBeDisabled();
  await expect(sheet.getByText("Photo recognition is not set up on this server.")).toBeVisible();
});
