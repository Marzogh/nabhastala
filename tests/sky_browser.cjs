const assert = require("node:assert/strict");
const fs = require("node:fs");
const { chromium } = require("playwright");

const root = new URL(process.env.TARGET || "http://127.0.0.1:8767/");
const shots = process.env.SCREENSHOTS;
const local = process.env.OUTPUT_LAYOUT === "1";
const paths = ["se-qld", "southern-tasmania", "malabar-coast"];
const edition = (region, year = 2026) =>
  new URL(
    local
      ? `${region.replaceAll("-", "_")}/${year}/`
      : `sites/${region}/${year}/`,
    root,
  );
const sky = (region, date, time) =>
  new URL(
    "sky/index.html" + (date ? `?date=${date}&time=${time}` : ""),
    edition(region),
  );
async function screenshot(page, name) {
  if (!shots) return;
  fs.mkdirSync(shots, { recursive: true });
  await page.evaluate(() => scrollTo({ top: 0, behavior: "instant" }));
  await page.screenshot({ path: `${shots}/${name}.png`, fullPage: true });
}

(async () => {
  const browser = await chromium.launch(
    process.env.CHROMIUM ? { executablePath: process.env.CHROMIUM } : {},
  );
  try {
    const context = await browser.newContext({
      viewport: { width: 1420, height: 1050 },
      timezoneId: "America/New_York",
      colorScheme: "light",
    });
    const page = await context.newPage();
    const errors = [];
    const solarFeed =
      "https://sdo.gsfc.nasa.gov/assets/img/latest/latest_512_0304.jpg";
    let solarRequests = 0;
    const unsupportedRequests = [];
    page.on("pageerror", (error) => errors.push(error.message));
    page.on("response", (response) => {
      const url = new URL(response.url());
      if (
        response.status() < 400 ||
        url.origin !== root.origin ||
        !url.pathname.startsWith(root.pathname)
      ) return;
      const missing = /\/2030\/|orientation-2030\.json/.test(url.pathname) ||
        (process.env.SKY_2027 !== "1" &&
          /\/2027\/|orientation-2027\.json/.test(url.pathname));
      if (!missing) {
        errors.push(
          "Request failed: " + response.status() + " " + url.pathname,
        );
      }
    });
    page.on("request", (request) => {
      if (/\/2030\/|orientation-2030\.json/.test(request.url())) {
        unsupportedRequests.push(request.url());
      }
      if (request.url().split("?")[0] === solarFeed) {
        solarRequests++;
        return;
      }
      if (
        new URL(request.url()).origin !== root.origin &&
        /\/sky\//.test(page.url())
      ) {
        errors.push("Unexpected sky request: " + request.url());
      }
    });
    const element = (id) => page.locator("#" + id);
    const text = (id, value) =>
      element(id).filter({ hasText: value }).waitFor();
    const openPanel = async (panel) => {
      if (panel === "time" && await element("time").isVisible()) return;
      if (!await element("panel-" + panel).isVisible()) {
        await page.locator(`.tool[data-panel="${panel}"]`).click();
      }
    };
    const time = () => element("time").inputValue();
    const date = async () =>
      (await Promise.all(
        ["year", "month", "day"].map((unit) =>
          element("date-" + unit).inputValue()
        ),
      )).join("-");
    const availableYears = () =>
      element("date-year").locator("option")
        .evaluateAll((options) => options.map((option) => option.value));
    const ready = () => element("alt").filter({ hasText: /°/ }).waitFor({ state: "attached" });
    const go = async (url) => {
      await page.goto(url.href);
      await ready();
    };

    console.log(
      "Checking live links, minute refresh and fixed-time navigation",
    );
    await page.clock.install({ time: new Date("2026-11-15T11:59:50Z") });
    await page.goto(sky(paths[0]).href);
    await text("status", /Live/);
    const now = await page.evaluate(() =>
      new Intl.DateTimeFormat("en-CA", {
        timeZone: "Australia/Brisbane",
        year: "numeric",
        month: "2-digit",
        day: "2-digit",
      }).format(Date.now())
    );
    assert.equal(await date(), now);
    await text("status", /Live/);
    for (const region of paths) {
      for (
        const origin of [
          local ? "almanac.html" : "index.html",
          "months/11.html",
        ]
      ) {
        await page.goto(new URL(origin, edition(region)).href);
        const link = page.getByRole("link", { name: /View sky chart/ });
        assert.match(await link.getAttribute("href"), /\?now=1$/);
        await link.click();
        await text("status", /Live/);
        await ready();
      }
    }
    await page.goto(new URL("months/11.html", edition(paths[0])).href);
    await page.getByRole("link", { name: /Monthly reference sky/ }).click();
    await ready();
    assert.equal(await date(), "2026-11-15");
    assert.equal(await time(), "22:00");
    await page.clock.setSystemTime(new Date("2026-11-15T12:59:50Z"));
    await go(sky(paths[0]));
    const before = await time();
    await page.clock.fastForward(20_000);
    assert.notEqual(await time(), before);
    await openPanel("time");
    await element("prev").click();
    const fixed = await time();
    await page.clock.fastForward(60_000);
    assert.equal(await time(), fixed);
    await page.reload();
    await ready();
    assert.equal(await time(), fixed);
    await openPanel("time");
    await element("now").click();
    await text("status", /Live/);
    assert.doesNotMatch(page.url(), /[?&](date|time|offset)=/);
    await go(sky(paths[1], "2026-04-05", "02:30"));
    assert.match(page.url(), /offset=%2B11%3A00/);
    await openPanel("time");
    await element("offset").selectOption({ index: 1 });
    assert.match(page.url(), /offset=%2B10%3A00/);
    await element("site").selectOption("malabar_coast");
    await text("backLink", /^‹ Malabar Coast Today$/);
    assert.equal(
      new URL(await element("backLink").getAttribute("href"), page.url())
        .pathname,
      new URL("../index.html", edition(paths[2])).pathname,
    );
    assert.equal(await date(), "2026-04-04");
    assert.equal(await time(), "22:00");
    await page.goBack();
    assert.equal(await element("site").inputValue(), "southern_tasmania");
    await page.goto(sky(paths[1], "2026-10-04", "02:30").href);
    await text("toast", /unavailable/);
    await go(sky(paths[0], "2026-12-31", "23:55"));
    await openPanel("time");
    await element("next").click();
    const multiYear = process.env.SKY_2027 === "1";
    assert.deepEqual(
      await availableYears(),
      multiYear ? ["2026", "2027"] : ["2026"],
    );
    if (multiYear) {
      assert.equal(await date(), "2027-01-01");
      await ready();
      await page.locator('.site-nav [data-view-link="annual"][href*="/2027/"]')
        .waitFor({ state: "attached" });
      assert.equal(
        new URL(await element("backLink").getAttribute("href"), page.url())
          .pathname,
        new URL("../index.html", edition(paths[0])).pathname,
      );
      await element("date").fill("2026-01-01");
      assert.equal(await date(), "2026-01-01");
      await element("date").fill("2026-02-01");
      assert.deepEqual(
        await element("date-day").locator("option").evaluateAll((options) =>
          options.map((option) => Number(option.value))
        ),
        Array.from({ length: 28 }, (_, i) => i + 1),
      );
    } else {
      await text("toast", /End of available/);
      assert.equal(await date(), "2026-12-31");
    }
    await go(sky(paths[0], "2030-01-01", "13:00"));
    assert.equal(await date(), "2026-12-31");
    assert.ok(!(await availableYears()).includes("2030"));
    assert.deepEqual(unsupportedRequests, []);

    console.log(
      "Checking a partial edition only offers sampled months and days",
    );
    await page.route("**/edition-catalog.json", async (route) => {
      const response = await route.fetch();
      const entries = await response.json();
      const entry = entries.find((item) =>
        item.site === "se_qld" && item.year === 2026
      );
      entry.sky.start = "2026-02-25T14:00:00Z";
      entry.sky.stop = "2026-03-03T14:00:00Z";
      await route.fulfill({ response, json: entries });
    });
    await go(sky(paths[0], "2026-02-27", "22:00"));
    const choices = (id) =>
      element(id).locator("option").evaluateAll((options) =>
        options.map((option) => option.value)
      );
    assert.deepEqual(await choices("date-month"), ["02", "03"]);
    assert.deepEqual(await choices("date-day"), ["26", "27", "28"]);
    await openPanel("time");
    await element("date").fill("2026-03-03");
    assert.equal(await date(), "2026-03-03");
    assert.deepEqual(await choices("date-day"), ["01", "02", "03"]);
    await page.unroute("**/edition-catalog.json");

    if (multiYear) {
      console.log(
        "Checking edition and location changes preserve the monthly view",
      );
      await page.goto(new URL("months/11.html", edition(paths[0])).href);
      const picker = page.locator(".edition-picker");
      await picker.locator("summary").click();
      await picker.getByRole("button", { name: "2027" }).click();
      await page.waitForURL("**/2027/months/11.html");
      await picker.locator("summary").click();
      await picker.getByRole("button", { name: /Southern Tasmania/ }).click();
      await page.waitForURL(
        new URL("months/11.html", edition(paths[1], 2027)).href,
      );
      await page.clock.setSystemTime(new Date("2026-12-31T14:20:00Z"));
      await go(new URL("sky/index.html?now=1", edition(paths[0])));
      await text("status", /Live/);
      assert.equal(await date(), "2027-01-01");
      assert.equal(await time(), "00:20");
      await page.locator('.site-nav [data-view-link="annual"][href*="/2027/"]')
        .waitFor({ state: "attached" });
      assert.equal(
        new URL(await element("backLink").getAttribute("href"), page.url())
          .pathname,
        new URL("../index.html", edition(paths[0])).pathname,
      );
    }
    console.log(
      "Checking desktop controls, theme-invariant sky, objects, sharing and print",
    );
    await go(sky(paths[0], "2026-11-15", "22:00"));
    await page.evaluate(() => document.fonts.ready);
    const pixel = () =>
      element("sky").evaluate((canvas) => {
        const ctx = canvas.getContext("2d");
        const { width, height } = canvas;
        const data = ctx.getImageData(0, 0, width, height).data;
        let hash = 2166136261;
        for (let y = 0; y < height; y++) {
          for (let x = 0; x < width; x++) {
            if (
              (x - width / 2) ** 2 + (y - height / 2) ** 2 > (width * .415) ** 2
            ) continue;
            const i = 4 * (y * width + x);
            for (let channel = 0; channel < 3; channel++) {
              hash = Math.imul(hash ^ data[i + channel], 16777619);
            }
          }
        }
        return hash;
      });
    const neptune = await element("sky").evaluate((canvas) => {
      const degrees = Math.PI / 180;
      const altitude = parseFloat(document.querySelector("#alt").textContent);
      const azimuth = parseFloat(document.querySelector("#az").textContent);
      const radius = 337 * (90 - altitude) / 90;
      const scale = canvas.getBoundingClientRect().width / 800;
      return {
        x: (400 - radius * Math.sin(azimuth * degrees)) * scale,
        y: (400 - radius * Math.cos(azimuth * degrees)) * scale,
      };
    });
    await openPanel("find");
    await element("search").fill("Sirius");
    await element("find").click();
    await text("objName", "Sirius");
    await element("sky").click({ position: neptune });
    await text("objName", "Neptune");
    await page.waitForTimeout(150);
    await screenshot(page, "desktop-light-neptune");
    const field = await pixel();
    const theme = page.locator("[data-theme-toggle]");
    await theme.click();
    await theme.click();
    await page.waitForTimeout(100);
    assert.equal(await pixel(), field);
    await page.evaluate(() => scrollTo(0, 0));
    await screenshot(page, "desktop-dark-neptune");
    await openPanel("layers");
    await element("milky").uncheck();
    await page.waitForTimeout(100);
    assert.notEqual(await pixel(), field);
    await screenshot(page, "milky-way-disabled");
    await element("milky").check();
    for (
      const toggle of [
        "lines",
        "names",
        "stars",
        "planets",
        "ecliptic",
        "equator",
        "grid",
        "deep",
      ]
    ) {
      const previous = await element(toggle).isChecked();
      await element(toggle).setChecked(!previous);
      assert.equal(await element(toggle).isChecked(), !previous);
    }
    for (const [id, max] of [["mag", "6.5"], ["dsoMag", "12.0"]]) {
      await element(id).press("End");
      assert.equal(await element(id + "Value").innerText(), max);
    }
    const editions =
      await (await page.request.get(new URL("edition-catalog.json", root).href))
        .json();
    const hasPortraits = editions.some((entry) =>
      entry.year === 2026 &&
      entry.site === "se_qld" && entry.planetary
    );
    for (
      const [query, expected, photo] of [
        ["Saturn", "Saturn", true],
        ["HIP 7588", "Achernar", false],
        ["M42", "Orion Nebula", false],
      ]
    ) {
      await openPanel("find");
      await element("search").fill(query);
      await element("search").press("ArrowDown");
      await element("search").press("Enter");
      await openPanel("object");
      await text("objName", expected);
      const image = element(
        expected === "Saturn" && hasPortraits ? "planetPortrait" : "mediaImage",
      );
      if (photo) {
        await image.waitFor();
        assert.equal(
          await image.evaluate((image) =>
            image.decode().then(() => image.naturalWidth > 0)
          ),
          true,
        );
      } else {
        assert.equal(await image.isVisible(), false);
        await page.locator("#mediaFallback > defs").waitFor({
          state: "attached",
        });
        assert.ok(await page.locator("#mediaFallback > :not(defs)").count());
      }
      await screenshot(
        page,
        "object-" + query.replaceAll(" ", "-").toLowerCase(),
      );
    }
    await openPanel("object");
    await page.locator(".body-list-disclosure summary").click();
    const visibleBody = page.locator("#bodyList button").first();
    const visibleName = await visibleBody.getAttribute("data-body");
    await visibleBody.click();
    await page.locator(
      `#bodyList button[data-body="${visibleName}"][aria-pressed="true"]`,
    ).waitFor();
    await openPanel("time");
    await element("step").selectOption("5");
    const beforePlayback = await time();
    await element("play").click();
    await page.clock.fastForward(600);
    await element("play").click();
    assert.notEqual(await time(), beforePlayback);
    await openPanel("more");
    await element("full").click();
    await page.getByRole("button", { name: "Exit fullscreen" }).waitFor();
    assert.ok(await page.evaluate(() =>
      document.fullscreenElement?.id === "instrument" ||
      document.documentElement.classList.contains("sky-expanded")
    ));
    await element("full").click();
    await page.getByRole("button", { name: "Fullscreen", exact: true }).waitFor();
    await context.grantPermissions(["clipboard-read", "clipboard-write"]);
    await openPanel("more");
    await element("share").click();
    await text("toast", /copied/);
    const link = await page.evaluate(() => navigator.clipboard.readText());
    assert.match(link, /date=2026-11-15&time=22%3A\d\d&offset=%2B10%3A00/);
    await element("sourcesLink").click();
    await page.locator("#sources-disclaimers[open]").waitFor();
    await page.keyboard.press("Escape");
    assert.equal(await element("sources-disclaimers").isVisible(), false);
    await page.evaluate(() => {
      window.print = () => window.dispatchEvent(new Event("beforeprint"));
    });
    await openPanel("more");
    await element("print").click();
    await page.emulateMedia({ media: "print" });
    assert.equal(await page.locator(".toolstrip").isVisible(), false);
    assert.match(
      await element("printStatus").innerText(),
      /South East Queensland/,
    );
    if (shots) {
      await page.pdf({
        path: `${shots}/sky-print.pdf`,
        preferCSSPageSize: true,
      });
    }
    await page.emulateMedia({ media: "screen" });

    console.log("Checking mobile overflow, daylight and twilight");
    await page.setViewportSize({ width: 360, height: 820 });
    for (
      const [value, expected] of [["12:00", "Daylight"], ["18:40", "twilight"]]
    ) {
      await go(sky(paths[0], "2026-11-15", value));
      await text("skyState", new RegExp(expected, "i"));
      assert.equal(
        await page.evaluate(() =>
          document.documentElement.scrollWidth <= innerWidth
        ),
        true,
      );
      await screenshot(page, "mobile-" + expected.toLowerCase());
    }
    console.log("Checking portrait controls in all regional editions");
    await page.setViewportSize({ width: 390, height: 844 });
    for (const region of paths) {
      for (const year of [2026, ...(process.env.SKY_2027 === "1" ? [2027] : [])]) {
        await go(new URL(`sky/index.html?date=${year}-11-15&time=21:55&object=Saturn`, edition(region, year)));
        const canvas = await element("sky").boundingBox();
        assert.ok(canvas.y + canvas.height < 844);
        assert.equal(await element("time").isVisible(), false);
        assert.equal(await element("mobile-object-name").innerText(), "Saturn");
      }
    }
    await go(sky(paths[0], "2026-11-15", "21:55"));
    await openPanel("time");
    await text("clock-display", /^21:55$/);
    assert.equal(await element("date").inputValue(), "2026-11-15");
    await element("step").selectOption("5");
    await element("next").click();
    assert.equal(await time(), "22:00");
    await element("date").fill("2026-11-16");
    assert.equal(await date(), "2026-11-16");
    await element("play").click();
    await page.clock.fastForward(600);
    assert.notEqual(await time(), "22:00");
    await element("play").click();
    await element("now").click();
    await text("clock-mode", /^Live$/);
    await element("close-panel").click();
    await openPanel("find");
    assert.equal(await element("search").evaluate((input) => input === document.activeElement), true);
    await element("search").fill("Sirius");
    await element("find").click();
    await text("mobile-object-name", "Sirius");
    await element("mobileObject").click();
    await text("objName", "Sirius");
    await page.keyboard.press("Escape");
    await openPanel("layers");
    const selectedTime = await time();
    await element("milky").uncheck();
    assert.equal(await time(), selectedTime);
    await page.keyboard.press("Escape");
    await openPanel("more");
    assert.equal(await element("share").isVisible(), true);
    assert.equal(await element("print").isVisible(), true);
    await page.evaluate(() => {
      document.querySelector("#instrument").requestFullscreen =
        () => Promise.reject(new Error("Native fullscreen unavailable"));
    });
    await element("full").click();
    await page.locator("html.sky-expanded").waitFor();
    await openPanel("more");
    await element("full").click();
    await page.locator("html:not(.sky-expanded)").waitFor();

    await page.setViewportSize({ width: 1420, height: 1050 });
    console.log("Checking opt-in solar feed and archived fallback");
    assert.equal(solarRequests, 0);
    await page.route((url) => url.href.split("?")[0] === solarFeed, (route) => {
      return route.fulfill({
        path: require("node:path").resolve(
          __dirname,
          "../src/paa/render/static/sky/bodies/sun-2012-08-31.webp",
        ),
        contentType: "image/webp",
      });
    });
    await go(
      new URL(
        "sky/index.html?date=2026-11-15&time=12:00&object=Sun",
        edition(paths[0]),
      ),
    );
    await openPanel("object");
    await text("solarImageLabel", "Latest NASA SDO image");
    await element("solarLive").waitFor({ state: "visible" });
    assert.equal(solarRequests, 1);
    assert.equal(await element("time").inputValue(), "12:00");
    const refresh = page.waitForRequest((request) =>
      request.url().startsWith(solarFeed + "?")
    );
    await page.clock.fastForward(5 * 60 * 1000);
    await refresh;
    await openPanel("find");
    await element("search").fill("Neptune");
    await element("find").click();
    await text("objName", "Neptune");
    await openPanel("object");
    assert.equal(await element("solarLive").isVisible(), false);
    assert.equal(await element("solarImageLabel").isVisible(), false);
    await page.clock.fastForward(5 * 60 * 1000);
    assert.equal(solarRequests, 2);
    const offline = await browser.newContext();
    await offline.route(
      (url) => url.href.split("?")[0] === solarFeed,
      (route) => route.abort(),
    );
    const offlinePage = await offline.newPage();
    offlinePage.on("pageerror", (error) => errors.push(error.message));
    const failedFeed = offlinePage.waitForEvent("requestfailed", {
      predicate: (request) => request.url() === solarFeed,
    });
    await offlinePage.goto(
      new URL(
        "sky/index.html?date=2026-11-15&time=12:00&object=Sun",
        edition(paths[0]),
      ).href,
    );
    await failedFeed;
    await offlinePage.locator("#solarImageLabel").filter({
      hasText: "NASA SDO archive · 31 August 2012",
    }).waitFor();
    const archive = offlinePage.locator("#mediaImage");
    await archive.evaluate((image) => image.decode());
    assert.equal(await offlinePage.locator("#solarLive").isVisible(), false);
    assert.match(await archive.getAttribute("src"), /sun-2012-08-31\.webp$/);
    await offline.close();
    assert.deepEqual(errors, []);
    console.log("Browser checks passed.");
  } finally {
    await browser.close();
  }
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
