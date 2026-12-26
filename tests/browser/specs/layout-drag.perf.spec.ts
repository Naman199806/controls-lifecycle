import { expect, test, type Page } from "@playwright/test";

/**
 * Briefs 350 and 351: dragging on a floor of 60 machines and 200 other items, with belts re-routing, holds 30 frames a second with the processor slowed
 * four times. Run alone (`--project=perf --workers=1`). Sample data, invented here.
 */
function crowded() {
  const rect = (x: number, y: number, w: number, d: number) => [[x, y], [x + w, y], [x + w, y + d], [x, y + d]];
  const id = (n: number) => `5a3b1e00-0000-4000-8000-${String(n).padStart(12, "0")}`;
  const make = (n: number, kind: string, label: string, footprint: number[][], z: number) =>
    ({ id: id(n), kind, label, footprint, z, machine_id: kind === "machine" ? id(1000 + n) : null, height_mm: 0, rotation_deg: 0 });
  const machines = Array.from({ length: 60 }, (_, i) => make(i + 1, "machine", `Sample machine ${i + 1}`, rect(2000 + (i % 15) * 3800, 3000 + Math.floor(i / 15) * 5000, 2000, 2000), 2));
  const kinds = ["wall", "conveyor", "zone", "label"];
  const others = Array.from({ length: 200 }, (_, i) => {
    const kind = kinds[i % 4];
    return make(101 + i, kind, `${kind} ${i + 1}`, rect(1000 + (i % 25) * 2300, 500 + Math.floor(i / 25) * 2700, 1500, 500), kind === "zone" ? -10 : 1);
  });
  // Brief 351: most links are belts, so dragging a machine re-routes the ones at it on every step.
  const conveyors = others.filter((o) => o.kind === "conveyor");
  const links = machines.slice(1).map((m, i) => ({
    id: id(2000 + i), from_item: machines[i].id, to_item: m.id, kind: "product", buffer_units: null, path: [],
    belt: conveyors[i] ? { item_id: conveyors[i].id, width_mm: 500, corners: [] } : null,
  }));
  return { units: "mm", width_mm: 60_000, depth_mm: 24_000, origin_x_mm: 0, origin_y_mm: 0, rotation_deg: 0, background: null, note: "Sample data", items: [...machines, ...others], links };
}

/** Move the held pointer to and fro for a few seconds while the page records the time between its frames. */
async function frames(page: Page, from: { x: number; y: number }) {
  await page.mouse.move(from.x, from.y);
  await page.mouse.down();
  await page.mouse.move(from.x + 20, from.y + 10);
  await page.evaluate(() => {
    const w = window as unknown as { gaps: number[]; on: boolean };
    w.gaps = [];
    w.on = true;
    let last = performance.now();
    const tick = (now: number) => { w.gaps.push(now - last); last = now; if (w.on) requestAnimationFrame(tick); };
    requestAnimationFrame(tick);
  });
  for (let i = 0; i < 90; i++) await page.mouse.move(from.x + 20 + Math.sin(i / 8) * 90, from.y + 10 + Math.cos(i / 8) * 50);
  const gaps = await page.evaluate(() => { const w = window as unknown as { gaps: number[]; on: boolean }; w.on = false; return w.gaps.slice(1); });
  await page.mouse.up();
  const sorted = [...gaps].sort((a, b) => a - b);
  return { frames: gaps.length, mean: gaps.reduce((a, b) => a + b, 0) / gaps.length, median: sorted[Math.floor(gaps.length / 2)], p95: sorted[Math.floor(gaps.length * 0.95)] };
}

// Brief 353: and the same with the draft drawn in 3D beside the floor.
for (const in3d of [false, true]) test(`60 machines and 200 other items drag at 30 frames a second, processor slowed four times${in3d ? ", with 3D open" : ""}`, async ({ page }) => {
  test.setTimeout(180_000);
  await page.addInitScript((drawing) => {
    const at = "2026-01-05T06:00:00Z";
    sessionStorage.setItem("cl.mock-layout.line-a1", JSON.stringify([{ version: 1, status: "published", drawing, restored_from: null, at, publishedAt: at, order: 1 }]));
  }, crowded());
  await page.goto("/lines/line-a1/layout-editor");
  const canvas = page.getByTestId("layout-canvas");
  await expect(canvas.locator("[data-item]")).toHaveCount(260);
  if (in3d) {
    await page.getByRole("button", { name: "See in 3D" }).click();
    await expect(page.locator("[data-built]")).not.toHaveAttribute("data-built", "0", { timeout: 60_000 });
  }
  // Machine 8 has a belt on each side, in the middle of the floor's first row.
  const first = canvas.locator('[data-item="Sample machine 8"] polygon').last();
  const cdp = await page.context().newCDPSession(page);
  await cdp.send("Emulation.setCPUThrottlingRate", { rate: 4 });

  const middle = async () => { const b = (await first.boundingBox())!; return { x: b.x + b.width / 2, y: b.y + b.height / 2 }; };
  const one = await frames(page, await middle());
  await page.keyboard.press("Control+a");
  await expect(page.getByRole("toolbar", { name: "Picked: 260 items" })).toBeVisible();
  // The bar floats beside what is picked; Shift moves it out of the way of the press.
  await page.keyboard.down("Shift");
  const at = await middle();
  await page.keyboard.up("Shift");
  const all = await frames(page, at);

  for (const [name, f] of [["one machine", one], ["all 260", all]] as const) {
    const line = `drag ${name}: ${f.frames} frames, mean ${f.mean.toFixed(1)} ms, median ${f.median.toFixed(1)} ms, p95 ${f.p95.toFixed(1)} ms`;
    console.log(line);
    test.info().annotations.push({ type: "frame times", description: line });
    expect(f.mean, line).toBeLessThanOrEqual(1000 / 30);
    expect(f.median, line).toBeLessThanOrEqual(1000 / 30);
  }
});
