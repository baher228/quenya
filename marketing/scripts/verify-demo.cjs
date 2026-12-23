// Run against a local Vite build with Playwright installed on the test runner.
// PORT=4174 BROWSER_PATH=/path/to/chromium node scripts/verify-demo.cjs
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const site = 'http://127.0.0.1:' + (process.env.PORT || 4174);

async function verifyDeck(page) {
  await page.route("**/api/featured-outfits", route => route.fulfill({ json: { looks: [] } }));
  await page.goto(site);
  await page.waitForFunction(() => !document.querySelector(".is-dealing"));
  const report = await page.evaluate(async () => {
    const top = () => document.querySelector(".deck-card--top img").src;
    const first = top();
    const seen = new Set();
    for (let i = 0; i < 36; i++) {
      seen.add(top());
      document.querySelector(i % 3 ? ".action-keep" : ".action-pass").click();
      await Promise.resolve();
    }
    return [first === top(), seen.size, document.querySelectorAll(".saved-row button").length, scrollY];
  });
  assert.deepEqual(report, [true, 12, 8, 0]);
  await page.locator(".saved-row button").first().press("Enter");
  assert.equal(await page.locator(".saved-row button").count(), 7);
  assert.equal(await page.locator(".lookbook article").count(), 6);
  assert.equal(await page.locator(".lookbook img").count(), 24);
  await page.locator(".lookbook summary").first().press("Enter");
  assert(await page.locator(".lookbook details[open] p").first().isVisible());
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  console.log("Three deck cycles, no scrolling, removal and six fixed looks passed.");
}

async function verifyTouch(browser) {
  const page = await browser.newPage({ hasTouch: true, isMobile: true, viewport: { width: 390, height: 844 } });
  await page.route("https://**", route => route.abort());
  await page.goto(site);
  const card = page.locator(".deck-card--top");
  await page.waitForFunction(() => getComputedStyle(document.querySelector(".deck-card--top")).animationName.includes("swipe-hint"));
  await page.waitForFunction(() => !document.querySelector(".is-dealing"));
  const box = await card.boundingBox();
  const x = box.x + box.width / 2;
  const y = box.y + box.height / 2;
  const session = await page.context().newCDPSession(page);
  const touch = (type, offset) => session.send("Input.dispatchTouchEvent", {
    type, touchPoints: offset === undefined ? [] : [{ x: x + offset, y }]
  });
  await touch("touchStart", 0);
  await touch("touchMove", 130);
  await touch("touchCancel");
  await page.waitForFunction(() => !document.querySelector(".is-springing"));
  assert.equal(await page.locator(".saved-row").count(), 0);
  await touch("touchStart", 0);
  await touch("touchMove", 130);
  await touch("touchEnd");
  await page.waitForSelector(".saved-row");
  const second = await card.locator("img").getAttribute("src");
  await touch("touchStart", 0);
  await touch("touchMove", -130);
  await touch("touchEnd");
  await page.waitForFunction(src => document.querySelector(".deck-card--top img").getAttribute("src") !== src, second);
  assert.equal(await page.locator(".saved-row button").count(), 1);
  await page.close();
  console.log("Touch cancel, keep and pass with normal motion passed.");
}

async function verifySignup(page) {
  let status = 422;
  await page.route("**/api/waitlist", route => status === 0 ? route.abort() : route.fulfill({
    status, json: status === 200 ? {ok: true} : {detail: [{loc: ["body","email"]}]}
  }));
  await page.fill("#wl-email", "tester@example.com");
  await page.click(".optional-fields summary");
  await page.check(".device-chip:first-child input");
  await page.click(".signup-submit");
  assert(await page.locator("[name=consent]:invalid").count());
  await page.check("[name=consent]");
  for (const [code, text] of [[422, "email address"], [429, "minute"], [0, "connection"]]) {
    status = code;
    await page.click(".signup-submit");
    await page.getByRole("alert").filter({ hasText: text }).waitFor();
    if (code === 422) await page.waitForSelector("#wl-email[aria-invalid=true]:focus");
  }
  status = 200;
  await page.click(".signup-submit");
  await page.click(".signup-link");
  await page.waitForSelector("#wl-email:focus");
  assert.equal(await page.locator(".device-chip input:checked, [name=consent]:checked").count(), 0);
  await page.click("footer a[href='/privacy/']");
  await page.waitForSelector(".legal");
  await page.click("footer a[href='/#outfits']");
  await page.waitForSelector("#outfits");
  assert.equal(new URL(page.url()).hash, "#outfits");
  console.log("Validation, retries, signup reset and privacy navigation passed.");
}

async function verifyRecovery(browser, src) {
  const page = await browser.newPage({ viewport: { width: 320, height: 667 } });
  await page.route(src, route => route.abort());
  await page.goto(site);
  await page.waitForSelector(".deck-card--top .photo-missing");
  await page.waitForFunction(() => !document.querySelector(".is-dealing"));
  const box = await page.locator(".action-keep").boundingBox();
  assert(box.y + box.height <= 667);
  await page.evaluate(() => {
    for (let i = 0; i < 5; i++) document.querySelector(".action-pass").click();
  });
  await page.waitForSelector(".deck-card--top:not(.is-flying) img");
  assert.equal(await page.locator(".saved-row").count(), 0);
  await page.close();
  console.log("Small screen, missing hero photo and rapid pass recovery passed.");
}

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.BROWSER_PATH });
  try {
    const page = await browser.newPage({ reducedMotion: "reduce", viewport: { width: 320, height: 667 } });
    page.setDefaultTimeout(5000);
    await page.route("https://**", route => route.abort());
    await verifyTouch(browser);
    await page.goto(site);
    await verifyRecovery(browser, await page.locator(".deck-card--top img").evaluate(i => i.src));
    await verifyDeck(page);

    await verifySignup(page);
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
