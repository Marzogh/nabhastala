const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { chromium } = require("playwright");

const target = new URL(
  process.env.TARGET || "http://127.0.0.1:8769/galactic-centre-review/",
);
const shots = process.env.SCREENSHOTS;
const sites = ["se-qld", "southern-tasmania", "malabar-coast"];
const raw = process.env.OUTPUT_LAYOUT === "1";
const base = (site) =>
  new URL(
    raw ? site.replaceAll("-", "_") + "/2027/" : "sites/" + site + "/2027/",
    target,
  );
const route = (site, date) =>
  new URL("galactic-centre/" + (date ? "?date=" + date : ""), base(site));
const dialog = "Sources and methods";

async function open(page, site, date) {
  await page.goto(route(site, date).href);
  await page.locator("#gcAlt").filter({ hasText: /°/ }).waitFor();
  await page.waitForFunction(() =>
    [...document.querySelectorAll("#orientation canvas")].some((c) =>
      c.width > 300 || !c.hidden
    )
  );
}

async function screenshot(page, name) {
  if (!shots) return;
  fs.mkdirSync(shots, { recursive: true });
  await page.evaluate(() => scrollTo({ top: 0, behavior: "instant" }));
  await page.screenshot({
    path: path.join(shots, name + ".png"),
    fullPage: true,
  });
}

const element = (page, id) => page.locator("#" + id);
const text = (page, id, value) =>
  element(page, id).filter({ hasText: value }).waitFor();
const thumb = (page, index) => page.locator("#orientation a").nth(index);
const pixels = (card) =>
  card.locator("canvas").evaluate((canvas) => canvas.toDataURL());
const canvasHash = (page, id) =>
  element(page, id).evaluate((canvas) => canvas.toDataURL());

async function chooseDate(page, date) {
  await element(page, "date").fill(date);
  await element(page, "date").dispatchEvent("change");
  await element(page, "gcAlt").filter({ hasText: /°/ }).waitFor();
  assert.equal(await element(page, "date").inputValue(), date);
}

async function checkDarknessFallback(page, site) {
  await open(page, site, "2027-01-01");
  await text(
    page,
    "windows",
    "No suitable Galactic Centre viewing window tonight.",
  );
  assert.match(
    await thumb(page, 0).innerText(),
    /Astronomical darkness begins/,
  );
  assert.match(await thumb(page, 2).innerText(), /Astronomical darkness ends/);
  const times = await page.evaluate(async () => {
    const response = await fetch("nights-2027-01.json.gz");
    const bytes = new Uint8Array(await response.arrayBuffer());
    const stream = new Blob([bytes]).stream();
    const nights = await new Response(
      bytes[0] === 31
        ? stream.pipeThrough(new DecompressionStream("gzip"))
        : stream,
    ).json();
    return nights["2027-01-01"].solar[0];
  });
  for (const [i, index] of [[0, 0], [1, 2]]) {
    const shown = await thumb(page, index).locator("time").getAttribute(
      "datetime",
    );
    assert.equal(Date.parse(shown), times[i]);
    assert.match(await thumb(page, index).getAttribute("href"), /[?&]offset=/);
  }
  const live = page.getByRole("link", { name: /View live sky chart/ }).first();
  assert.match(await live.getAttribute("href"), /\?now=1$/);
}

