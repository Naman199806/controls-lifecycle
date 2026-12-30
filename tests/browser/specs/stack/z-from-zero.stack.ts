import { expect, test, type Browser, type BrowserContext, type Locator, type Page } from "@playwright/test";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import path from "node:path";

/**
 * Brief 325: a pilot's first day, by clicking, on the real stack. An empty company: a production admin on a desktop
 * signs in, makes the plant and the line, loads every file of the sample plant through its own screen, confirms what
 * was read, publishes the line drawn from the floor plan, and reaches the machine card, a stop and its fix, the shift
 * handover and the pilot report. Then an operator on a phone does the floor part. Screens are compared with the
 * sample plant's truth.json. All data is sample data (scripts/sample_plant/).
 *
 * Brief 329: every file goes in through "Add your files"; differently spelled names are asked about once.
 *
 * It also counts clicks and seconds per step (docs/pilot/first-day.md): written to test-results, never to the docs.
 * "Clicks" are presses, list choices and file picks; typing is not counted; a screen opened by address is counted
 * apart, because a person needs at least one more click to get there.
 */
const AUTH = process.env.STACK_AUTH_URL ?? "http://127.0.0.1:9166";
const API = process.env.STACK_API_URL ?? "http://127.0.0.1:8166";
const WEB = process.env.STACK_WEB_URL ?? "http://localhost:3166";
const DIR = process.env.STACK_SAMPLE_PLANT ?? path.resolve(__dirname, "../../../stack/out/sample_plant");
const PEOPLE: Record<"admin" | "operator", { email: string; name: string }> = JSON.parse(process.env.STACK_NEWCOMERS ?? "null");
const truth = () => JSON.parse(readFileSync(path.join(DIR, "truth.json"), "utf-8"));
const file = (name: string) => path.join(DIR, name);

test.describe.configure({ mode: "serial", timeout: 180_000 });

// ---- the count ------------------------------------------------------------------------------------------------------

type Step = { who: string; step: string; clicks: number; screens: number; seconds: number };
const steps: Step[] = [];
let now: Step;

async function step(who: string, name: string, run: () => Promise<void>): Promise<void> {
  now = { who, step: name, clicks: 0, screens: 0, seconds: 0 };
  const t = Date.now();
  await test.step(name, run);
  now.seconds = Math.round((Date.now() - t) / 100) / 10;
  steps.push(now);
}
const click = async (l: Locator) => { now.clicks++; await l.click(); };
const choose = async (l: Locator, option: string | { label: string }) => { now.clicks++; await l.selectOption(option); };
const pick = async (l: Locator, name: string) => { now.clicks++; await l.setInputFiles(file(name)); };
const go = async (page: Page, url: string) => {
  now.screens++;
  await page.goto(url);
  await settle(page);
};
/** Wait until the screen has its data: a file set on an input before the page is live is simply lost. */
const settle = async (page: Page) => { await page.waitForLoadState("networkidle", { timeout: 10_000 }).catch(() => {}); };

// ---- the two people -------------------------------------------------------------------------------------------------

let admin: Page;
let operator: Page;
const contexts: BrowserContext[] = [];
/** API calls refused, from the very first page (brief 384): signed out, or without a company, nothing may ask. */
const refused: string[] = [];

async function newPage(browser: Browser, options: Parameters<Browser["newContext"]>[0]): Promise<Page> {
  const context = await browser.newContext({ baseURL: WEB, ...options });
  contexts.push(context);
  return context.newPage();
}

const watch = (page: Page, who: string) =>
  page.on("response", (r) => { if (r.status() === 401 && r.url().startsWith(API)) refused.push(`${who} ${r.url().slice(API.length)}`); });

async function signIn(page: Page, email: string): Promise<void> {
  await page.getByLabel("Work email").fill(email);
  await click(page.getByRole("button", { name: "Email me a sign-in link" }));
  await expect(page.getByText(`Check ${email} for a sign-in link`)).toBeVisible();
  const res = await page.request.get(`${AUTH}/_test/magic-link?email=${encodeURIComponent(email)}`);
  expect(res.ok()).toBeTruthy();
  now.clicks++;   // the link in the mail
  await page.goto((await res.json()).link);
}

