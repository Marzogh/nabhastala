/* Run with TARGET pointing to the served almanac root. */
const assert = require("node:assert/strict");
const { gunzipSync } = require("node:zlib");
const { chromium } = require("playwright");

const root = process.env.TARGET || "http://127.0.0.1:8767/nabhastala/";
const edition = new URL("sites/se-qld/2027/", root);
const index = new URL("data/planetary-nights-index.json.gz", edition).href;

(async () => {
  const browser = await chromium.launch(
    process.env.CHROMIUM ? { executablePath: process.env.CHROMIUM } : {},
  );
  try {
    const page = await browser.newPage();
    const errors = [];
    page.on("pageerror", (error) => errors.push(error.message));
    const response = await page.request.get(index);
    assert.equal(response.status(), 200);
    const bytes = await response.body();
    const valid = JSON.parse(bytes[0] === 0x1f ? gunzipSync(bytes) : bytes);
    const criteria = { ...valid.criteria };
    delete criteria.sun_limit_deg;
    const failures = [
      { json: { ...valid, criteria } },
      { json: { ...valid, summaries: valid.summaries.slice(1) } },
      { status: 503 },
    ];
    let requests = 0;
    let navigations = 0;
    page.on("framenavigated", (frame) => {
      if (frame === page.mainFrame()) navigations++;
    });
    await page.route(index, (route) => {
      const failure = failures[requests++];
      return failure ? route.fulfill(failure) : route.continue();
    });
    await page.goto(new URL("planetary-observing/index.html", edition).href);
    const retry = page.getByRole("button", { name: "Retry" });
    for (const [i, cause] of ["missing solar limit", "missing planet row", "HTTP 503"].entries()) {
      await retry.waitFor({ timeout: 5000 });
      assert.equal(requests, i + 1, cause);
      assert.equal(await page.locator("#visibility").isVisible(), false);
      console.log("[Retry]", cause);
      await retry.click();
    }
    await page.locator("#visibility").waitFor({ timeout: 5000 });
    await page.locator("#planetFacts dd").first().waitFor();
    assert.equal(await retry.isVisible(), false);
    assert.equal(requests, failures.length + 1);
    assert.equal(navigations, 1);
    assert.deepEqual(errors, []);
    console.log("[Retry] Recovered with the corrected index without a page reload");
  } finally {
    await browser.close();
  }
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
