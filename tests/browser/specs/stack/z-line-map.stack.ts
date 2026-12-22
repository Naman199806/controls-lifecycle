import { expect, test } from "@playwright/test";
import { readFileSync } from "node:fs";
import path from "node:path";
import { HAS_3D, NO_3D, open3d } from "../../fixtures/line-3d";
import { api, as, plantAndLines, type Api } from "./people";

/**
 * Brief 315: the line map proved on the real stack. A new line with the sample plant's five machines, the SAMPLE DXF
 * floor plan imported and published through the API, then the built web app draws it in 2D (and 3D once brief 312 is
 * in) and the machine card shows each role its own sections. The operator's trimming is in tests/e2e/test_from_zero.py:
 * the seeded stack has no operator. Named z- so the added line does not change what the other stack specs count.
 */
const API = process.env.STACK_API_URL ?? "http://127.0.0.1:8166";
const PLAN = process.env.STACK_FLOOR_PLAN ?? "";
const MACHINES = ["Filler", "Capper", "Labeler", "Palletizer robot", "Case packer robot"];

test.describe.configure({ mode: "serial" });

let lineId = "";

async function preview(a: Api): Promise<any> {
  const form = new FormData();
  form.append("file", new Blob([readFileSync(PLAN)]), path.basename(PLAN));
  const token = (a as unknown as { token: string }).token;
  const res = await fetch(`${API}/lines/${lineId}/layout-import/preview`, { method: "POST", headers: { Authorization: `Bearer ${token}` }, body: form });
  expect(res.status).toBe(200);
  return res.json();
}

test("the sample DXF is imported and published", async () => {
  const owner = await api("owner");
  const { plantId } = await plantAndLines(owner);
  const line = await owner.post(`/plants/${plantId}/lines`, { name: "Sample juice line (line map)" });
  expect(line.status, JSON.stringify(line.body)).toBeLessThan(300);
  lineId = line.body.id;
  for (const name of MACHINES) expect((await owner.post(`/lines/${lineId}/machines`, { name })).status).toBeLessThan(300);

  const out = await preview(owner);
  expect(out.machines_unmatched).toEqual([]);
  const confirmed = await owner.post(`/lines/${lineId}/layout-import/confirm`, {
    width_mm: out.width_mm, height_mm: out.height_mm,
    items: out.items.filter((i: any) => i.suggested).map((i: any) => ({ kind: i.kind, machine_id: i.machine_id, label: i.name, footprint_mm: i.footprint_mm })),
  });
  expect(confirmed.status, JSON.stringify(confirmed.body)).toBe(200);
  const saved = await owner.put(`/lines/${lineId}/layout/draft`, confirmed.body.drawing);
  expect(saved.status, JSON.stringify(saved.body)).toBe(200);
  expect((await owner.post(`/lines/${lineId}/layout/versions/${saved.body.layout.version}/publish`)).status).toBe(200);
});

const ROLES = [
  { who: "owner", sees: ["Identity", "Live", "Maintenance", "Critical spares", "Process against spec", "OEE, last 7 days"], never: [] },
  { who: "maintenance", sees: ["Identity", "Live", "Maintenance", "Critical spares"], never: ["Process against spec", "OEE, last 7 days"] },
] as const;

for (const role of ROLES) {
  test(`2D: the map draws the five machines and the card fits the ${role.who}`, async ({ browser }) => {
    const { context, page } = await as(browser, role.who);
    try {
      await page.goto(`/lines/${lineId}/map`);
      const map = page.locator("[data-line-map]");
      await expect(map.locator("[data-machine]")).toHaveCount(MACHINES.length);
      await expect(map.locator('[data-kind="conveyor"]')).toHaveCount(4);
      await expect(page.getByText("Sample data", { exact: true })).toHaveCount(0); // the offline build's badge is absent
      await map.getByRole("button", { name: "Machine card: Filler", exact: true }).focus();
      await page.keyboard.press("Enter");
      const card = page.locator("[data-machine-card]");
      for (const title of role.sees) await expect(card.getByRole("region", { name: title, exact: true })).toBeVisible();
      await expect(card.getByText("Loading OEE trend and losses")).toHaveCount(0);
      for (const title of role.never) await expect(card.getByRole("region", { name: title, exact: true })).toHaveCount(0);
    } finally {
      await context.close();
    }
  });
}

test("3D: the published layout is raised with all five machines", async ({ browser }) => {
  test.skip(!HAS_3D, NO_3D);
  const { context, page } = await as(browser, "owner");
  try {
    await open3d(page, `/lines/${lineId}/3d`);
    await expect(page.locator("[data-line-3d] canvas")).toBeVisible();
    await expect(page.locator("[data-line-3d] [data-machine]")).toHaveCount(MACHINES.length);
  } finally {
    await context.close();
  }
});
