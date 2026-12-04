// Scripted demo recording (#98): break something, wait for Faultline, walk through the answer.
// npx -y playwright@1 install chromium && node scripts/demo-video/record.mjs
// Env: DEMO_URL (default http://localhost:5173), FAULT (default payment-latency), OUT (default ./video)
import { chromium } from "playwright";

const URL = process.env.DEMO_URL ?? "http://localhost:5173";
const FAULT = process.env.FAULT ?? "payment-latency";
const OUT = process.env.OUT ?? "video";
const pause = (ms) => new Promise((r) => setTimeout(r, ms));

const browser = await chromium.launch();
const context = await browser.newContext({
  viewport: { width: 1280, height: 720 },
  recordVideo: { dir: OUT, size: { width: 1280, height: 720 } },
});
const page = await context.newPage();

await page.goto(`${URL}/break`);
await pause(2500);
const card = page.locator(".fault-menu li", {
  has: page.getByText(new RegExp(FAULT.replace("-", ".*"), "i")),
});
await ((await card.count()) ? card : page.locator(".fault-menu li").first())
  .getByRole("button", { name: "Break it" })
  .click();
await page.getByText(/Broken now/).waitFor();
await pause(3000);

// Wait (up to 6 minutes) for Faultline to open an incident, then follow the link.
const link = page.locator(".active-fault a");
await link.waitFor({ timeout: 360_000 });
await pause(1500);
await link.click();

await page.getByRole("heading", { level: 1 }).waitFor();
await pause(3000);
for (const y of [400, 900, 1500]) {
  await page.mouse.wheel(0, y);
  await pause(2500);
}
// Wait for hypotheses, then open the first cited evidence.
const citation = page.locator(".hypothesis button.citation").first();
await citation.waitFor({ timeout: 300_000 }).catch(() => {});
if (await citation.count()) {
  await citation.scrollIntoViewIfNeeded();
  await pause(2000);
  await citation.click();
  await pause(3000);
}
await page.goto(`${URL}/costs`);
await pause(4000);

await context.close();
await browser.close();
console.log(`video written to ${OUT}/`);