const main = (page: Page) => page.locator("main").filter({ visible: true }).first();
const region = (page: Page, name: string) => page.getByRole("region", { name });
const input = (page: Page, label: string) => page.locator(`input[type=file][aria-label="${label}"]`).first();

let lineId = "";

test.beforeAll(async ({ browser }) => {
  expect(PEOPLE, "run through tests/stack/stack.py: it seeds the two newcomers").toBeTruthy();
  admin = await newPage(browser, { viewport: { width: 1440, height: 900 } });
});

test.afterAll(async () => {
  const out = path.resolve(__dirname, "../../test-results");
  mkdirSync(out, { recursive: true });
  writeFileSync(path.join(out, "first-day-steps.json"), JSON.stringify(steps, null, 1));
  console.log(["who | step | clicks | screens | seconds", ...steps.map((s) => `${s.who} | ${s.step} | ${s.clicks} | ${s.screens} | ${s.seconds}`)].join("\n"));
  await Promise.all(contexts.map((c) => c.close()));
});

// ---- "Add your files" (brief 329): every file goes in through one page -------------------------------------------------

const row = (name: string) => main(admin).getByRole("list", { name: "Your files" }).locator(":scope > li").filter({ hasText: name });
/** Continue to the screen that reads this file. The row has already chosen the line or machine; check it did. */
async function open(name: string, chosen?: { field: "Machine" | "Line"; shows: string }): Promise<void> {
  if (chosen) await expect(row(name).getByRole("combobox", { name: chosen.field }).locator("option:checked")).toContainText(chosen.shows);
  await click(row(name).getByRole("button", { name: "Continue" }));
  await expect(admin).not.toHaveURL(/add-data\/files/);
}
/** The browser's Back button: the list of files is still there. */
async function back(): Promise<void> {
  now.clicks++;
  await admin.goBack();
  await expect(admin).toHaveURL(/add-data\/files/);
  await settle(admin);
}
/** Answer "Is this the same ...?" until no question is left; returns how many a person answered. */
async function sayYes(): Promise<number> {
  const yes = main(admin).getByRole("button", { name: "Yes, the same" });
  let n = 0;
  await expect(yes.first()).toBeVisible({ timeout: 30_000 });
  for (let left = await yes.count(); left > 0; left = await yes.count()) {
    await click(yes.first());
    await expect(yes).toHaveCount(left - 1, { timeout: 30_000 });
    n++;
  }
  return n;
}

test("sign in, then the company, the plant and the line", async () => {
  const t = truth();
  watch(admin, "admin");
  const asked: string[] = [];
  const note = (r: { url(): string; method(): string }) => { if (r.url().startsWith(API) && r.method() !== "OPTIONS") asked.push(r.url().slice(API.length)); };
  admin.on("request", note);

  await step("admin", "Sign in", async () => {
    await go(admin, "/login");
    await signIn(admin, PEOPLE.admin.email);
    await expect(admin).toHaveURL(/\/onboarding/);
  });
  // Brief 384: with no company yet, only the list of companies is asked for.
  await settle(admin);
  admin.off("request", note);
  expect([...new Set(asked.filter((url) => !url.startsWith("/auth/sso/discover")))]).toEqual(["/tenants/me"]);

  await step("admin", "Create the company, plant and line", async () => {
    await admin.getByLabel("Company name").fill(t.plant);
    await click(admin.getByRole("button", { name: "Create company" }));
    await click(admin.getByRole("button", { name: "Not now", exact: true }));   // AI stays off (brief 323): the first day works without it
    await admin.getByLabel("Plant", { exact: true }).fill("Sample Juice plant");
    await admin.getByLabel("Line", { exact: true }).fill(t.line);
    await click(admin.getByRole("button", { name: "Continue" }));
    await click(admin.getByRole("button", { name: "Skip for now" }));
  });

  await step("admin", "Choose all the files on Add your files", async () => {
    await go(admin, "/");
    await click(main(admin).getByRole("link", { name: "Add your files" }).first());   // first on the setup list
    await expect(admin).toHaveURL(/add-data\/files/);
    now.clicks++;                                                                      // one pick of every file
    await input(admin, "Your files").setInputFiles(Object.keys(t.files).map(file));
    await expect(row("L3_floor_plan.dxf")).toContainText("Floor plan of a line");
    await expect(main(admin).getByRole("list", { name: "Your files" }).locator(":scope > li")).toHaveCount(Object.keys(t.files).length);
  });
});

