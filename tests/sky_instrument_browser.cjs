const assert = require("node:assert/strict");
const fs = require("node:fs");
const { chromium } = require("playwright");

const root = new URL(process.env.TARGET || "http://127.0.0.1:8767/");
const sky = new URL("sites/se-qld/2026/sky/?date=2026-11-29&time=21:55&object=Neptune", root);
const screens = process.env.SCREENSHOTS;

async function capture(page, name) {
  if (!screens) return;
  fs.mkdirSync(screens, { recursive: true });
  await page.screenshot({ path: `${screens}/${name}.png` });
}

function sameGeometry(before, after) {
  for (const selector of Object.keys(before)) {
    for (const coordinate of ["x", "y", "width", "height"]) {
      assert.ok(
        Math.abs(before[selector][coordinate] - after[selector][coordinate]) <= .75,
        `${selector} ${coordinate}: ${before[selector][coordinate]} → ${after[selector][coordinate]}`,
      );
    }
  }
}

async function openTool(page, name) {
  await page.locator(`.tool[data-panel="${name}"]`).click();
  await page.locator(`#panel-${name}`).waitFor();
}

async function ready(page) {
  await page.goto(sky.href);
  await page.locator("#alt").filter({ hasText: /°/ }).waitFor({ state: "attached" });
  await page.evaluate(() => document.fonts.ready);
}

