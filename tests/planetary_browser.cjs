/* Run against a served review tree with real 2026 and 2027 ephemerides. */
const assert = require("node:assert/strict");
const { createHash } = require("node:crypto");
const { gunzipSync } = require("node:zlib");
const { mkdirSync } = require("node:fs");
const { chromium } = require("playwright");

const target = new URL(
  process.env.TARGET || "http://127.0.0.1:8767/nabhastala/",
);
const shots = process.env.SCREENSHOTS;
const systems = ["Jupiter", "Saturn"];
const planets = [
  "Mercury",
  "Venus",
  "Mars",
  "Jupiter",
  "Saturn",
  "Uranus",
  "Neptune",
];
const slugs = ["se-qld", "southern-tasmania", "malabar-coast"];
const edition = (site, year) => new URL(`sites/${site}/${year}/`, target);
const planner = (site, year) =>
  new URL("planetary-observing/index.html", edition(site, year)).href;
const dataURL = (site, year, file) =>
  new URL("data/" + file, edition(site, year)).href;
const portraitHash = (value) => createHash("sha256").update(value).digest("hex");
const marker = (field, seconds = 0) =>
  Math.round(Date.parse(field) / 1000) + seconds;

async function read(page, site, year, file) {
  const response = await page.request.get(dataURL(site, year, file));
  assert.equal(response.status(), 200, file);
  const bytes = await response.body();
  return JSON.parse(bytes[0] === 0x1f ? gunzipSync(bytes) : bytes);
}

function rows(list, keys) {
  return list.map((row) =>
    Object.fromEntries(keys.map((key, index) => [key, row[index]]))
  );
}

function slider(page, id, value) {
  return page.locator("#" + id).evaluate((input, v) => {
    input.value = v;
    input.dispatchEvent(new Event("input", { bubbles: true }));
  }, String(value));
}

async function chooseNight(page, day) {
  await page.locator("#night").fill(day);
  await page.locator("#night").dispatchEvent("change");
  await page.locator("#satelliteContent").waitFor({ state: "visible" });
}

async function chooseSystem(page, system) {
  await page.locator(`[data-system="${system}"]`).click();
  await page.locator("#satelliteContent").waitFor({ state: "visible" });
  await page.locator('#parentPhoto[src^="data:"]').waitFor();
}

function screenshot(page, name, selector = null) {
  if (!shots) return;
  const options = { path: `${shots}/${name}.png` };
  return selector
    ? page.locator(selector).screenshot(options)
    : page.screenshot(options);
}

async function waitPhoto(page, sky = false) {
  const photo = page.locator(sky ? "#planetPortrait" : "#parentPhoto");
  await photo.waitFor();
  await photo.evaluate((image) => image.decode());
  return photo.getAttribute("src");
}

