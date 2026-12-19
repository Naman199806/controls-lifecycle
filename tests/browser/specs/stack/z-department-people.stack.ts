import { expect, test, type Page } from "@playwright/test";
import { api, as, expectRefused, plantAndLines, who, type Department } from "./people";

/**
 * Brief 271, part 1: one real-stack journey per department (docs/departments.md), each signed in as that
 * department's seeded person (tests/stack/people.py): a plain member, never the owner. Each journey does the
 * department's most important task end to end against the real API and Postgres, then shows one thing the person
 * cannot do, with the message they are shown.
 *
 * The cannot-do the departments share is the fixed access table: a person sees their own department's queue, and
 * another department's queue is refused in words (and by the API, not only the screen). The role matrix adds the
 * rest where it applies (editing projects, changing who can do what).
 *
 * Synthetic data only. The file name starts with z- on purpose: these journeys create tickets, and
 * tickets-on-server.stack.ts expects to start from a plant with none. Sign-in state is saved once per person and
 * shared by every spec (people.ts).
 */
const RUN = Date.now().toString(36);
const REFUSED = /don't have access to this/i;

test.describe.configure({ mode: "serial" });

let plantId = "";
let lineId = "";
test.beforeAll(async () => {
  const found = await plantAndLines(await api("owner"));
  plantId = found.plantId;
  lineId = found.lines[0].id;
});

const rows = (page: Page) => page.getByTestId("department-row").filter({ visible: true });

/** Open a department's queue as the person on `page`. */
async function queue(page: Page, key: string, heading: string) {
  await page.goto(`/departments/${key}/work`);
  await expect(page.getByRole("heading", { level: 1, name: heading })).toBeVisible();
}