test("the floor plan makes the five machines, and is the line's layout", async () => {
  const t = truth();
  await step("admin", "Make the machines from the floor plan and publish the line", async () => {
    await open("L3_floor_plan.dxf", { field: "Line", shows: t.line });
    await expect(admin).toHaveURL(/\/lines\/[0-9a-f-]{36}\/layout-editor/);
    lineId = admin.url().match(/\/lines\/([0-9a-f-]{36})/)![1];
    await click(main(admin).getByRole("button", { name: "Read drawing" }));
    for (const name of t.machines) await click(main(admin).getByRole("checkbox", { name: `Create machine “${name}” on this line` }));
    const footprints = t.files["L3_floor_plan.dxf"].machines.length + t.files["L3_floor_plan.dxf"].conveyors;
    await click(main(admin).getByRole("button", { name: `Open in the editor with ${footprints} footprints` }));
    await expect(admin.getByTestId("save-status")).toContainText("Draft saved", { timeout: 30_000 });
    await click(main(admin).getByRole("button", { name: "Publish" }));
    await click(admin.getByRole("button", { name: "Publish now" }));   // the list of what changes (brief 353)
    await expect(admin.getByTestId("save-status")).toContainText("Published", { timeout: 30_000 });
    await back();
  });
});

test("the asset register, work orders, stop log and production counts", async () => {
  const t = truth();
  await step("admin", "Import the asset register, saying which names are ours", async () => {
    const assets = "maximo_assets_LINE3.csv";
    await open(assets);
    await expect(main(admin).getByRole("combobox", { name: "Import into plant" }).locator("option:checked")).toHaveText("Sample Juice plant");
    expect(await sayYes(), "one question for the line, one per machine").toBe(1 + t.machines.length);
    // The infeed drive's asset number names no machine: the person says which.
    await choose(main(admin).getByRole("combobox", { name: "Machine for JL3-VFD-INF" }), { label: "Part of Rotary filler 40 valve" });
    await click(main(admin).getByRole("button", { name: "Import 5 machines and 4 devices" }));
    await expect(main(admin).getByRole("button", { name: "Import another file" })).toBeVisible({ timeout: 30_000 });
    await back();
  });

  await step("admin", "Import work orders", async () => {
    const rows = t.files["maximo_workorders_LINE3.csv"].rows;
    await open("maximo_workorders_LINE3.csv");
    await click(main(admin).getByRole("button", { name: `Import ${rows} work orders` }));
    await expect(main(admin).locator("#unmatched").filter({ visible: true })).toContainText("Nothing to review", { timeout: 30_000 });   // matched by asset ID
    await back();
  });

  const mes = async (name: string) => {
    const rows = t.files[name].rows;
    await open(name, { field: "Line", shows: t.line });
    await click(main(admin).getByRole("button", { name: "Import file" }));
    await expect(main(admin)).toContainText(new RegExp(`${rows} of ${rows} rows · ${rows} matched`), { timeout: 45_000 });
    await back();
  };
  await step("admin", "Import the stop log (MES downtime)", () => mes("MES_L3_downtime_Nov2026.csv"));
  await step("admin", "Import production counts (MES)", () => mes("MES_L3_production_Nov2026.csv"));
});