async function confirmMoonEvents(page) {
  const site = "se-qld", year = 2027;
  await chooseSystem(page, "Jupiter");
  const metadata = await read(page, site, year, "satellite-systems.json");
  const monthly = await read(page, site, year, "satellite-jupiter-02.json.gz");
  const allEvents = await read(page, site, year, "satellite-events.json.gz");
  const lookup = rows(allEvents.events, allEvents.fields);
  const night = Date.parse("2027-02-10T12:00:00+10:00");
  const globalStart = Date.parse(monthly.start_utc);
  const start = (night - globalStart) / (monthly.step_seconds * 1000);
  await chooseNight(page, "2027-02-10");
  const fields = metadata.systems.jupiter.moon_fields;
  const east = fields.indexOf("east_arcsec");
  const north = fields.indexOf("north_arcsec");
  const offset = (value, positive, negative) =>
    Math.abs(value) < .005
      ? "0.00″"
      : `${Math.abs(value).toFixed(2)}″ ${value > 0 ? positive : negative}`;
  for (const [name, track] of Object.entries(monthly.moons)) {
    const cells = page.locator("#moonTable tr").filter({ hasText: name })
      .locator("td");
    for (const minutes of [720, 725]) {
      await slider(page, "satTime", minutes);
      const ratio = (minutes - 720) / (monthly.step_seconds / 60);
      const sample = (field) => {
        const a = track[start + Math.floor(ratio)][field];
        const b = track[start + Math.ceil(ratio)][field];
        return a + (b - a) * (ratio % 1);
      };
      await cells.nth(1).filter({ hasText: offset(sample(east), "E", "W") })
        .waitFor();
      assert.equal(
        await cells.nth(2).textContent(),
        offset(sample(north), "N", "S"),
      );
    }
  }
  for (const type of ["transit", "occultation", "total_eclipse"]) {
    const event = lookup.find((row) =>
      row.system === "Jupiter" && row.event === type &&
      Date.parse(row.start_utc) > night &&
      Date.parse(row.start_utc) < night + 23.5 * 3600000
    );
    assert(event, type);
    assert.equal(
      (Date.parse(event.start_latest_utc) -
        Date.parse(event.start_earliest_utc)) / 1000,
      metadata.contact_bracket_seconds,
    );
    const active = 720 +
      5 * Math.ceil((Date.parse(event.start_utc) - night) / 300000);
    await slider(page, "satTime", active - 5);
    const label = type === "occultation" ? "occultation · behind jupiter" : type.replaceAll("_", " ");
    await page.waitForFunction(
      ([moon, label]) =>
        [...document.querySelectorAll("#satEventList tbody tr")]
          .some((row) =>
            row.cells[0].textContent === moon &&
            row.cells[1].textContent.toLowerCase() === label
          ),
      [event.moon, label],
    );
    await slider(page, "satTime", active);
    await page.waitForFunction(
      ([moon, label]) =>
        [...document.querySelectorAll("#satEventList tbody tr")]
          .some((row) =>
            row.cells[0].textContent === moon &&
            row.cells[1].textContent.toLowerCase() === label + " · active"
          ),
      [event.moon, label],
    );
  }
  console.log(
    "[browser] Published offsets sampled and interpolated, and three refined event transitions",
  );
}