(async () => {
  const browser = await chromium.launch();
  try {
    for (const [width, height] of [[1920, 1080], [1440, 900], [1280, 800], [1024, 768], [844, 390]]) {
      const page = await browser.newPage({ viewport: { width, height }, colorScheme: "dark", deviceScaleFactor: 2 });
      const errors = [];
      page.on("pageerror", (error) => errors.push(error.message));
      await ready(page);
      const geometry = () => page.evaluate(() => Object.fromEntries(
        ["#sky", ".workbench > .side", "#timeReadout", ".toolstrip", ".site-footer"].map((selector) => {
          const element = document.querySelector(selector);
          return [selector, element.getBoundingClientRect().toJSON()];
        }),
      ));
      await page.waitForFunction(() => {
        const canvas = document.querySelector("#sky");
        return canvas.width === Math.round(canvas.getBoundingClientRect().width * devicePixelRatio);
      });
      const before = await geometry();
      const chart = before["#sky"];
      const sidebar = before[".workbench > .side"];
      assert.ok(chart.x + chart.width < sidebar.x && chart.y + chart.height <= height + 1);
      assert.equal(Math.round(chart.width * 2), await page.locator("#sky").evaluate((canvas) => canvas.width));
      assert.equal(await page.locator("#clock-display").innerText(), "21:55");
      assert.equal(await page.locator("#time").isVisible(), true);
      assert.notEqual(await page.locator(".workbench > .side").evaluate((node) => getComputedStyle(node).borderLeftWidth), "0px");
      if (width === 1440) await capture(page, "desktop-objects");
      if (width === 844) await capture(page, "mobile-landscape");

      for (const panel of ["find", "layers", "object", "more"]) {
        await openTool(page, panel);
        sameGeometry(before, await geometry());
        assert.equal(await page.locator("#panelHost").evaluate((node) => node.scrollTop), 0);
      }

      await openTool(page, "find");
      await page.locator("#search").fill("Siri");
      await page.getByRole("option", { name: /^Sirius/ }).waitFor();
      sameGeometry(before, await geometry());
      if (width === 1440) {
        await page.getByRole("option", { name: /^Sirius/ }).click();
        await page.locator("#objName").filter({ hasText: "Sirius" }).waitFor();
        await page.evaluate(() => {
          const description = document.querySelector("#objType");
          description.append(" • Descriptive catalogue information".repeat(80));
          const list = document.querySelector("#bodyList");
          list.closest("details").open = true;
          for (let i = 0; i < 20; i++) list.append(list.firstElementChild.cloneNode(true));
        });
        assert.ok(await page.locator("#panelHost").evaluate((node) => node.scrollHeight > node.clientHeight));
        sameGeometry(before, await geometry());
        await page.locator("#panelHost").evaluate((node) => {
          const longContent = document.createElement("div");
          longContent.style.height = "800px";
          document.querySelector("#panel-object").append(longContent);
          node.style.overflowAnchor = "none";
          node.scrollTop = 150;
        });
        await page.locator("#next").click();
        await page.locator("#clock-display").filter({ hasText: "22:05" }).waitFor();
        assert.equal(await page.locator("#panelHost").evaluate((node) => node.scrollTop), 150);
        await openTool(page, "layers");
        sameGeometry(before, await geometry());
        assert.equal(await page.locator("#panelHost").evaluate((node) => node.scrollTop), 0);
        await capture(page, "desktop-layers");
      }
      assert.deepEqual(errors, []);
      await page.close();
      console.log(`Stable chart, separator, readout, toolbar and footer at ${width} × ${height}`);
    }

    const page = await browser.newPage({ viewport: { width: 390, height: 844 }, colorScheme: "dark", hasTouch: true, isMobile: true, deviceScaleFactor: 2 });
    await ready(page);
    assert.equal(await page.locator("#context-clock").innerText(), "Fixed time · 21:55 AEST");
    const chart = await page.locator("#sky").boundingBox();
    await capture(page, "mobile-portrait");
    const menu = page.getByRole("button", { name: "Site navigation" });
    await menu.click();
    await page.getByRole("navigation", { name: "Primary navigation" }).getByRole("link", { name: "Today", exact: true }).waitFor();
    await menu.click();
    sameGeometry({ chart }, { chart: await page.locator("#sky").boundingBox() });
    for (const panel of ["time", "find", "layers", "more"]) {
      await openTool(page, panel);
      assert.equal(await page.locator("#tool-sheet").evaluate((node) => node.matches(":modal")), true);
      sameGeometry({ chart }, { chart: await page.locator("#sky").boundingBox() });
      if (panel === "time") await capture(page, "mobile-time");
      await page.getByRole("button", { name: "Close panel" }).click();
    }
    await page.locator("#mobileObject").click();
    await page.locator("#objName").filter({ hasText: "Neptune" }).waitFor();
    await page.getByRole("button", { name: "Close panel" }).click();
    await page.locator("#tool-sheet").waitFor({ state: "hidden" });
    await page.evaluate(() => scrollTo(0, 0));

    const cdp = await page.context().newCDPSession(page);
    const touchChart = await page.locator("#sky").boundingBox();
    const centre = { x: touchChart.x + touchChart.width / 2, y: touchChart.y + touchChart.height / 2 };
    const touches = (distance) => [
      { id: 1, x: centre.x - distance, y: centre.y },
      { id: 2, x: centre.x + distance, y: centre.y },
    ];
    await cdp.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: touches(22) });
    await cdp.send("Input.dispatchTouchEvent", { type: "touchMove", touchPoints: touches(58) });
    await cdp.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
    await page.locator("#sky[data-zoomed]").waitFor();
    const magnification = await page.locator("#zoomReadout").innerText();
    const image = () => page.locator("#sky").evaluate(
      (canvas) => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(() => resolve(canvas.toDataURL())))),
    );
    const beforePan = await image();
    await cdp.send("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: [{ id: 1, ...centre }] });
    await cdp.send("Input.dispatchTouchEvent", { type: "touchMove", touchPoints: [{ id: 1, x: centre.x + 35, y: centre.y + 25 }] });
    await cdp.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
    assert.notEqual(await image(), beforePan);
    assert.equal(await page.locator("#zoomReadout").innerText(), magnification);
    await page.getByRole("button", { name: "Reset chart view" }).click();
    assert.equal(await page.locator("#zoomReadout").innerText(), "1×");
    await page.close();
    console.log("Portrait sheets, two-finger zoom and touch pan passed");

    const desktop = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    await ready(desktop);
    const target = await desktop.locator("#sky").evaluate((canvas) => {
      const radians = Math.PI / 180;
      const altitude = parseFloat(document.querySelector("#alt").textContent);
      const azimuth = parseFloat(document.querySelector("#az").textContent) * radians;
      const r = 337 * (90 - altitude) / 90;
      const box = canvas.getBoundingClientRect();
      return {
        x: box.left + (400 - r * Math.sin(azimuth)) * box.width / 800,
        y: box.top + (400 - r * Math.cos(azimuth)) * box.height / 800,
      };
    });
    await openTool(desktop, "find");
    await desktop.locator("#search").fill("Sirius");
    await desktop.locator("#find").click();
    await desktop.mouse.move(target.x, target.y);
    await desktop.mouse.wheel(0, -400);
    await desktop.locator("#sky[data-zoomed]").waitFor();
    await desktop.mouse.click(target.x, target.y);
    await desktop.locator("#objName").filter({ hasText: "Neptune" }).waitFor();
    const zoom = await desktop.locator("#zoomReadout").innerText();
    await desktop.mouse.move(target.x, target.y);
    await desktop.mouse.down();
    await desktop.mouse.move(target.x + 28, target.y + 20, { steps: 5 });
    await desktop.mouse.up();
    await openTool(desktop, "find");
    await desktop.locator("#search").fill("Sirius");
    await desktop.locator("#find").click();
    await desktop.mouse.click(target.x + 28, target.y + 20);
    await desktop.locator("#objName").filter({ hasText: "Neptune" }).waitFor();
    await desktop.locator("#next").click();
    assert.equal(await desktop.locator("#zoomReadout").innerText(), zoom);
    assert.equal(await desktop.locator("#clock-display").innerText(), "22:05");
    await desktop.close();
    console.log("Pointer-anchored zoom, drag, hit-testing and view retention passed");
  } finally {
    await browser.close();
  }
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
