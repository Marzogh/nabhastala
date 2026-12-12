const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const path = require("node:path");
const { chromium } = require("playwright");

const root = new URL(process.env.TARGET || "http://127.0.0.1:8777/nabhastala/");
const now = "2026-11-28T15:44:20Z";
const points = [
  ["se-qld", "Australia/Brisbane", "01:44", "+10:00", "-27.5"],
  ["southern-tasmania", "Australia/Hobart", "02:44", "+11:00", "-42.75"],
  ["malabar-coast", "Asia/Kolkata", "21:14", "+05:30", "11.2588"],
];
const forecast = (time, values = {}) => ({
  utc_offset_seconds: 0,
  current_units: {
    time: "unixtime",
    cloud_cover: "%",
    relative_humidity_2m: "%",
    temperature_2m: "°C",
  },
  current: {
    time: Date.parse(time) / 1000,
    cloud_cover: 0,
    relative_humidity_2m: 87,
    temperature_2m: 18.2,
    ...values,
  },
});
async function match(page, id, expected) {
  await page.waitForFunction(
    ([id, value]) => document.getElementById(id)?.textContent.trim() === value,
    [id, expected],
  );
}

async function chooseNight(page, date) {
  await page.locator("#nightInput").fill(date);
  await page.waitForFunction(
    (date) => document.querySelector("#nightInput").value === date,
    date,
  );
}
async function select(page, name) {
  await page.locator("#search").fill(name);
  await page.getByRole("option", { name, exact: true }).waitFor();
  await page.locator("#search").press("ArrowDown");
  await page.locator("#search").press("Enter");
  await match(page, "objName", name);
}
async function fit(page) {
  assert.equal(
    await page.evaluate(() =>
      Math.max(
        document.body.scrollWidth,
        document.documentElement.scrollWidth,
      ) <=
        document.documentElement.clientWidth + 1
    ),
    true,
  );
}
async function capture(page, filename) {
  if (process.env.SCREENSHOTS) {
    await fs.mkdir(process.env.SCREENSHOTS, { recursive: true });
    await page.evaluate(async () => {
      await document.fonts.ready;
      await Promise.all(
        [...document.querySelectorAll("img[loading=lazy]")].map((img) => {
          img.loading = "eager";
          return img.decode().catch(() => {});
        }),
      );
    });
    await page.screenshot({
      path: path.join(process.env.SCREENSHOTS, filename + ".png"),
      fullPage: true,
    });
  }
}
async function theme(page, value) {
  const button = page.locator("[data-theme-toggle]");
  for (let i = 0; i < 3; i++) {
    if (await page.locator("html").getAttribute("data-theme") === value) return;
    await button.click();
  }
  throw new Error("Theme did not change");
}