async function verifyGeometry(page) {
  const report = await page.evaluate(async (root) => {
    const data = await import(new URL("assets/planetary/data.js", root).href);
    const render = await import(
      new URL("assets/planetary/renderer.js", root).href
    );
    const edition = {
      site: "se_qld",
      year: 2027,
      zone: "Australia/Brisbane",
      path: new URL("sites/se-qld/2027/", root),
    };
    const profiles = await render.getProfiles();
    const grs = await data.readGrs(edition);
    const candidates = [15, -15, 72, -72].map((delta) => {
      const requested = grs.track_fields.indexOf("spot_delta_west_deg");
      const visible = grs.track_fields.indexOf("earth_facing");
      return grs.track.findIndex((row) =>
        row[visible] && Math.abs(row[requested] - delta) < 2
      );
    });
    const pixels = (system, geometry) => {
      const canvas = document.createElement("canvas");
      canvas.width = canvas.height = 384;
      render.renderTexturedPlanet(canvas, system, geometry, profiles);
      return canvas.getContext("2d").getImageData(0, 0, 384, 384).data;
    };
    const report = [];
    for (const index of candidates) {
      const instant = Date.parse(grs.start_utc) +
        grs.step_seconds * 1000 * index;
      const date = data.observingDate(instant, edition.zone);
      const night = await data.satelliteNight(edition, "Jupiter", date);
      const geometry = data.planetGeometry(night, instant, grs);
      if (!geometry.spot) {
        throw Error("Expected a published Earth-facing event");
      }
      const raw = Object.fromEntries(
        grs.track_fields.map((key, i) => [key, grs.track[index][i]]),
      );
      const scale = 384 / render.portraitWidth("Jupiter") /
        geometry.equatorial_diameter_arcsec;
      const x = 192 - raw.east_arcsec * scale,
        y = 192 - raw.north_arcsec * scale;
      const withSpot = pixels("Jupiter", geometry);
      const bands = pixels("Jupiter", { ...geometry, spot: undefined });
      let weight = 0, sumX = 0, sumY = 0;
      for (let pixel = 0; pixel < 384 * 384; pixel++) {
        const change = [0, 1, 2].reduce(
          (sum, c) =>
            sum + Math.abs(withSpot[pixel * 4 + c] - bands[pixel * 4 + c]),
          0,
        );
        sumX += (pixel % 384 + .5) * change;
        sumY += (Math.floor(pixel / 384) + .5) * change;
        weight += change;
      }
      report.push(Math.hypot(sumX / weight - x, sumY / weight - y));
    }
    if (
      data.grsAt(grs, Date.parse(grs.model.valid_until_utc), "2027-06-01").valid
    ) {
      throw Error("Forecast survived its expiry");
    }
    const angle = data.interpolate([[359], [1]], ["pa"], "pa", 0.5, true);
    const nullAngle = data.interpolate(
      [[359], [null]],
      ["pa"],
      "pa",
      0.5,
      true,
    );
    const saturnNight = await data.satelliteNight(
      edition,
      "Saturn",
      "2027-07-10",
    );
    const saturn = data.planetGeometry(
      saturnNight,
      saturnNight.startUtc + 3600000,
      null,
    );
    const actual = pixels("Saturn", saturn);
    const edge = pixels("Saturn", {
      ...saturn,
      observer_planetocentric_lat_deg: 0,
    });
    const altered = {
      ...saturn,
      observer_planetocentric_lat_deg: 15,
      sun_planetocentric_lat_deg: -15,
    };
    const unlit = pixels("Saturn", altered);
    const lit = pixels("Saturn", {
      ...altered,
      sun_planetocentric_lat_deg: 15,
    });
    const opacity = (rgba) =>
      rgba.reduce((count, alpha, i) => count + (i % 4 === 3 && alpha > 0), 0);
    const changes = (a, b) =>
      a.reduce((count, v, i) => count + (v !== b[i]), 0);
    return {
      report,
      angle,
      nullAngle,
      actualOpening: saturn.observer_planetocentric_lat_deg,
      actualFace: render.ringFace(saturn),
      actualRingPixels: opacity(actual) - opacity(edge),
      diagnosticFace: render.ringFace(altered),
      ringColourDifferences: changes(unlit, lit),
    };
  }, target.href);
  assert(
    report.report.every((value) => value !== null && value < 9),
    JSON.stringify(report),
  );
  assert.equal(report.angle, 360);
  assert.equal(report.nullAngle, null);
  assert(report.actualOpening < 0 && report.actualFace === "lit");
  assert(report.actualRingPixels > 100 && report.diagnosticFace === "unlit");
  assert(report.ringColourDifferences > 100);
  console.log(
    "[browser] Projected GRS centres against published offsets (pixels):",
    report.report.map((value) => value.toFixed(2)).join(", "),
  );
  console.log(
    "[browser] Real negative Saturn opening plus edge-on, positive and unlit diagnostics passed",
  );
}

