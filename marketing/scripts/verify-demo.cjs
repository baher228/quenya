// Run against a local Vite build with Playwright installed on the test runner.
// PORT=4174 BROWSER_PATH=/path/to/chromium node scripts/verify-demo.cjs
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const site = 'http://127.0.0.1:' + (process.env.PORT || 4174);

async function verifyDeck(page) {
  for (let mask = 0; mask < 32; ++mask) {
    await page.goto(site);
    await page.waitForSelector(".deck-card--top");
    await page.waitForFunction(() => !document.querySelector(".is-dealing"));
    const result = await page.evaluate(async bits => {
      const latest = () => document.querySelector(".deck-card--top img").src;
      const anchor = () => document.querySelector(".is-locked .outfit-image-current")?.src;
      let kept;
      const previews = [];
      for (let n = 0; n < 5; n++) {
        const keep = bits & (1 << n);
        if (keep) kept = latest();
        document.querySelector(keep ? ".action-keep" : ".action-pass").click();
        await Promise.resolve();
        previews.push(anchor());
      }
      return { kept, previews };
    }, mask);
    assert.deepEqual(result.previews, [undefined, undefined, undefined, undefined, result.kept]);
    if (!mask) {
      await page.click(".action-keep");
      await page.waitForSelector(".is-locked");
    }
  }
  console.log("All 32 opening swipe histories passed.");
}

async function verifyOutfits(page) {
  await page.goto(site);
  await page.waitForSelector(".deck-card--top");
  await page.locator(".deck-card--top").press("ArrowRight");
  await page.click(".saved-row button");
  await page.waitForSelector("#outfit-title:focus");
  assert.equal(await page.locator(".saved-row img").getAttribute("src"),
    await page.locator(".is-locked img").getAttribute("src"));
  await page.click('a[href="#hero-title"]');
  for (let i = 0; i < 5; i++) await page.locator(".deck-card--top").press("ArrowLeft");
  assert.equal(await page.locator("#outfit-title:focus").count(), 0);
  const styles = await page.locator(".outfit-style button").all();
  assert.equal(styles.length, 6);
  for (const style of styles.reverse()) {
    await style.click();
    for (const piece of await page.locator(".outfit-item").all()) {
      const [lock, swap] = await piece.locator("button").all();
      if (await swap.isEnabled()) await lock.press("Enter");
      assert(await swap.isDisabled());
      await lock.press("Enter");
      const before = await piece.locator("img").getAttribute("src");
      await swap.press("Enter");
      assert.notEqual(await piece.locator("img").getAttribute("src"), before);
      await piece.locator("img").evaluate(img => { img.loading = 'eager'; return img.decode(); });
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
    }
  }
  console.log("Saved preview, keyboard and 24 slot interactions passed.");
}

async function verifyCombinations(page) {
  // Visit the 16 choices in Gray code order so each step swaps just one piece.
  const count = await page.evaluate(async () => {
    const outfits = new Set();
    const images = () => [...document.querySelectorAll(".outfit-image-current")].map(img => img.src);
    let visited = 0;
    for (const style of document.querySelectorAll(".outfit-style button")) {
      style.click();
      await Promise.resolve();
      for (let choice = 0; choice < 16; choice++) {
        const pieces = images();
        if (new Set(pieces).size !== 4) throw Error("Missing or duplicate garment");
        outfits.add(pieces.join("|"));
        const controls = [...document.querySelectorAll(".outfit-controls")];
        for (let mask = 0; mask < 16; mask++) {
          controls.forEach(({ children: [lock, swap] }, slot) => {
            if (Boolean(mask & (1 << slot)) !== swap.disabled) lock.click();
          });
          await Promise.resolve();
          controls.forEach(({ children: [lock, swap] }, slot) => {
            const wanted = Boolean(mask & (1 << slot));
            if (swap.disabled !== wanted || lock.getAttribute("aria-pressed") !== String(wanted))
              throw Error("Inconsistent lock at slot " + slot);
            if (wanted) swap.click();
          });
          await Promise.resolve();
          if (images().some((src, i) => src !== pieces[i])) throw Error("Locked piece changed");
          visited++;
        }
        for (const pair of controls) pair.children[0].click();
        await Promise.resolve();
        if (choice < 15) {
          const next = choice + 1;
          const slot = Math.log2(next & -next);
          controls[slot].children[1].click();
          await Promise.resolve();
          if (images().some((src, i) => (src !== pieces[i]) !== (i === slot)))
            throw Error("Swap changed the wrong garment");
        }
      }
    }
    return [outfits.size, visited];
  });
  assert.deepEqual(count, [96, 1536]);
  console.log("96 distinct outfits and 1,536 garment and lock combinations passed.");
}

async function verifyTouch(browser) {
  const page = await browser.newPage({ hasTouch: true, isMobile: true, viewport: { width: 390, height: 844 } });
  await page.route("https://**", route => route.abort());
  await page.goto(site);
  const card = page.locator(".deck-card--top");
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
    await verifyOutfits(page);
    await verifyCombinations(page);
    await verifySignup(page);
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