test("the PLC projects, robot backups and storeroom list", async () => {
  const t = truth();
  const read = async (name: string, machine: string, shown: string) => {
    await open(name, { field: "Machine", shows: machine });
    await expect(main(admin)).toContainText(shown, { timeout: 30_000, useInnerText: true });
    await back();
  };
  await step("admin", "Upload the Rockwell project (L5X)", () => read("L3_Filler.L5X", "Filler", t.files["L3_Filler.L5X"].catalog_numbers[3]));
  await step("admin", "Upload the Siemens project (AML)", () => read("L3_Labeler.aml", "Labeler", t.files["L3_Labeler.aml"].order_numbers[0].replace(" ", "")));   // shown as one catalog number
  await step("admin", "Upload the Mitsubishi module list (CSV)", () => read("L3_Capper_modules.csv", "Capper", t.files["L3_Capper_modules.csv"].models[0]));
  await step("admin", "Upload the robot backups", async () => {
    await read("PALLET_L3.LS", "Palletizer robot", t.files["PALLET_L3.LS"].program);
    await read("PALLET_L3_alarm_history.csv", "Palletizer robot", `${t.files["PALLET_L3_alarm_history.csv"].rows} alarms`);
    await read("CasePack_L3.mod", "Case packer robot", t.files["CasePack_L3.mod"].module);
  });

  await step("admin", "Import the storeroom list", async () => {
    await open("storeroom_LINE3.csv");
    await expect(main(admin)).toContainText("Saved to", { timeout: 30_000 });
    await expect(main(admin).getByTestId("stored-device").first()).toBeVisible();   // the parts read from PLC files are listed
    await back();
  });
});

test("the manual, alarm lists, PM plan, process data, 3D model and plant plan", async () => {
  const t = truth();
  await step("admin", "Read the manual and confirm its fault codes", async () => {
    const codes: string[] = t.files["filler_manual.pdf"].fault_codes;
    await open("filler_manual.pdf", { field: "Machine", shows: "Filler" });
    await expect(main(admin)).toContainText(new RegExp(`${codes.length} (codes?|fault codes?)`), { timeout: 45_000 });
    await click(main(admin).getByRole("link", { name: "Open Review" }));   // a link, so the list of files is kept
    for (const code of codes) await expect(main(admin).getByRole("table").getByRole("button", { name: new RegExp(`${code} `) })).toBeVisible();
    for (let left = codes.length; left > 0; left--) {
      await click(main(admin).getByRole("button", { name: "Confirm", exact: true }).first());
      await expect(main(admin)).toContainText(left > 1 ? `${left - 1} waiting` : /Nothing|0 waiting/);
    }
    now.clicks++;                       // Back to the manual's screen, then Back to the files
    await admin.goBack();
    await back();
  });

  await step("admin", "Import the HMI alarm list and log, confirm the alarms", async () => {
    const alarms = t.files["labeler_wincc_alarms.csv"].rows;
    await open("labeler_wincc_alarms.csv", { field: "Machine", shows: "Labeler" });
    await click(main(admin).getByRole("button", { name: `Confirm ${alarms} alarms` }));
    await expect(main(admin)).toContainText(`${alarms} alarms confirmed`);
    await back();
    await open("labeler_alarm_log.csv", { field: "Machine", shows: "Labeler" });
    await expect(main(admin)).toContainText(`${t.files["labeler_alarm_log.csv"].alarms} alarm stops imported`, { timeout: 30_000 });
    await back();
  });

  await step("admin", "Import the PM task list", async () => {
    await open("pm_tasks_LINE3.csv", { field: "Line", shows: t.line });
    await expect(main(admin)).toContainText(new RegExp(`${t.files["pm_tasks_LINE3.csv"].rows} (tasks? )?added`, "i"), { timeout: 30_000 });
    await back();
  });

  await step("admin", "Import process data", async () => {
    await open("filler_process_L3.csv", { field: "Machine", shows: "Filler" });
    await expect(main(admin)).toContainText(t.files["filler_process_L3.csv"].samples.toLocaleString("en-US"), { timeout: 45_000 });
    await back();
  });

  await step("admin", "Upload the Filler's 3D model", async () => {
    await open("SAMPLE_filler.step", { field: "Machine", shows: "Filler" });
    await expect(main(admin)).toContainText("Ready", { timeout: 60_000 });
    await back();
  });

  await step("admin", "Import the plant's floor plan", async () => {
    await open("plant_floor_plan.dxf");
    await click(main(admin).getByRole("button", { name: "Read drawing" }));
    const lines: string[] = t.files["plant_floor_plan.dxf"].lines;
    for (const l of lines) await expect(main(admin).getByRole("combobox", { name: `Line for ${l}` })).toBeVisible();
    const mine = main(admin).getByRole("combobox", { name: `Line for ${t.line}` });
    if ((await mine.inputValue()) !== lineId) await choose(mine, lineId);
    await click(main(admin).getByRole("button", { name: "Save plan with 1 line" }));
    await expect(main(admin).getByRole("button", { name: /Save plan/ })).toHaveCount(0, { timeout: 30_000 });
  });
});