(async () => {
  if (shots) mkdirSync(shots, { recursive: true });
  const browser = await chromium.launch(
    process.env.CHROMIUM ? { executablePath: process.env.CHROMIUM } : {},
  );
  try {
    const context = await browser.newContext({
      viewport: { width: 1440, height: 1000 },
    });
    const page = await context.newPage();
    const errors = [];
    page.on("pageerror", (error) => errors.push(error.message));
    for (const year of [2026, 2027]) {
      for (const site of slugs) {
        await page.goto(planner(site, year));
        await page.locator("#visibility").waitFor();
        const published = await read(
          page,
          site,
          year,
          "planetary-nights-index.json.gz",
        );
        assert.equal(published.site, site.replaceAll("-", "_"));
        const all = rows(published.summaries, published.summary_fields);
        for (const name of planets) {
          const row = all.find((item) =>
            item.planet === name.toLowerCase() &&
            item.observing_date === `${year}-02-10`
          );
          assert(row);
          await page.locator(`[data-planet="${name}"]`).click();
          const metrics = await page.locator("#planetFacts dd")
            .allTextContents();
          assert.equal(
            metrics[0],
            row.best_altitude_deg === null
              ? "—"
              : row.best_altitude_deg.toFixed(1) + "°",
            `${site} ${year} ${name}`,
          );
          if (row.best_time_local) {
            assert.equal(
              await page.locator("#planetFacts time").getAttribute("datetime"),
              row.best_time_local,
            );
          }
        }
        const noBest = all.find((row) => row.best_altitude_deg === null);
        await page.locator(
          `[data-planet="${
            planets.find((n) => n.toLowerCase() === noBest.planet)
          }"]`,
        ).click();
        await page.getByLabel("Selected date").fill(noBest.observing_date);
        assert.equal(
          await page.locator("#planetFacts dd").first().textContent(),
          "—",
        );
        assert.equal(await page.locator("#skyLink").isVisible(), false);

        const actual = published.months.length;
        assert.equal(actual, 12);
        await chooseSystem(page, "Saturn");
        for (const date of [`${year}-01-01`, `${year}-02-01`, `${year}-12-31`]) {
          await page.getByLabel("Selected date").fill(date);
          await page.locator("#planetNightPlot polyline").waitFor();
          await chooseNight(page, date);
          assert.equal(
            await page.locator("#satTime").getAttribute("max"),
            "2160",
          );
          await slider(page, "satTime", 2160);
          await page.waitForFunction(() =>
            document.querySelector("#timeLabel").textContent.includes("12:00")
          );
        }
        await slider(page, "satTime", 1440);
        await page.waitForFunction(() => {
          const params = new URL(document.querySelector("#satSkyLink").href).searchParams;
          return params.has("edition") && params.get("time") === "00:00";
        });
        const rollover = new URL(
          await page.locator("#satSkyLink").getAttribute("href"),
        );
        assert.equal(rollover.searchParams.get("date"), `${year + 1}-01-01`);
        assert.equal(rollover.searchParams.get("object"), "Saturn");
        if (site === "se-qld" && year === 2026) {
          const photo = await waitPhoto(page);
          const otherEdition = await context.newPage();
          await otherEdition.goto(rollover.href);
          assert.equal(portraitHash(await waitPhoto(otherEdition, true)), portraitHash(photo));
          await otherEdition.close();
          console.log("[browser] Saturn follows the planner across the edition boundary");
        }
        console.log(
          `[browser] ${site} ${year}: seven annual values, null interval, boundary and closing samples`,
        );
      }
    }

    await page.goto(planner("southern-tasmania", 2027));
    await page.locator("#satelliteContent").waitFor();
    await chooseNight(page, "2027-04-03");
    assert.equal(await page.locator("#satTime").getAttribute("max"), "2220");
    const start = Date.parse("2027-04-03T12:00:00+11:00");
    for (const offset of ["+11:00", "+10:00"]) {
      const instant = Date.parse("2027-04-04T02:30:00" + offset);
      await slider(page, "satTime", 720 + (instant - start) / 60000);
      await page.waitForFunction(
        (offset) =>
          document.querySelector("#timeLabel").textContent.includes(
            "02:30 UTC" + offset,
          ),
        offset,
      );
      const link = new URL(
        await page.locator("#satSkyLink").getAttribute("href"),
      );
      assert.equal(link.searchParams.get("offset"), offset);
      assert.equal(link.searchParams.get("date"), "2027-04-04");
    }
    await chooseNight(page, "2027-10-02");
    assert.equal(await page.locator("#satTime").getAttribute("max"), "2100");
    console.log(
      "[browser] Hobart 25-hour and 23-hour nights and both occurrences of 02:30",
    );

    await page.goto(planner("se-qld", 2027));
    await page.locator("#satelliteContent").waitFor();
    await page.locator("#timeMode").click();
    assert.equal(
      await page.locator("#timeMode").getAttribute("aria-pressed"),
      "true",
    );
    const annual = page.locator("#annual");
    const headerDate = page.getByLabel("Selected date");
    const datePreview = page.locator("#annualDatePreview");
    assert.equal(await page.getByRole("slider", { name: "Scroll through year" }).count(), 0);
    assert.equal(await page.locator("#visibility .section-head input[type=date]").count(), 1);
    assert.equal(await page.locator("#visibility input[type=range]").count(), 0);
    assert.equal(await headerDate.inputValue(), "2027-02-10");
    assert.equal(await page.locator("#annualZone").textContent(), "AEST");
    await annual.scrollIntoViewIfNeeded();
    let plot = await annual.boundingBox();
    const dot = await page.locator("#selPoint").boundingBox();
    await page.mouse.move(dot.x + dot.width / 2, dot.y + dot.height / 2);
    await page.mouse.down();
    await page.mouse.move(dot.x + dot.width / 2 + plot.width / 8, dot.y + dot.height / 2, { steps: 5 });
    await datePreview.waitFor({ state: "visible" });
    const draggedDate = await headerDate.inputValue();
    assert.notEqual(draggedDate, "2027-02-10");
    const label = new Intl.DateTimeFormat("en-AU", {
      day: "numeric", month: "short", year: "numeric", timeZone: "UTC",
    }).format(new Date(draggedDate + "T00:00:00Z"));
    assert.equal(await datePreview.textContent(), label);
    assert.equal(await page.locator("#planetTitle").textContent(), "Jupiter");
    await page.mouse.up();
    await datePreview.waitFor({ state: "hidden" });

    await page.getByRole("button", { name: "Zoom in" }).click();
    await annual.scrollIntoViewIfNeeded();
    plot = await annual.boundingBox();
    const dateBeforePan = await headerDate.inputValue();
    const rangeBeforePan = await page.locator("#range").textContent();
    await page.mouse.move(plot.x + plot.width * .85, plot.y + plot.height * .8);
    await page.mouse.down();
    await page.mouse.move(plot.x + plot.width * .2, plot.y + plot.height * .8, { steps: 5 });
    await page.mouse.up();
    assert.notEqual(await page.locator("#range").textContent(), rangeBeforePan);
    assert.equal(await headerDate.inputValue(), dateBeforePan);
    await page.locator("#selPoint").waitFor({ state: "hidden" });
    await headerDate.focus();
    assert.equal(await headerDate.evaluate(input => document.activeElement === input), true);
    await headerDate.fill("2027-01-01");
    await page.locator("#selPoint").waitFor({ state: "visible" });
    assert.equal(await headerDate.inputValue(), "2027-01-01");
    assert.match(await page.locator("#range").textContent(), /^1 Jan/);
    await datePreview.waitFor({ state: "hidden" });
    await headerDate.fill("2026-12-31");
    assert.equal(await headerDate.evaluate(input => input.validity.rangeUnderflow), true);
    await page.getByRole("button", { name: "Zoom in" }).focus();
    assert.equal(await headerDate.inputValue(), "2027-01-01");
    await page.getByRole("button", { name: "Full year" }).click();
    console.log("[browser] Annual date handle, bounded header date picker and independent zoomed panning");
    assert.equal(await page.locator("#optMag").textContent(), "211.7×");
    assert.equal(await page.locator("#optTrue").textContent(), "13.61′");
    await page.locator("#openOptics").click();
    await page.locator("#eyepieceFL").selectOption("8");
    await page.locator("#doneOptics").click();
    assert.equal(await page.locator("#optMag").textContent(), "635.0×");
    assert.equal(await page.locator("#optTrue").textContent(), "6.43′");
    await page.locator("#openOptics").click();
    await page.locator("#resetOptics").click();
    await page.locator("#doneOptics").click();
    await page.locator("#openOptics").click();
    await page.locator("#scopeFL").fill("1800");
    await page.locator("#fieldMode").selectOption("system");
    await page.locator("#doneOptics").click();
    assert.equal(await page.locator("#optMag").textContent(), "187.5×");
    assert.match(
      await page.locator("#fieldScale").textContent(),
      /full-system/,
    );
    await page.locator("#openOptics").click();
    await page.locator("#resetOptics").click();
    await page.locator("#doneOptics").click();
    await page.locator("#showMoonLabels").uncheck();
    assert.equal(await page.locator("#fieldPlot .field-label").count(), 0);
    await page.locator("#showMoonLabels").check();
    for (const value of ["invert", "mirror", "sky"]) {
      await page.locator("#orientation").selectOption(value);
      assert.equal(await page.locator("#fullOrientation").inputValue(), value);
    }
    await page.locator('#fieldPlot [data-object="Jupiter"]').focus();
    await page.keyboard.press("Enter");
    await page.locator("#objectPop").waitFor();
    await page.keyboard.press("Enter");
    await page.locator("#referenceDialog[open]").waitFor();
    await page.keyboard.press("Escape");
    await page.locator("#expandEyepiece").click();
    await page.locator("#fullEyepieceControls").waitFor();
    await page.locator("#expandEyepiece").click();
    await page.locator("#fullEyepieceControls").waitFor({ state: "hidden" });

    for (const system of systems) {
      await chooseSystem(page, system);
      await chooseNight(page, "2027-02-10");
      await page.locator('#parentPhoto[src^="data:"]').waitFor();
      const expected = await waitPhoto(page);
      assert.equal(
        portraitHash(await page.locator("#fieldPlot image").getAttribute("href")),
        portraitHash(expected),
      );
      const link = await page.locator("#satSkyLink").getAttribute("href");
      await screenshot(page, `planner-${system.toLowerCase()}`, ".sat-layout");
      const sky = await context.newPage();
      await sky.goto(link);
      await sky.locator('#planetPortrait[src^="data:"]').waitFor();
      assert.equal(
        portraitHash(await waitPhoto(sky, true)),
        portraitHash(expected),
        "same instant and geometry",
      );
      assert.equal(
        await sky.locator("#planetImageLabel").textContent(),
        "Simulated view at the selected time",
      );
      await sky.locator("#next").click();
      await sky.waitForFunction((old) => {
        const img = document.querySelector("#planetPortrait");
        return !img.hidden && img.src !== old;
      }, expected);
      await screenshot(sky, `sky-${system.toLowerCase()}`, ".obj-heading");
      await sky.close();
      console.log(
        `[browser] ${system}: eyepiece, planner and sky agree, then portrait changes with sky time`,
      );
    }
    await confirmMoonEvents(page);
    const liveSky = await context.newPage();
    await liveSky.clock.install({ time: new Date("2027-02-13T12:00:00Z") });
    const initialSkyURL = new URL(
      "sky/index.html?date=2027-02-10&time=22:00&offset=%2B10:00&object=Jupiter",
      edition("se-qld", 2027),
    );
    await liveSky.goto(initialSkyURL.href);
    const initialPhoto = await waitPhoto(liveSky, true);
    await liveSky.locator("#now").click();
    await liveSky.waitForFunction((previous) => {
      const image = document.querySelector("#planetPortrait");
      return !image.hidden && image.src !== previous;
    }, initialPhoto);
    const livePhoto = await waitPhoto(liveSky, true);
    await liveSky.locator("#play").click();
    await liveSky.clock.fastForward(650);
    await liveSky.locator("#play").click();
    await liveSky.waitForFunction((previous) => {
      const image = document.querySelector("#planetPortrait");
      return !image.hidden && image.src !== previous;
    }, livePhoto);
    await liveSky.locator("#site").selectOption("southern_tasmania");
    await liveSky.locator("#planetPortrait").waitFor();
    await liveSky.getByLabel("Observing date").fill("2026-02-10");
    await liveSky.waitForFunction(() => document.querySelector("#date-year").value === "2026");
    await liveSky.locator("#planetPortrait").waitFor();
    await liveSky.close();
    console.log(
      "[browser] Jupiter refreshes for Now, playback, site and edition changes",
    );

    await verifyGeometry(page);

    const failures = await browser.newContext();
    await failures.route("**/jupiter-grs.json.gz", (route) => route.abort());
    await failures.route(
      "**/satellite-saturn-02.json.gz",
      (route) => route.abort(),
    );
    const fallback = await failures.newPage();
    const skyURL = new URL(
      "sky/index.html?date=2027-02-10&time=22:00&offset=%2B10:00&object=Jupiter",
      edition("se-qld", 2027),
    );
    await fallback.goto(skyURL.href);
    await fallback.locator("#planetPortrait").waitFor();
    await fallback.locator('[data-panel="find"]').click();
    await fallback.locator("#search").fill("Saturn");
    await fallback.locator("#find").click();
    await fallback.locator("#objName").filter({ hasText: "Saturn" }).waitFor();
    assert.equal(await fallback.locator("#mediaImage").isVisible(), true);
    assert.equal(await fallback.locator("#planetPortrait").isVisible(), false);
    assert.equal(
      await fallback.locator("#planetImageLabel").textContent(),
      "Archival image",
    );
    await failures.close();

    const interrupted = await browser.newContext();
    let finishGeometry;
    const geometryHeld = new Promise((resolve) => { finishGeometry = resolve; });
    await interrupted.route("**/satellite-jupiter-02.json.gz", async (route) => {
      await geometryHeld;
      await route.continue();
    });
    const switching = await interrupted.newPage();
    const requested = switching.waitForRequest("**/satellite-jupiter-02.json.gz");
    await switching.goto(skyURL.href);
    await requested;
    assert.equal(await switching.locator("#planetImageLabel").textContent(), "Archival image");
    await switching.locator('[data-panel="find"]').click();
    await switching.locator("#search").fill("Neptune");
    await switching.locator("#find").click();
    await switching.locator("#objName").filter({ hasText: "Neptune" }).waitFor();
    const geometryReleased = switching.waitForResponse("**/satellite-jupiter-02.json.gz");
    finishGeometry();
    const released = await geometryReleased;
    assert.equal(await released.finished(), null);
    assert.equal(await switching.locator("#planetPortrait").isVisible(), false);
    assert.match(await switching.locator("#mediaImage").getAttribute("src"), /neptune/);
    await interrupted.close();

    const decoding = await browser.newContext();
    await decoding.addInitScript(() => {
      const decode = HTMLImageElement.prototype.decode;
      HTMLImageElement.prototype.decode = function () {
        if (this.id !== "planetPortrait") return decode.call(this);
        window.planetDecodeAttempted = true;
        return Promise.reject(new Error("Simulated image decode failure"));
      };
    });
    const decodeFailure = await decoding.newPage();
    await decodeFailure.goto(skyURL.href);
    await decodeFailure.waitForFunction(() => window.planetDecodeAttempted);
    assert.equal(await decodeFailure.locator("#planetImageLabel").textContent(), "Archival image");
    assert.equal(await decodeFailure.locator("#planetPortrait").isVisible(), false);
    assert.equal(await decodeFailure.locator("#mediaImage").isVisible(), true);
    await decoding.close();
    console.log("[browser] Slow data after an object switch and forced image decode failure");

    await page.setViewportSize({ width: 390, height: 844 });
    const theme = await page.locator("html").getAttribute("data-theme");
    await page.locator("[data-theme-toggle]").click();
    assert.notEqual(await page.locator("html").getAttribute("data-theme"), theme);
    if (await page.locator("html").getAttribute("data-theme") !== "dark") {
      await page.locator("[data-theme-toggle]").click();
    }
    assert.equal(await page.locator("html").getAttribute("data-theme"), "dark");
    assert(
      await page.evaluate(() =>
        document.documentElement.scrollWidth <= innerWidth
      ),
    );
    await screenshot(page, "planner-mobile-dark", "#satellites");
    await page.locator("#expandEyepiece").evaluate((button) => {
      button.closest("#eyepiecePanel").requestFullscreen = undefined;
    });
    await page.locator("#expandEyepiece").click();
    await page.locator("#fullEyepieceControls").waitFor();
    assert.equal(await page.evaluate(() => document.fullscreenElement), null);
    await page.keyboard.press("Escape");
    await page.locator("#fullEyepieceControls").waitFor({ state: "hidden" });
    assert.deepEqual(errors, []);
    console.log("[browser] Desktop and mobile optics, object controls, themes and fullscreen fallback passed");
  } finally {
    await browser.close();
  }
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