async function main() {
  const browser = await chromium.launch(process.env.CHROMIUM
    ? { executablePath: process.env.CHROMIUM } : {});
  try {
    const context = await browser.newContext({
      timezoneId: "America/Los_Angeles",
      colorScheme: "dark",
      viewport: { width: 1440, height: 1000 },
    });
    const page = await context.newPage();
    const errors = new Set();
    const requests = [];
    page.on("pageerror", (error) => errors.add(error.message));
    page.on("response", (response) => {
      if (
        response.url().startsWith(root.origin + "/") && response.status() >= 400
      ) {
        errors.add(response.status() + " " + response.url());
      }
    });
    await context.route("https://api.open-meteo.com/**", (route) => {
      requests.push(new URL(route.request().url()));
      return route.fulfill({ json: forecast(now) });
    });
    await page.clock.setFixedTime(new Date(now));
    await page.goto(root.href);
    assert.equal(
      await page.getByRole("link", { name: "Open Today" }).count(),
      3,
    );
    assert.equal(await page.locator("canvas").count(), 0);
    assert.equal(requests.length, 0);
    await capture(page, "home-dark");
    await theme(page, "light");
    await capture(page, "home-light");
    await page.setViewportSize({ width: 390, height: 844 });
    await fit(page);
    await capture(page, "home-mobile");
    for (const year of ["2026", "2027"]) {
      await page.locator(".edition-select select").first().selectOption({
        value: year,
      });
      await page.waitForURL(new URL(`sites/se-qld/${year}/`, root).href);
      await page.goto(root.href);
    }
    await page.setViewportSize({ width: 1440, height: 1000 });
    for (const [i, [slug, zone, wall, offset, lat]] of points.entries()) {
      await page.goto(root.href);
      await page.getByRole("link", { name: "Open Today" }).nth(i).click();
      assert.ok(page.url().endsWith(`sites/${slug}/`));
      await match(page, "clock", wall);
      assert.equal(
        await page.locator("#today").getAttribute("data-zone"),
        zone,
      );
      await match(page, "status", "Live sky");
      await match(page, "cloud", "0%");
      assert.equal(requests.at(-1).searchParams.get("latitude"), lat);
      assert.match(
        await page.locator("#regionOffset").innerText(),
        new RegExp(offset.replace("+", "\\+")),
      );
      assert.equal(await page.locator(".tool-art").count(), 4);
      assert.equal(
        await page.locator(".planet-table th[scope=row]").count(),
        7,
      );
      assert.equal(await page.locator("#year").inputValue(), "2026");
      assert.equal(
        await page.locator("#months a").first().textContent(),
        "Jan",
      );
      assert.equal(await page.locator("#months a").last().textContent(), "Dec");
      // Let the Milky Way texture finish loading before comparing frames across themes.
      await page.waitForLoadState("networkidle");
      await capture(page, slug + "-light");
      const pixel = () =>
        page.locator("#sky").evaluate((
          canvas,
        ) => [
          ...canvas.getContext("2d").getImageData(
            canvas.width / 2,
            canvas.height / 2,
            1,
            1,
          ).data,
        ]);
      const light = await pixel();
      await theme(page, "dark");
      await page.waitForFunction(() => {
        const canvas = document.getElementById("sky");
        const [r, g, b] = canvas.getContext("2d").getImageData(0, 0, 1, 1).data;
        const hex = "#" +
          [r, g, b].map((n) => n.toString(16).padStart(2, "0")).join("");
        return hex ===
          getComputedStyle(document.documentElement).getPropertyValue("--paper")
            .trim();
      });
      assert.deepEqual(await pixel(), light);
      await capture(page, slug + "-dark");
      await page.setViewportSize({ width: 390, height: 844 });
      await fit(page);
      await capture(page, slug + "-mobile");
      await page.setViewportSize({ width: 1440, height: 1000 });
      await theme(page, "light");

      await chooseNight(page, "2027-01-15");
      await page.locator("#nightTimeline").waitFor();
      await page.locator("#modeNight").click();
      const slider = page.locator("#slider");
      const night = await page.evaluate(async () => {
        const dates = await fetch("2027/data/today/2027-01.json").then((response) =>
          response.json()
        );
        return dates["2027-01-15"];
      });
      const pickTime = (instant) => slider.evaluate((input, value) => {
        input.value = value;
        input.dispatchEvent(new Event("input"));
      }, String(instant));
      for (const [instant, condition, colour] of [
        [night.plot[0] + 5 * 60000, "Daylight", [216, 232, 237]],
        [night.dusk[0] - 12 * 60000, "Civil twilight", [82, 107, 131]],
      ]) {
        await pickTime(instant);
        await match(page, "skyState", condition);
        assert(await page.locator("#sky").evaluate((canvas, [r, g, b]) => {
          const ctx = canvas.getContext("2d"), center = canvas.width / 2;
          const data = ctx.getImageData(center - 12, center - 12, 24, 24).data;
          for (let i = 0; i < data.length; i += 4) {
            if (data[i] === r && data[i + 1] === g && data[i + 2] === b) return true;
          }
          return false;
        }, colour), condition + " background");
      }
      console.log("[Today] Daylight is lighter than civil twilight in Tonight", slug);
      await chooseNight(page, "2027-06-15");
      await page.locator("#nightTimeline").waitFor();
      const selections = [];
      for (const name of ["Jupiter", "Saturn"]) {
        await select(page, name);
        await page.locator("#planetPortrait").waitFor();
        const fixed = new URL(
          await page.locator("#expand").getAttribute("href"),
        );
        assert.match(fixed.pathname, /2027\/sky\/index.html$/);
        assert.equal(fixed.searchParams.get("object"), name);
        assert.equal(fixed.searchParams.get("date"), "2027-06-15");
        selections.push({
          url: fixed.href,
          alt: await page.locator("#alt").innerText(),
          az: await page.locator("#az").innerText(),
          portrait: await page.locator("#planetPortrait").getAttribute("src"),
        });
      }
      assert.equal(await page.locator("#year").inputValue(), "2026");
      assert.match(
        await page.locator("#monthNight").getAttribute("href"),
        /2027\/months\/06.html$/,
      );
      assert.match(
        await page.locator("#planetPlanner").getAttribute("href"),
        /date=2027-06-15$/,
      );
      for (const { url, alt, az, portrait } of selections) {
        await page.goto(url);
        await match(page, "alt", alt);
        await match(page, "az", az);
        await page.locator("#planetPortrait").waitFor();
        assert.equal(
          await page.locator("#planetPortrait").getAttribute("src"),
          portrait,
        );
      }
      await page.locator('[data-view-link="today"]').click();
      await match(page, "status", "Live sky");
      assert.equal(
        await page.locator("html").getAttribute("data-theme"),
        "light",
      );
      await page.locator("#sourcesLink").click();
      await page.locator("dialog[open]").waitFor();
      await page.keyboard.press("Escape");
      await page.locator("dialog[open]").waitFor({ state: "hidden" });
      assert.equal(
        await page.locator("#sourcesLink").evaluate((node) =>
          document.activeElement === node
        ),
        true,
      );
      console.log(
        "[Today] Live and fixed sky, shared Jupiter and Saturn portraits, navigation, themes and layout passed",
        slug,
      );
    }

    await page.goto(new URL("sites/southern-tasmania/", root).href);
    await match(page, "status", "Live sky");
    await chooseNight(page, "2027-04-03");
    await page.locator("#nightTimeline").waitFor();
    const summary = await page.evaluate(async () => {
      const data = await fetch("2027/data/today/2027-04.json").then((r) =>
        r.json()
      );
      return data["2027-04-03"];
    });
    assert.equal(summary.span[1] - summary.span[0], 25 * 3600000);
    await page.locator("#modeNight").click();
    await page.locator("#slider").evaluate((slider) => {
      slider.value = String(+slider.max - 3600000);
      slider.dispatchEvent(new Event("input"));
    });
    const nextMorning = new URL(
      await page.locator("#expand").getAttribute("href"),
    );
    assert.equal(nextMorning.searchParams.get("date"), "2027-04-04");
    assert.equal(nextMorning.searchParams.get("offset"), "+10:00");
    await page.locator("#year").selectOption("2027");
    assert.equal(await page.locator("#nightInput").inputValue(), "2027-04-03");
    assert.equal(
      await page.locator("#expand").getAttribute("href"),
      nextMorning.href,
    );
    await page.locator("#modeNow").click();
    await match(page, "status", "Live sky");
    await chooseNight(page, "2027-12-31");
    await page.locator("#nightTimeline").waitFor();
    await page.locator("#modeNight").click();
    await page.locator("#slider").evaluate((slider) => {
      slider.value = slider.max;
      slider.dispatchEvent(new Event("input"));
    });
    const newYear = new URL(await page.locator("#expand").getAttribute("href"));
    assert.equal(newYear.searchParams.get("date"), "2028-01-01");
    assert.equal(newYear.searchParams.get("edition"), "2027");
    await chooseNight(page, "2030-01-01");
    await match(page, "darkDuration", "Unavailable");
    await match(page, "skyState", "Sky data unavailable for this time");
    await page.locator("#resetNight").click();
    assert.equal(await page.locator("#nightInput").inputValue(), "2026-11-29");
    console.log(
      "[Today] DST, year boundary, after-midnight links, unavailable night and archive independence passed",
    );
    assert.deepEqual([...errors], []);
    await page.clock.setFixedTime(new Date("2030-01-01T00:00:00Z"));
    await page.reload();
    await match(page, "nowState", "Current sky unavailable");
    await match(page, "skyState", "Sky data unavailable for this time");
    assert.notEqual(await page.locator("#status").innerText(), "Live sky");
    await context.close();
    await weather(browser);
  } finally {
    await browser.close();
  }
}

