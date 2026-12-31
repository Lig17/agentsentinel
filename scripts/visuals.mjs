// Render diagrams and benchmark charts to PNG from submission/assets/visuals.html and stored results.
import { createRequire } from "node:module";
import { existsSync, readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
const root = fileURLToPath(new URL("..", import.meta.url));
const { chromium } = createRequire(`${root}frontend/package.json`)("playwright-core");
const browser = await chromium.launch({ channel: "chrome" });
const page = await browser.newPage({ viewport: { width: 1500, height: 1000 } });
await page.goto(`file://${root}submission/assets/visuals.html`);
for (const id of ["thumbnail", "architecture", "authorization", "threat-model"]) await page.locator(`#${id}`).screenshot({ path: `${root}submission/assets/${id}.png` });
for (const [track, title] of [["live", "Live model results"], ["live-qwen2.5-3b", "Second live model results"], ["holdout", "Worst-case scripted model, held-out set"]]) {
  const file = `${root}benchmarks/results/${track}_summary.json`;
  if (!existsSync(file)) { console.log("no results for", track); continue; }
  await page.evaluate(([d, t]) => window.draw(d, t), [JSON.parse(readFileSync(file)), title]);
  await page.locator("#benchmark").screenshot({ path: `${root}submission/assets/benchmark-${track}.png` });
}
await browser.close();
