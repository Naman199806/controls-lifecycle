/**
 * PartChip audit (brief 108): every page that shows a part number shows it as a PartChip, with its stock.
 *
 * Walks every .tsx under app/, features/ and components/ and finds each <CatalogNo>. A <CatalogNo> is allowed only
 * where the EXEMPT list below names the file, with how many and why (a machine model, an AI reading not yet
 * confirmed, a printed report). Anything else fails: render the part with <PartChip catalog={...} />.
 * The pages the brief names must use PartChip.
 */
import { test } from "node:test";
import assert from "node:assert/strict";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative, sep } from "node:path";

const WEB = join(import.meta.dirname, "..", "..");

/** file -> [how many <CatalogNo> it may keep, why it is not a stocked part]. */
const EXEMPT: Record<string, [number, string]> = {
  "app/design/page.tsx": [4, "The design gallery shows the CatalogNo primitive itself"],
  "features/parts/part-availability.tsx": [1, "The availability card's own title: the card is the stock view"],
  "features/assets/import-view.tsx": [2, "Machine models from an asset register, not stocked parts"],
  "features/assets/review-lists.tsx": [1, "Machine model proposed by an import, waiting for review"],
  "features/installed-base/equipment-section.tsx": [1, "Equipment models (machines), not stocked parts"],
  "features/plants/machine-table.tsx": [1, "Machine model, not a stocked part"],
  "features/robots/robot-section.tsx": [1, "Robot arm model, not a stocked part"],
  "features/capture/capture-view.tsx": [3, "A nameplate photo being read: not a confirmed part yet"],
  "features/review/review-view.tsx": [5, "AI and import proposals waiting for review: not confirmed parts"],
  "features/voice/reply-card.tsx": [1, "A catalog number heard by speech recognition, echoed back for the person to confirm"],
  "features/walkdown/device-card.tsx": [2, "Last seen in the cabinet and read from a photo: observations, not records"],
  "features/walkdown/machine-walkdown.tsx": [1, "What the walkdown saw in the cabinet: an observation"],
  "features/walkdown/seen-in-walkdown.tsx": [1, "What the walkdown saw in the cabinet: an observation"],
  "features/fault-trace/rung-view.tsx": [1, "Screen-reader text inside a rung of PLC logic; the module list shows the PartChip"],
  "features/reports/report-view.tsx": [3, "A dated report: it shows the facts as of its date, not live stock"],
};

/** The screens brief 108 names: each must render its parts as PartChips. */
const SURFACES = [
  "features/selection/selection-view.tsx",          // find a part / selection
  "features/incidents/side-panels.tsx",             // incidents: parts used
  "features/troubleshoot/troubleshoot-view.tsx",    // troubleshoot
  "features/retrofit/retrofit-view.tsx",            // BOM
  "features/sourcing/comparison.tsx",               // sourcing
  "features/roadmap/package-list.tsx",              // roadmap
  "app/machines/[id]/parts/page.tsx",               // machine Parts tab
  "features/spares/spares-view.tsx",
  "features/manuals/manuals-view.tsx",
  "features/sops/sop-view.tsx",
];

function walk(dir: string, out: string[] = []): string[] {
  for (const name of readdirSync(dir)) {
    if (name === "node_modules" || name.startsWith(".")) continue;
    const p = join(dir, name);
    if (statSync(p).isDirectory()) walk(p, out);
    else if (p.endsWith(".tsx")) out.push(p);
  }
  return out;
}

const rel = (p: string) => relative(WEB, p).split(sep).join("/");
const files = ["app", "features", "components"].flatMap((d) => walk(join(WEB, d)))
  .filter((p) => !rel(p).startsWith("components/ui/") && !rel(p).startsWith("components/parts/"));

test("every part number on a page is a PartChip", () => {
  const bad: string[] = [];
  for (const p of files) {
    const n = (readFileSync(p, "utf8").match(/<CatalogNo\b/g) ?? []).length;
    const allowed = EXEMPT[rel(p)]?.[0] ?? 0;
    if (n > allowed) bad.push(`${rel(p)}: ${n} <CatalogNo> (allowed ${allowed}). Use <PartChip catalog={...} />.`);
  }
  assert.deepEqual(bad, []);
});

test("the exempt list stays honest", () => {
  for (const [f, [n, why]] of Object.entries(EXEMPT)) {
    const found = files.find((p) => rel(p) === f);
    assert.ok(found, `${f} is exempt but does not exist`);
    const have = (readFileSync(found, "utf8").match(/<CatalogNo\b/g) ?? []).length;
    assert.equal(have, n, `${f}: exempt count ${n}, found ${have}; update the list`);
    assert.ok(why.length > 10, `${f}: say why it is exempt`);
  }
});

test("the screens the brief names show parts as PartChips", () => {
  for (const f of SURFACES) {
    const src = readFileSync(join(WEB, f), "utf8");
    assert.match(src, /<PartChip\b/, `${f} must render its parts with <PartChip>`);
  }
});

test("PartChip comes from components/parts and reads the batched availability hook", () => {
  const chip = readFileSync(join(WEB, "components", "parts", "part-chip.tsx"), "utf8");
  assert.match(chip, /usePartAvailability/);
  assert.doesNotMatch(chip, /\bfetch\(|api\.(get|post)/, "PartChip must not call the API itself (one batched call per page)");
  assert.doesNotMatch(chip.toLowerCase(), /compatible|safe to install/);
});