/** The floor part, the same for both people: the card, a stop and its fix, the handover. */
async function machineCard(page: Page, who: string, engineering: boolean): Promise<void> {
  await step(who, "Open a machine card", async () => {
    await go(page, `/lines/${lineId}/map`);
    const card = page.getByRole("button", { name: "Machine card: Filler", exact: true }).first();
    if (engineering) { now.clicks++; await card.focus(); await page.keyboard.press("Enter"); }
    else await click(card);
    const open = page.locator("[data-machine-card]");
    await expect(open).toContainText("Identity");
    for (const section of ["Critical spares", "Controls", "Process against spec"]) {
      if (engineering) await expect(open).toContainText(section);
      else await expect(open).not.toContainText(section);
    }
    if (engineering) await expect(open).toContainText(truth().files["L3_Filler.L5X"].catalog_numbers[3]);
  });
}

async function stopAndFix(page: Page, who: string, machine: string, wrong: string, fix: string): Promise<void> {
  await step(who, "Log a stop and its fix", async () => {
    await go(page, "/incidents/new");
    await page.getByLabel("What is wrong").fill(wrong);
    await choose(page.getByRole("combobox", { name: "Machine" }), { label: `${machine} · ${truth().line}` });
    await click(page.getByRole("button", { name: "Open incident" }));
    await expect(page).toHaveURL(/\/incidents\/[0-9a-f-]{36}/);
    await click(region(page, "Log an event").getByRole("button", { name: "Worked", exact: true }));
    await page.locator("#quick-text").fill(fix);
    await click(region(page, "Log an event").getByRole("button", { name: "Log worked" }));
    await expect(region(page, "Timeline")).toContainText(fix);
    await click(region(page, "Status").getByRole("button", { name: "Resolve" }));
    await page.getByLabel(/What fixed it/).fill(fix);
    await click(region(page, "Status").getByRole("button", { name: "Resolve", exact: true }).last());
    await expect(region(page, "Status")).toContainText("Resolved");
  });
}

test("the admin's floor part, the shift handover and the pilot report", async () => {
  const t = truth();
  await machineCard(admin, "admin", true);
  await stopAndFix(admin, "admin", "Filler", "Sample: bottle jam at infeed star wheel", "Sample: cleared the jam at the star wheel");

  await step("admin", "Open the shift handover", async () => {
    await go(admin, `/lines/${lineId}`);
    await click(admin.getByRole("navigation", { name: "Line sections" }).getByRole("link", { name: "Handover" }));
    await click(main(admin).getByRole("button", { name: "Handover for the running shift" }));
    await expect(main(admin)).toContainText("Draft from this shift's data");
    await expect(main(admin)).toContainText("Sample: cleared the jam at the star wheel");
  });

  await step("admin", "Open the pilot report and start the pilot", async () => {
    await go(admin, `/onboard?line=${lineId}`);
    await expect(main(admin)).toContainText(`${t.files["storeroom_LINE3.csv"].rows} storeroom rows`);
    await expect(main(admin)).toContainText("Line health report");
    await click(main(admin).getByRole("button", { name: "Start the pilot" }));
    await expect(main(admin).getByRole("button", { name: "Start the pilot" })).toHaveCount(0);
  });
});

