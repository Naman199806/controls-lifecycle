/**
 * What each target shows on screen for the demo walk-through. All values are synthetic.
 * - mock:  apps/web offline seed (features/plants/mock-db.ts + lib/mock.ts)
 * - stack: scripts/seed_demo.py (demo/controllers/filler_line3.L5X + demo/storeroom.csv)
 */
export interface DemoData {
  plant: string;
  line: string;
  machine: string;
  /** Device whose shelf spare has the wrong series. */
  seriesMismatchDevice: string;
  /** A device with no spare at all. Also the device whose page we open (exists in both targets). */
  noSpareDevice: string;
  deviceCatalog: string;
  /** Listed successors for deviceCatalog (ranked in the migration plan). */
  successors: string[];
}

export const MOCK: DemoData = {
  plant: "Akron Assembly",
  line: "Filler line 1",
  machine: "Filler PLC cell",
  seriesMismatchDevice: "DO_Slot3",
  noSpareDevice: "Local",
  deviceCatalog: "1756-L61",
  successors: ["1756-L83E", "1756-L81E"],
};

export const STACK: DemoData = {
  plant: "Demo Plant - Line 3 Bottling",
  line: "Line 3 - Filling",
  machine: "Filler PLC Cell",
  seriesMismatchDevice: "ENET_Filler",
  noSpareDevice: "Local",
  deviceCatalog: "1756-L61",
  successors: ["1756-L83E", "1756-L81E"],
};

export const demoData = (project: string): DemoData => (project === "stack" ? STACK : MOCK);

/** A 1x1 PNG: enough for the capture page's type and size checks. */
export const TINY_PNG = Buffer.from(
  "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==",
  "base64",
);

/** Fake API origin for the api-error project; Playwright fulfils every request to it. */
export const FAKE_API = "http://api.e2e.invalid";
