import { chromium } from "@playwright/test";
const b = await chromium.launch();
for (const w of [390, 768, 1024, 1280, 1440]) {
  const p = await b.newPage({ viewport: { width: w, height: 900 } });
  for (const u of ["/settings/team", "/settings", "/"]) {
    await p.goto("http://localhost:3330" + u, { waitUntil: "networkidle" });
    await p.waitForTimeout(800);
    const over = await p.evaluate(() => document.documentElement.scrollWidth - innerWidth);
    console.log(w, u, over > 0 ? `OVERFLOW ${over}px` : "ok");
  }
  await p.close();
}
await b.close();
