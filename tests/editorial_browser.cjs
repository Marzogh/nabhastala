const assert = require("node:assert/strict");
const { mkdir } = require("node:fs/promises");
const { chromium } = require("playwright");

const root = new URL(process.env.TARGET || "http://127.0.0.1:8781/nabhastala/");
const shots = process.env.SCREENSHOTS;
const slugs = ["se-qld", "southern-tasmania", "malabar-coast"];
const view = (slug, year, route = "") =>
  new URL(`sites/${slug}/${year}/${route}`, root).href;
const monthPaths = Array.from(
  { length: 12 },
  (_, index) => String(index + 1).padStart(2, "0"),
);

(async () => {
  const browser = await chromium.launch(process.env.CHROMIUM
    ? { executablePath: process.env.CHROMIUM } : {});
  try {
    const page = await browser.newPage({
      viewport: { width: 1440, height: 1000 },
      colorScheme: "light",
    });
    const errors = [];
    page.on("pageerror", (error) => errors.push(error.message));
    page.on("response", (response) => {
      if (response.url().startsWith(root.href) && response.status() >= 400) {
        errors.push(response.status() + " " + response.url());
      }
    });
    await page.route("https://api.open-meteo.com/**", (route) => route.abort());
    await page.route(
      "https://air-quality-api.open-meteo.com/**",
      (route) => route.abort(),
    );
    if (shots) await mkdir(shots, { recursive: true });
    for (const slug of slugs) {
      for (const year of [2026, 2027]) {
        await page.goto(view(slug, year, "?month=6"));
        await page.waitForFunction(() =>
          document.querySelector("#selectedMonth").textContent === "June"
        );
        const moonFacts = await page.locator("#monthFacts").innerText();
        assert.match(moonFacts, /Moon at its fullest/i);
        assert.match(moonFacts, /Moon at its thinnest/i);
        const matrix = await page.locator(".pcell").evaluateAll((links) =>
          links.map((a) => a.href)
        );
        assert.equal(matrix.length, 84);
        matrix.forEach((href, i) =>
          assert.equal(
            href,
            view(slug, year, `months/${monthPaths[i % 12]}.html#planets`),
          )
        );
        await page.locator('.year-row[data-month="9"]').click();
        assert.equal(
          await page.locator("#selectedMonth").textContent(),
          "September",
        );
        assert.equal(
          await page.locator("#openMonth").getAttribute("href"),
          "months/09.html",
        );
        assert.ok(
          await page.locator('[data-view-link="months"][href="#months"]')
            .count(),
        );
        await page.locator('footer a[href="#sources-disclaimers"]').click();
        assert.ok(await page.locator("dialog").evaluate((node) => node.open));
        await page.keyboard.press("Escape");

        await page.goto(view(slug, year, "months/02.html"));
        await page.locator("#nightTitle").filter({ hasText: /Feb/ }).waitFor();
        assert.equal(await page.locator("button[data-night]").count(), 28);
        const alignment = (new Date(Date.UTC(year, 1, 1)).getUTCDay() + 6) % 7;
        assert.equal(await page.locator(".calendar .empty").count(), alignment);
        await page.locator(`button[data-night="${year}-02-17"]`).click();
        assert.equal(
          new URL(page.url()).searchParams.get("date"),
          `${year}-02-17`,
        );
        let sky = new URL(
          await page.locator("#nightSky").evaluate((a) => a.href),
        );
        const observingDate = sky.searchParams.get("date");
        assert.ok([`${year}-02-17`, `${year}-02-18`].includes(observingDate));
        if (observingDate.endsWith("-18")) {
          assert.ok(sky.searchParams.get("time") < "12:00");
        }
        assert.ok(sky.searchParams.get("offset"));
        await page.locator("#next").click();
        await page.waitForURL("**?date=" + year + "-02-18");
        await page.locator(".month-nav").getByRole("link", { name: "Dec" })
          .click();
        const nextMonth = page.locator('[data-adjacent-month="1"]');
        if (year === 2026) {
          await nextMonth.click();
          assert.equal(page.url(), view(slug, 2027, "months/01.html"));
        } else await nextMonth.waitFor({ state: "hidden" });

        await page.goto(view(slug, year, "data/"));
        const filters = page.locator(".filters");
        await filters.waitFor();
        const initial = await page.locator(".data-row:visible").count();
        assert.ok(initial >= 34);
        const fileSelects = page.locator("[data-shard]");
        assert.equal(await fileSelects.count(), 4);
        for (let i = 0; i < 4; i++) {
          const select = fileSelects.nth(i);
          const row = select.locator("xpath=ancestor::article");
          for (const [index, month] of monthPaths.entries()) {
            await select.selectOption(String(index));
            const href = await row.locator(".file-link").getAttribute("href");
            assert.ok(
              href.endsWith(`-${month}.json.gz`) ||
                href === `today/${year}-${month}.json`,
              href,
            );
            assert.ok(
              await row.locator(".file-link").getAttribute("aria-label"),
            );
          }
        }
        await page.locator("#format").selectOption("json");
        assert.ok(await page.locator(".data-row:visible").count() < initial);
        assert.equal(
          await page.locator('.data-row[data-format="csv"]:visible').count(),
          0,
        );
        await page.locator("#search").fill("unobtainium");
        await page.locator("#empty").waitFor();
        await page.locator("#reset").click();
        assert.equal(await page.locator(".data-row:visible").count(), initial);
        await page.locator('button[data-group="galactic-centre"]').click();
        assert.ok(await page.locator(".data-row:visible").count() >= 4);
        const details = page.locator(".data-row:visible summary").first();
        await details.focus();
        await page.keyboard.press("Enter");
        assert.ok(await details.evaluate((node) => node.parentElement.open));

        await page.goto(
          view(slug, year, `galactic-centre/?date=${year}-06-12`),
        );
        await page.waitForFunction(() =>
          document.querySelector('[data-view-link="months"]').href.endsWith(
            "/months/06.html",
          )
        );
        assert.match(
          await page.locator('[data-view-link="planetary"]').getAttribute(
            "href",
          ),
          /date=\d+-06-12$/,
        );
        await page.goto(
          view(slug, year, `planetary-observing/?date=${year}-09-12`),
        );
        await page.waitForFunction(() =>
          document.querySelector('[data-view-link="months"]').href.endsWith(
            "/months/09.html",
          )
        );
        assert.match(
          await page.locator('[data-view-link="galacticCentre"]').getAttribute(
            "href",
          ),
          /date=\d+-09-12$/,
        );

        await page.goto(view(slug, year, `sky/?date=${year}-08-12&time=22:00`));
        await page.waitForFunction(() =>
          document.querySelector('[data-view-link="months"]').href.endsWith(
            "/months/08.html",
          )
        );
        assert.equal(
          new URL(
            await page.locator("#backLink").getAttribute("href"),
            page.url(),
          ).pathname,
          new URL(`sites/${slug}/index.html`, root).pathname,
        );
        for (
          const [key, path] of [["annual", "index.html"], [
            "galacticCentre",
            "galactic-centre/index.html",
          ], ["planetary", "planetary-observing/index.html"]]
        ) {
          const href = new URL(
            await page.locator(`[data-view-link="${key}"]`).getAttribute(
              "href",
            ),
            page.url(),
          );
          assert.equal(href.pathname, new URL(view(slug, year, path)).pathname);
        }
        if (!await page.locator("#date").isVisible()) {
          await page.locator('.context-date[data-panel="time"]').click();
        }
        await page.locator("#date").fill(`${year}-09-12`);
        await page.waitForFunction(() =>
          document.querySelector('[data-view-link="months"]').href.endsWith(
            "/months/09.html",
          )
        );
        console.log(
          "[Editorial] Verified annual, monthly, library, sky and planner navigation",
          slug,
          year,
        );
      }
    }
    await page.goto(view("se-qld", 2027, "sky/?date=2027-01-01&time=02:00"));
    await page.locator(
      '[data-view-link="galacticCentre"][href*="date=2026-12-31"]',
    ).waitFor({ state: "attached" });
    const newYearLinks = await page.locator(".site-nav [data-view-link]")
      .evaluateAll(
        (links) =>
          Object.fromEntries(
            links.map((link) => [link.dataset.viewLink, link.href]),
          ),
      );
    assert.equal(newYearLinks.annual, view("se-qld", 2027, "index.html"));
    assert.equal(newYearLinks.months, view("se-qld", 2027, "months/01.html"));
    assert.equal(
      newYearLinks.galacticCentre,
      view("se-qld", 2026, "galactic-centre/index.html?date=2026-12-31"),
    );
    assert.equal(
      newYearLinks.planetary,
      view("se-qld", 2026, "planetary-observing/index.html?date=2026-12-31"),
    );
    const navigate = async (chooser, value, expected) => {
      const changed = page.waitForURL(expected);
      const picker = page.locator(".edition-picker");
      if (await picker.count()) {
        const summary = picker.locator("summary");
        await summary.waitFor();
        assert.equal(await picker.locator('[aria-pressed="true"]').count(), 2);
        await summary.focus();
        await page.keyboard.press("Enter");
        await page.keyboard.press("Tab");
        await page.keyboard.press("Escape");
        assert.ok(await summary.evaluate((node) => document.activeElement === node));
        await summary.click();
        await picker.locator(`button[value="${value}"]`).click();
      } else {
        await page.locator(chooser).selectOption(value);
      }
      await changed;
    };
    await page.goto(
      view("se-qld", 2026, "months/11.html?date=2026-11-17#planets"),
    );
    await navigate(
      "[data-edition-year]",
      "2027",
      "**/2027/months/11.html?date=2027-11-17#planets",
    );
    await navigate(
      "[data-edition-site]",
      "southern_tasmania",
      "**/southern-tasmania/2027/months/11.html?date=2027-11-17#planets",
    );
    for (const planner of ["galactic-centre", "planetary-observing"]) {
      await page.goto(view("se-qld", 2026, planner + "/?date=2026-06-12"));
      await page.locator('[data-view-link="months"][href$="/months/06.html"]')
        .waitFor({ state: "attached" });
      await navigate(
        "[data-edition-year]",
        "2027",
        "**/2027/" + planner + "/index.html?date=2027-06-12",
      );
      await navigate(
        "[data-edition-site]",
        "malabar_coast",
        "**/malabar-coast/2027/" + planner + "/index.html?date=2027-06-12",
      );
      await page.locator('[data-view-link="months"][href$="/months/06.html"]')
        .waitFor({ state: "attached" });
    }
    await page.goto(view("se-qld", 2027, "data/"));
    await navigate("[data-edition-year]", "2026", "**/2026/data/index.html");
    await navigate(
      "[data-edition-site]",
      "malabar_coast",
      "**/malabar-coast/2026/data/index.html",
    );
    console.log(
      "[Editorial] Cross-region and edition changes preserve month, selected date, fragments and view",
    );
    if (shots) {
      for (
        const [name, route] of [["annual", view("se-qld", 2027, "?month=6")], [
          "monthly",
          view("se-qld", 2026, "months/11.html?date=2026-11-29"),
        ], ["library", view("se-qld", 2027, "data/")]]
      ) {
        for (
          const [kind, width, theme] of [["desktop-light", 1440, "light"], [
            "desktop-dark",
            1440,
            "dark",
          ], ["mobile", 390, "light"]]
        ) {
          await page.setViewportSize({ width, height: 1000 });
          await page.evaluate(
            (mode) => localStorage.setItem("nabhastala-theme", mode),
            theme,
          );
          await page.goto(route);
          await page.evaluate((mode) => {
            document.documentElement.dataset.theme = mode;
          }, theme);
          await page.evaluate(() => document.fonts.ready);
          assert.equal(
            await page.evaluate(() => document.documentElement.scrollWidth),
            width,
            `${name} ${kind} overflowing`,
          );
          await page.screenshot({
            fullPage: true,
            path: `${shots}/${name}-${kind}.png`,
          });
        }
      }
    }
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
})().catch((error) => {
  console.error(error);
  process.exit(1);
});
