/**
 * The sample plant's story and its own tenant (brief 286). Synthetic. `demo/sample_plant.json` is the seed side of the
 * same facts; features/demo/sample-plant.test.ts checks they agree. The demo tenant is not a customer's: with a real
 * API the tour never resets or writes anything, and "Reset demo" only clears this browser's offline sample.
 */
export const SAMPLE_LABEL = "Sample plant";

/** Same id as scripts/seed_demo.py DEMO_TENANT_ID (uuid5 of "demo-tenant"). */
export const DEMO_TENANT = { id: "1f511451-7f9f-5c24-8644-8174134282ac", name: "Lakeside Bottling (sample data)" } as const;

export const DEMO_STORY = {
  lines: [
    { id: "line-a1", name: "Filler line 1", jams: "Cap press" },
    { id: "line-a2", name: "Packaging line 2", jams: null },
  ],
  beats: [
    { id: "jam", text: "Filler line 1 jams on the cap press." },
    { id: "voice-fix", text: "The fix from last time was captured by voice." },
    { id: "minutes-back", text: "Minutes come back over three weeks." },
    { id: "weekly-review", text: "The weekly review closes it." },
  ],
  weeksOfRecovery: 3,
} as const;