async function weather(browser) {
  const context = await browser.newContext();
  const page = await context.newPage();
  const start = new Date(now);
  await page.clock.install({ time: start });
  await page.clock.pauseAt(new Date(+start + 100));
  let requests = 0;
  let result = "ok";
  await context.route("https://api.open-meteo.com/**", (route) => {
    requests++;
    return result === "error" ? route.fulfill({ status: 503 }) : route.fulfill({
      json: forecast(
        now,
        result === "partial" ? { temperature_2m: null } : {},
      ),
    });
  });
  const url = new URL("sites/se-qld/", root).href;
  await page.goto(url);
  await match(page, "cloud", "0%");
  assert.equal(requests, 1);
  const providerTime = await page.locator("#weatherTime").innerText();
  await page.reload();
  await match(page, "cloud", "0%");
  assert.equal(requests, 1);
  await page.evaluate(() => {
    Object.defineProperty(document, "hidden", {
      configurable: true,
      value: true,
    });
    document.dispatchEvent(new Event("visibilitychange"));
  });
  await page.clock.fastForward(15 * 60_000 + 1000);
  assert.equal(requests, 1);
  result = "error";
  const failed = page.waitForResponse((response) => response.status() === 503);
  await page.evaluate(() => {
    delete document.hidden;
    document.dispatchEvent(new Event("visibilitychange"));
  });
  await match(page, "weatherStatus", "Last available forecast");
  await failed;
  assert.equal(requests, 2);
  assert.equal(await page.locator("#weatherTime").innerText(), providerTime);
  assert.equal(await page.locator("#cloud").innerText(), "0%");
  result = "partial";
  await page.evaluate(() => {
    window.dispatchEvent(new Event("online"));
    window.dispatchEvent(new Event("online"));
  });
  await match(page, "weatherStatus", "Some readings unavailable");
  await match(page, "temp", "–");
  assert.equal(requests, 3);
  await context.close();
  console.log(
    "[Today] Automatic weather, 15-minute cache, hidden tab pause, stale fallback, null handling and deduplicated recovery passed",
  );
}

main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