test("an operator joins from the invite and does the floor part on a phone", async ({ browser }) => {
  let link = "";
  await step("admin", "Invite the operator with their job and line", async () => {
    await go(admin, "/settings/team");
    await main(admin).getByRole("textbox", { name: /^Email/ }).fill(PEOPLE.operator.email);
    await choose(main(admin).getByRole("combobox", { name: /^Job(?! for)/ }), { label: "Operator" });
    const lines = main(admin).getByRole("combobox", { name: /^Line(?! for)/ });
    const option = lines.locator("option", { hasText: truth().line });
    await expect(option).toHaveCount(1);
    await choose(lines, (await option.getAttribute("value"))!);
    await click(main(admin).getByRole("button", { name: "Send invite" }));
    const shown = main(admin).locator("a, input, code").filter({ hasText: "/invite/" }).or(main(admin).locator("input[value*='/invite/']"));
    await expect(shown.first()).toBeVisible();
    link = await shown.first().evaluate((e) => (e as HTMLInputElement).value || e.textContent || "");
    now.clicks++;   // copy the link
    expect(link).toContain("/invite/");
    expect(link, "the invite names the person who sent it").toContain("by=Sample+Admin");
  });

  operator = await newPage(browser, { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true });
  watch(operator, "operator");
  await step("operator", "Sign in from the invite and join", async () => {
    await go(operator, link.trim());
    await expect(operator).toHaveURL(/\/login/);
    await signIn(operator, PEOPLE.operator.email);
    await click(operator.getByRole("button", { name: "Accept and join" }));
    await expect(operator).toHaveURL(/\/(\?.*)?$/);
    // Brief 330: their Home is their line, with the current stop and the handover, and never the file import list.
    const home = operator.getByTestId("operator-home");
    await expect(home.getByRole("heading", { level: 1, name: truth().line })).toBeVisible();
    await expect(home.getByTestId("current-stop")).toBeVisible();
    await expect(home.getByTestId("handover-summary")).toBeVisible();
    await expect(operator.getByTestId("first-day")).toHaveCount(0);
    expect(await operator.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0);
  });

  await step("admin", "See the operator by name, on the line", async () => {
    await go(admin, `/lines/${lineId}/members`);
    await expect(region(admin, "Who can read this line")).toContainText(PEOPLE.operator.name);
    await go(admin, "/settings/team");
    const row = main(admin).locator(`[data-team-row="${PEOPLE.operator.email}"]`);
    await expect(row).toContainText(PEOPLE.operator.name);
    await expect(row).not.toContainText("Invited user");
  });

  await machineCard(operator, "operator", false);
  await stopAndFix(operator, "operator", "Capper", "Sample: cap chute empty", "Sample: refilled the cap chute");

  await step("operator", "Open the shift handover", async () => {
    await go(operator, `/lines/${lineId}/shift`);
    await expect(main(operator)).toContainText("Shift handover");
    expect(await operator.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0);
  });

  expect(refused, "no signed-in screen asks for data without its token").toEqual([]);
});

/** Brief 330, item 5: two browsers. What the admin changes in one counts on the other's very next request. */
test("changing the operator's job, then removing them, takes effect on their next request", async () => {
  const email = PEOPLE.operator.email;
  const nextMembers = () => operator.waitForResponse((r) => r.url().startsWith(API) && /\/me\/profile$/.test(r.url()));

  await operator.goto("/");                                 // not counted: this is not part of the first day
  await expect(operator.getByTestId("operator-home")).toBeVisible();

  await admin.goto("/settings/team");
  const row = main(admin).locator(`[data-team-row="${email}"]`);
  const saved = admin.waitForResponse((r) => r.request().method() === "PATCH" && r.url().includes("/members/"));
  await row.getByRole("combobox", { name: /^Job for/ }).selectOption("manager");
  expect((await saved).status()).toBe(204);

  let answer = nextMembers();
  await operator.reload();
  expect((await (await answer).json()).job).toBe("manager");
  await expect(operator.getByTestId("operator-home")).toHaveCount(0);

  await admin.goto("/settings/team");
  await row.getByRole("button", { name: "Remove", exact: true }).click();
  const gone = admin.waitForResponse((r) => r.request().method() === "DELETE" && r.url().includes("/members/"));
  await admin.getByRole("button", { name: "Remove member" }).click();
  expect((await gone).status()).toBe(204);
  await expect(row).toHaveCount(0);

  // Brief 384: with no company the frame asks nothing; what the page had begun to ask is refused, and they start over.
  const refusedNow = operator.waitForResponse((r) => r.url().startsWith(API) && r.status() === 401);
  await operator.reload();
  await refusedNow;
  await expect(operator).toHaveURL(/\/onboarding/);
});