(async () => {
  const browser = await chromium.launch(process.env.CHROMIUM
    ? { executablePath: process.env.CHROMIUM } : {});
  try {
    const context = await browser.newContext({
      viewport: { width: 1370, height: 1000 },
      timezoneId: "America/New_York",
      reducedMotion: "reduce",
    });
    const page = await context.newPage(), errors = [], external = [];
    page.on("pageerror", (error) => errors.push(error.message));
    page.on("request", (request) => {
      if (new URL(request.url()).origin !== target.origin) {
        external.push(request.url());
      }
    });
    console.log("Checking validated no-window fallbacks for three locations.");
    for (const site of sites) await checkDarknessFallback(page, site);
    await screenshot(page, "malabar-no-window");

    console.log(
      "Checking desktop charts, controls, keyboard and shared sky rendering.",
    );
    await open(page, sites[0], "2027-06-08");
    await text(page, "windowHeading", "Best observing time");
    await screenshot(page, "desktop-light");
    assert.equal(await page.locator("#months tr").count(), 12);
    assert.equal(await page.locator(".key-ramp").count(), 1);
    for (const mode of ["moon", "windows", "alt"]) {
      const button = page.locator(`[data-mode="${mode}"]`);
      await button.click();
      assert.equal(await button.getAttribute("aria-pressed"), "true");
    }

    const heat = element(page, "heat");
    await heat.scrollIntoViewIfNeeded();
    const plot = await heat.boundingBox();
    const x = plot.x + 46 + (158.5 / 365) * (plot.width - 58);
    const y = plot.y + 95;
    assert.deepEqual(await page.locator('input[type="range"]').evaluateAll(
      (sliders) => sliders.map((input) => input.id)
    ), ["minAlt", "maxIllumination", "minDuration", "time"]);
    await page.mouse.move(x, y);
    await text(page, "annualPreview", /8 June 2027/);
    await page.mouse.down();
    await page.mouse.move(x + 92, y, { steps: 10 });
    await text(page, "annualPreview", /July 2027/);
    assert.equal(await element(page, "date").inputValue(), "2027-06-08");
    await page.mouse.up();
    assert.notEqual(await element(page, "date").inputValue(), "2027-06-08");
    await element(page, "annualPreview").waitFor({ state: "hidden" });
    await chooseDate(page, "2027-06-08");

    await element(page, "zoomIn").click();
    const previousRange = await element(page, "zoomLabel").innerText();
    assert.doesNotMatch(previousRange, /Full year/);
    const backgroundX = plot.x + plot.width * .70;
    await page.mouse.move(backgroundX, y);
    await page.mouse.down();
    await page.mouse.move(backgroundX + 100, y, { steps: 10 });
    await page.mouse.up();
    assert.notEqual(await element(page, "zoomLabel").innerText(), previousRange);
    assert.equal(await element(page, "date").inputValue(), "2027-06-08");
    await page.keyboard.down("Control");
    await page.mouse.wheel(0, -150);
    await page.keyboard.up("Control");
    await element(page, "zoomReset").click();
    await text(page, "zoomLabel", "Full year");
    await heat.scrollIntoViewIfNeeded();
    const scroll = await page.evaluate(() => scrollY);
    await element(page, "heat").click({ position: { x: 100, y: 112 } });
    assert.notEqual(await element(page, "date").inputValue(), "2027-06-08");
    assert.equal(await page.evaluate(() => scrollY), scroll);
    await element(page, "heat").press("ArrowRight");
    await element(page, "nightJump").click();
    assert.equal(new URL(page.url()).hash, "#nightSection");

    await chooseDate(page, "2027-06-08");
    const originalTime = await element(page, "selectedTime").innerText();
    const left = await pixels(thumb(page, 0)),
      right = await pixels(thumb(page, 2)),
      middle = await pixels(thumb(page, 1));
    const nightly = await element(page, "night").boundingBox();
    await element(page, "night").scrollIntoViewIfNeeded();
    const chart = await element(page, "night").boundingBox();
    await page.mouse.move(chart.x + 80, chart.y + 60);
    await element(page, "nightPreview").waitFor();
    await page.mouse.down();
    await page.mouse.move(chart.x + chart.width * .65, chart.y + 60, {
      steps: 25,
    });
    await page.mouse.up();
    assert.notEqual(
      await element(page, "selectedTime").innerText(),
      originalTime,
    );
    assert.equal(await pixels(thumb(page, 0)), left);
    assert.equal(await pixels(thumb(page, 2)), right);
    assert.notEqual(await pixels(thumb(page, 1)), middle);
    assert.ok(nightly.height > 0);
    const picked = await element(page, "skyLink").getAttribute("href");
    assert.equal(await thumb(page, 1).getAttribute("href"), picked);
    await element(page, "night").press("End");
    await page.waitForFunction(() => {
      const planner = new URL(location.href).searchParams;
      const sky = new URL(document.querySelector("#skyLink").href).searchParams;
      return sky.get("date") === "2027-06-09" &&
        Date.parse(planner.get("at")) ===
          Date.parse(
            sky.get("date") + "T" + sky.get("time") + sky.get("offset"),
          );
    });
    const selectedNight = page.url();
    const selectedQuery = new URL(selectedNight).searchParams;
    assert.equal(selectedQuery.get("date"), "2027-06-08");
    assert.equal(selectedQuery.get("at").slice(0, 10), "2027-06-08"); // Brisbane morning is still 8 June UTC.
    const selectedSky = await element(page, "skyLink").getAttribute("href");
    await page.reload();
    await page.waitForFunction(
      (expected) =>
        document.querySelector("#skyLink").getAttribute("href") === expected,
      selectedSky,
    );
    await element(page, "prev").click();
    await page.waitForURL((url) =>
      url.searchParams.get("date") === "2027-06-07"
    );
    const previousNight = page.url();
    await page.goBack();
    await page.waitForFunction(
      (expected) =>
        document.querySelector("#skyLink").getAttribute("href") === expected,
      selectedSky,
    );
    assert.equal(page.url(), selectedNight);
    await page.goForward();
    await text(page, "gcAlt", /°/);
    assert.equal(page.url(), previousNight);
    assert.equal(await element(page, "date").inputValue(), "2027-06-07");
    await element(page, "next").click();
    assert.equal(await element(page, "date").inputValue(), "2027-06-08");
    await page.locator(".monthtable .date-link").last().click();
    assert.notEqual(await element(page, "date").inputValue(), "2027-06-08");

    await open(page, sites[1], "2027-07-08");
    assert.equal(await page.locator("#windows .session").count(), 2);
    await chooseDate(page, "2027-04-03");
    const repeatedHourLinks = [];
    for (const [minute, offset] of [[630, "+11:00"], [690, "+10:00"]]) {
      await element(page, "time").evaluate((input, value) => {
        input.value = value;
        input.dispatchEvent(new Event("input", { bubbles: true }));
        input.dispatchEvent(new Event("change", { bubbles: true }));
      }, minute);
      await page.waitForFunction(
        (expected) =>
          new URL(document.querySelector("#skyLink").href).searchParams.get(
            "offset",
          ) === expected,
        offset,
      );
      const link = new URL(
        await element(page, "skyLink").getAttribute("href"),
        page.url(),
      );
      assert.equal(link.searchParams.get("time"), "02:30");
      assert.equal(link.searchParams.get("date"), "2027-04-04");
      repeatedHourLinks.push([page.url(), offset]);
    }
    assert.notEqual(repeatedHourLinks[0][0], repeatedHourLinks[1][0]);
    for (const [url, offset] of repeatedHourLinks) {
      await page.goto(url);
      await page.waitForFunction((expected) => {
        const link = document.querySelector("#skyLink");
        return link.hasAttribute("href") &&
          new URL(link.href).searchParams.get("offset") === expected;
      }, offset);
    }
    const invalid = route(sites[1], "2027-04-03");
    invalid.searchParams.set("at", "2027-04-25T16:30:00.000Z");
    await page.goto(invalid.href);
    await text(page, "gcAlt", /°/);
    assert.equal(await element(page, "date").inputValue(), "2027-04-03");

    console.log("Checking observing preferences, sources and print.");
    await open(page, sites[0], "2027-01-26");
    await text(page, "windowHeading", "Tonight’s conditions");
    await page.locator("details summary").click();
    await element(page, "lunarRule").selectOption("any");
    await page.waitForFunction(() =>
      document.querySelector("#dataStatus").hidden &&
      document.querySelector("#illuminationPreference").hidden
    );
    await text(page, "windowHeading", "Best observing time");
    await element(page, "reset").click();
    await text(page, "windowHeading", "Tonight’s conditions");
    assert.equal(await element(page, "lunarRule").inputValue(), "faint");
    await page.getByRole("link", { name: dialog }).click();
    await page.getByRole("dialog", { name: dialog }).waitFor();
    await page.keyboard.press("Escape");
    assert.equal(
      await page.getByRole("dialog", { name: dialog }).isVisible(),
      false,
    );
    await open(page, sites[0], "2027-06-08");
    const toggle = page.locator("[data-theme-toggle]");
    await toggle.click();
    await toggle.click();
    assert.equal(
      await page.evaluate(() => document.documentElement.dataset.theme),
      "dark",
    );
    await screenshot(page, "desktop-dark");
    await page.evaluate(() => {
      window.print = () => window.dispatchEvent(new Event("beforeprint"));
    });
    await element(page, "print").click();
    await page.emulateMedia({ media: "print" });
    assert.equal(await page.locator(".annual-zoom").isVisible(), false);
    assert.equal(
      await page.locator(".monthtable .date-link").first().isVisible(),
      true,
    );
    await page.waitForFunction(() =>
      getComputedStyle(document.querySelector(".gc-planner")).color ===
        "rgb(24, 24, 24)"
    );
    if (shots) {
      await page.pdf({
        path: path.join(shots, "planner-print.pdf"),
        preferCSSPageSize: true,
      });
    }
    await page.emulateMedia({ media: "screen" });

    console.log("Checking the exact-time link through New Year.");
    await open(page, sites[0], "2027-12-31");
    const link = await thumb(page, 2).getAttribute("href");
    assert.match(link, /date=2028-01-01/);
    assert.match(link, /edition=2027/);
    await thumb(page, 2).click();
    await text(page, "alt", /°/);
    assert.deepEqual(
      await Promise.all(
        ["date-year", "date-month", "date-day"].map((id) =>
          element(page, id).inputValue()
        ),
      ),
      ["2028", "01", "01"],
    );

    console.log("Checking mobile layout and continuous touch interaction.");
    const mobile = await browser.newContext({
      viewport: { width: 375, height: 850 },
      isMobile: true,
      hasTouch: true,
      deviceScaleFactor: 2,
      colorScheme: "dark",
    });
    const small = await mobile.newPage();
    small.on("pageerror", (error) => errors.push(error.message));
    await open(small, sites[1], "2027-06-08");
    assert.equal(
      await small.evaluate(() =>
        document.documentElement.scrollWidth <= innerWidth
      ),
      true,
    );
    await screenshot(small, "mobile-dark");
    await small.locator("[data-theme-toggle]").click();
    await screenshot(small, "mobile-light");
    await element(small, "heat").scrollIntoViewIfNeeded();
    const touchPlot = await element(small, "heat").boundingBox();
    const touchX = touchPlot.x + 46 + (158.5 / 365) * (touchPlot.width - 58);
    const touchY = touchPlot.y + 80;
    const cdp = await mobile.newCDPSession(small);
    await cdp.send("Input.dispatchTouchEvent", {
      type: "touchStart", touchPoints: [{ x: touchX, y: touchY }],
    });
    await cdp.send("Input.dispatchTouchEvent", {
      type: "touchMove", touchPoints: [{ x: touchX + 36, y: touchY }],
    });
    await element(small, "annualPreview").waitFor();
    await cdp.send("Input.dispatchTouchEvent", {
      type: "touchEnd", touchPoints: [],
    });
    assert.notEqual(await element(small, "date").inputValue(), "2027-06-08");
    await element(small, "annualPreview").waitFor({ state: "hidden" });
    await text(small, "gcAlt", /°/);
    await element(small, "night").scrollIntoViewIfNeeded();
    const plotMobile = await element(small, "night").boundingBox();
    const meeting = await element(small, "selectedTime").innerText();
    const nightY = plotMobile.y + 45;
    await cdp.send("Input.dispatchTouchEvent", {
      type: "touchStart",
      touchPoints: [{ x: plotMobile.x + 54, y: nightY }],
    });
    for (let i = 1; i <= 15; i++) {
      await cdp.send("Input.dispatchTouchEvent", {
        type: "touchMove",
        touchPoints: [{ x: plotMobile.x + 54 + i * 11, y: nightY }],
      });
    }
    await cdp.send("Input.dispatchTouchEvent", {
      type: "touchEnd",
      touchPoints: [],
    });
    assert.notEqual(await element(small, "selectedTime").innerText(), meeting);
    await mobile.close();
    assert.deepEqual(external, []);
    assert.deepEqual(errors, []);
    console.log("Galactic Centre browser checks passed.");
  } finally {
    await browser.close();
  }
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