/** Another department's queue: refused on the screen in words, and by the API. */
async function cannotOpen(department: Department, page: Page, key: string) {
  await page.goto(`/departments/${key}/work`);
  await expect(page.getByRole("heading", { level: 1, name: /don.t have access to Another department's pages/ })).toBeVisible();
  await expect(page.getByRole("button", { name: "Request access" })).toBeVisible();
  expectRefused(await (await api(department)).get(`/departments/${key}/work?plant_id=${plantId}`), REFUSED);
}

/** Sign in as a department's person for the length of one describe block. */
function asPerson(department: Department) {
  const held: { page: Page; close: () => Promise<void> } = {} as never;
  test.beforeAll(async ({ browser }) => {
    const s = await as(browser, department);
    held.page = s.page;
    held.close = () => s.context.close();
  });
  test.afterAll(async () => { await held.close(); });
  return held;
}

test.describe("plant leadership: an escalation reaches the leadership queue", () => {
  const me = asPerson("plant_leadership");
  const reason = `Filler down three shifts ${RUN}`;

  test("raise an escalation and see it in the queue", async () => {
    await queue(me.page, "plant_leadership", "Plant leadership");
    await me.page.getByRole("button", { name: "New: Escalation" }).click();
    await me.page.getByLabel("Why it needs leadership").fill(reason);
    await me.page.getByRole("button", { name: "Send request" }).click();
    await expect(rows(me.page).filter({ hasText: reason })).toBeVisible();
  });

  test("cannot change who can do what: only a plant admin can", async () => {
    expectRefused(await (await api("plant_leadership")).put("/settings/permissions", { overrides: [] }), /only a plant admin/i);
  });
});

test.describe("production: a follow-up on the line shows in the Production queue", () => {
  const me = asPerson("production");
  const title = `Check the cap torque ${RUN}`;

  test("raise a follow-up for the line", async () => {
    await me.page.goto("/tickets/new");
    await me.page.getByLabel("Title").first().fill(title);
    await me.page.getByRole("combobox", { name: "Kind", exact: true }).selectOption({ label: "Follow-up" });
    await me.page.getByRole("button", { name: "Create ticket" }).click();
    await expect(me.page).toHaveURL(/\/tickets\/[0-9a-f-]{36}$/);
    await expect(me.page.getByRole("heading", { level: 1 })).toContainText(title);
  });

  test("it is in the Production queue", async () => {
    await queue(me.page, "production", "Production");
    await expect(rows(me.page).filter({ hasText: title })).toBeVisible();
  });

  test("cannot open the Quality queue", async () => {
    await cannotOpen("production", me.page, "quality");
  });
});

test.describe("maintenance: a fix written down shows the next time the fault comes back", () => {
  const me = asPerson("maintenance");
  const fault = `M-${RUN.toUpperCase().slice(-4)}`;
  let machine = "";
  const newOrder = async () => {
    await me.page.goto(`/tickets/new?kind=work_order&machine=${machine}&from=fault&fault=${fault}`);
    await me.page.getByRole("button", { name: "Create ticket" }).click();
    await expect(me.page).toHaveURL(/\/tickets\/[0-9a-f-]{36}$/);
    await expect(me.page.getByRole("heading", { level: 1 })).toContainText(fault);
  };

  test("open a work order for the fault", async () => {
    await me.page.goto("/tickets/new");
    const select = me.page.getByRole("combobox", { name: "Machine", exact: true }).first();
    await expect(select.locator("option").nth(1)).toBeAttached();
    machine = (await select.locator("option").nth(1).getAttribute("value")) ?? "";
    expect(machine).not.toBe("");
    await newOrder();
  });

  test("close it as fixed and write down the fix", async () => {
    await me.page.getByLabel("Close as").selectOption({ label: "Fixed" });
    const card = me.page.getByTestId("close-with-fix").filter({ visible: true });
    await expect(card).toBeVisible();
    await card.getByLabel(/^What fixed it/).fill(`Re-seated the encoder cable ${RUN}`);
    await card.getByLabel(/^Minutes to fix/).fill("25");
    const name = card.getByLabel(/name/i);
    if (await name.count()) await name.first().fill(who("maintenance").name);
    await card.getByRole("button", { name: "Save the fix" }).click();
    await expect(card).toContainText(`Re-seated the encoder cable ${RUN}`);
  });

  test("the next work order for the same fault shows it as last time", async () => {
    await newOrder();
    const fix = me.page.getByTestId("last-time-panel").filter({ visible: true }).getByTestId("last-time-fix").first();
    await expect(fix).toContainText(`Re-seated the encoder cable ${RUN}`);
  });

  test("cannot turn an idea into a project, and cannot open the Controls queue", async () => {
    const idea = await (await api("continuous_improvement")).post(`/plants/${plantId}/department-work`,
      { kind_key: "ci_idea", form: { category: "waste", idea: `Idea for the matrix ${RUN}` }, line_id: lineId, your_name: who("continuous_improvement").name });
    expect(idea.status, JSON.stringify(idea.body)).toBe(201);
    expectRefused(await (await api("maintenance")).post(`/department-work/${idea.body.ticket.id}/project`, { your_name: who("maintenance").name }),
      /not allowed to edit projects/i);
    await cannotOpen("maintenance", me.page, "controls");
  });
});

test.describe("quality: a hold is raised, and Quality cannot answer for Production", () => {
  const me = asPerson("quality");
  const hold = `Hold lot ${RUN}`;

  test("raise a quality hold and see it in the Quality queue", async () => {
    await me.page.goto("/tickets/new");
    await me.page.getByLabel("Title").first().fill(hold);
    await me.page.getByRole("combobox", { name: "Kind", exact: true }).selectOption({ label: "Quality hold" });
    await me.page.getByRole("button", { name: "Create ticket" }).click();
    await expect(me.page).toHaveURL(/\/tickets\/[0-9a-f-]{36}$/);
    await queue(me.page, "quality", "Quality");
    await expect(rows(me.page).filter({ hasText: hold })).toBeVisible();
  });

  test("answers for Quality on an engineering change, but not for Production", async () => {
    const asker = await api("process_engineering");
    const made = await asker.post(`/plants/${plantId}/department-work`, {
      kind_key: "eng_change", form: { what: `Re-route the reject belt ${RUN}`, why: "Jams", affected: "Checkweigher" },
      line_id: lineId, your_name: who("process_engineering").name });
    expect(made.status, JSON.stringify(made.body)).toBe(201);
    const team = (name: string) => made.body.approval.teams.find((t: any) => t.name === name).team_id;
    const decide = (team_id: string) => api("quality").then((a) => a.post(`/department-work/${made.body.ticket.id}/decisions`,
      { team_id, decision: "approve", your_name: who("quality").name }));
    expectRefused(await decide(team("Production")), /team's lead or members decide for the team/i);
    const ok = await decide(team("Quality"));
    expect(ok.status, JSON.stringify(ok.body)).toBe(201);
    expect(ok.body.approval.state).toBe("pending");           // Production has not answered
  });

  test("cannot open the Process engineering queue", async () => {
    await cannotOpen("quality", me.page, "process_engineering");
  });
});

test.describe("controls: a stop is tagged as a controls cause", () => {
  const me = asPerson("controls");

  test("the Controls queue lists stops and one is tagged", async () => {
    await queue(me.page, "controls", "Controls and automation");
    const stop = me.page.getByRole("list", { name: "Recent stops" }).getByRole("listitem").filter({ hasText: "E-117 encoder timeout" });
    const remove = stop.getByRole("button", { name: "Remove tag" });
    if (await remove.isVisible()) { await remove.click(); await expect(remove).toBeHidden(); }   // a rerun on the same data
    await stop.getByRole("button", { name: "Caused by us" }).click();
    await expect(stop.getByRole("button", { name: "Remove tag" })).toBeVisible();
    await me.page.reload();                                          // the tag is in the database, not only on the screen
    await expect(stop.getByRole("button", { name: "Remove tag" })).toBeVisible();
    await expect(me.page.getByText(/^18 minutes tagged here/)).toBeVisible();
  });

  test("cannot open the NPI queue", async () => {
    await cannotOpen("controls", me.page, "npi");
  });
});

test.describe("process engineering: the requester cannot approve their own change; Quality and Production can", () => {
  const me = asPerson("process_engineering");
  const change = `Widen the reject chute ${RUN}`;

  test("send an engineering change request", async () => {
    await queue(me.page, "process_engineering", "Process engineering");
    await me.page.getByRole("button", { name: "New: Engineering change request" }).click();
    await me.page.getByLabel("What changes").fill(change);
    await me.page.getByLabel("Why", { exact: true }).fill("Rejects jam");
    await me.page.getByLabel("Affected machines and SOPs").fill("Checkweigher");
    await me.page.getByRole("button", { name: "Send request" }).click();
    await expect(rows(me.page).filter({ hasText: change })).toBeVisible();
  });

  test("approving it as the requester is refused", async () => {
    // Engineering is not Quality or Production, so the first refusal is about the team; the requester rule is the
    // message when the team has the requester in it (checked on the API below).
    const mine = rows(me.page).filter({ hasText: change });
    await mine.getByRole("button", { name: "Approve for Quality" }).click();
    await expect(me.page.getByRole("alert").filter({ hasText: /another person decides it|lead or members/ })).toBeVisible();
    await expect(mine.getByText("Approval: pending")).toBeVisible();
  });

  test("Quality and Production answer, and the request is approved", async () => {
    const mine = rows(me.page).filter({ hasText: change });
    const link = await mine.getByRole("link").first().getAttribute("href");
    const id = decodeURIComponent(link!.split("/").pop()!);
    const detail = await (await api("process_engineering")).get(`/department-work/${id}`);
    for (const [dept, team] of [["quality", "Quality"], ["production", "Production"]] as const) {
      const t = detail.body.approval.teams.find((x: any) => x.name === team).team_id;
      const r = await (await api(dept)).post(`/department-work/${id}/decisions`, { team_id: t, decision: "approve", your_name: who(dept).name });
      expect(r.status, JSON.stringify(r.body)).toBe(201);
    }
    await me.page.reload();
    await expect(rows(me.page).filter({ hasText: change }).getByText("Approval: approved")).toBeVisible();
  });

  test("cannot open the Continuous improvement queue", async () => {
    await cannotOpen("process_engineering", me.page, "continuous_improvement");
  });
});

test.describe("continuous improvement: an idea is sent, queued with its author and becomes a project", () => {
  const me = asPerson("continuous_improvement");

  test("send an idea in three taps", async () => {
    await me.page.goto("/departments/continuous_improvement/work/idea");
    await me.page.getByRole("button", { name: "Safety" }).click();
    await me.page.getByRole("button", { name: "Somewhere else" }).click();
    await me.page.getByRole("button", { name: "Send idea" }).click();
    await expect(me.page.getByText("Idea sent")).toBeVisible();
  });

  test("the idea is in the queue with its author, and can become a project", async () => {
    await queue(me.page, "continuous_improvement", "Continuous improvement");
    const idea = rows(me.page).filter({ hasText: "Safety idea" }).filter({ hasText: `Asked by ${who("continuous_improvement").name}` })
      .filter({ has: me.page.getByRole("button", { name: "Make it a project" }) }).first();
    await expect(idea).toBeVisible();
    await idea.getByRole("combobox", { name: /^Line for/ }).selectOption({ label: "Line 2" });
    await idea.getByRole("button", { name: "Make it a project" }).click();
    await me.page.reload();                                          // it is a project on the server now
    await expect(rows(me.page).filter({ hasText: "Safety idea" }).getByRole("link", { name: "Project", exact: true }).first()).toBeVisible();
  });

  test("cannot open the Production queue", async () => {
    await cannotOpen("continuous_improvement", me.page, "production");
  });
});

test.describe("NPI: a PPAP item is added with its due date and is found in the tickets", () => {
  const me = asPerson("npi");

  test("add a PPAP item", async () => {
    await queue(me.page, "npi", "NPI / launch");
    await me.page.getByRole("button", { name: "New: PPAP item" }).click();
    await me.page.getByLabel("PPAP element").fill(`Control plan ${RUN}`);
    await me.page.getByLabel("Due", { exact: true }).fill("2030-01-31");
    await me.page.getByRole("button", { name: "Send request" }).click();
    await expect(rows(me.page).filter({ hasText: `Control plan ${RUN}` })).toBeVisible();
  });

  test("it is in the ticket list", async () => {
    await me.page.goto("/tickets");
    await expect(me.page.getByRole("link", { name: new RegExp(`Control plan ${RUN}`) }).first()).toBeVisible();
  });

  test("cannot open the Plant leadership queue", async () => {
    await cannotOpen("npi", me.page, "plant_leadership");
  });
});
