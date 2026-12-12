// Run with Node and Playwright from the repository root. All network requests are intercepted.
// Set GOATCOUNTER_JS to an offline copy of count.js to exercise the hosted client as well.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { chromium } = require("playwright");
const base = "https://chipsncode.com/nabhastala/";
const edition = "sites/se-qld/2027/";
const endpoint = "https://nabhastala.goatcounter.com/count";
const stub = `
  goatcounter.get_data = v => ({p:v.path, e:v.event, q:location.search});
  goatcounter.count = v => navigator.sendBeacon(
    document.querySelector("[data-goatcounter]").dataset.goatcounter + "?" +
    new URLSearchParams(goatcounter.get_data(v)));
  if (!goatcounter.no_onload) goatcounter.count({path:location.pathname});
`;

async function run(browser) {
  const page = await browser.newPage({serviceWorkers:"block",hasTouch:true});
  page.setDefaultTimeout(6000);
  const hits = [], errors = [];
  let loads = 0, blocked = false, delay;
  page.on("pageerror", err => { errors.push(err.message); console.error(err.message); });
  await page.route("**/*", async route => {
    const url = new URL(route.request().url());
    if (url.href === "https://gc.zgo.at/count.js") {
      loads++;
      if (delay) await delay;
      if (blocked) return route.abort();
      const body = process.env.GOATCOUNTER_JS ? fs.readFileSync(process.env.GOATCOUNTER_JS) : stub;
      return route.fulfill({body, contentType:"application/javascript"});
    }
    if (url.href.startsWith(endpoint + "?")) {
      const q = url.searchParams;
      if (q.has("q") || /secret|[?#]/.test(q.get("p")) || url.href.includes("secret")) errors.push(url.href);
      hits.push(q.get("p"));
      return route.fulfill({status:204});
    }
    if (!["chipsncode.com", "preview.invalid"].includes(url.hostname) ||
        !url.pathname.startsWith("/nabhastala/")) return route.abort();
    const relative = url.pathname.slice("/nabhastala/".length);
    const file = path.join("site", relative, relative.endsWith("/") || !relative ? "index.html" : "");
    if (!fs.existsSync(file) || file.endsWith(".pdf")) return route.abort();
    return route.fulfill({path:file});
  });
  async function expect(...expected) {
    for (let i=0; hits.length < expected.length && i<40; i++) await page.waitForTimeout(50);
    await page.waitForTimeout(80);
    assert.deepEqual(hits.splice(0), expected);
  }
  async function visit(route) {
    console.log("Checking", route || "home");
    await page.goto(base + route + "?test=secret");
    await expect("/nabhastala/" + route.replace(/index.html$/, ""));
  }
  const click = selector => page.locator(selector).first().click();
  async function privacy(direct) {
    const trigger = page.locator(direct ? "#privacy-link" : "#sourcesLink");
    await trigger.focus();
    await page.keyboard.press("Enter");
    await page.locator("#privacy-title").waitFor({state:"visible"});
    assert.equal(await page.locator("#privacy-title").evaluate(el => {
      const box = el.closest("dialog, #privacy");
      return box.scrollWidth <= box.clientWidth + 1;
    }), true);
    if (direct) {
      await page.locator('#privacy a[href="#privacy-link"]').press("Enter");
      await page.locator("#privacy").waitFor({state:"hidden"});
    } else await page.keyboard.press("Escape");
    await expect(direct ? "home/open/privacy" : "se-qld/2027/annual/open/sources");
  }

  await visit("");
  await privacy(true);
  await click("[data-theme-toggle]");
  await expect("home/theme/light");
  await visit(edition + "index.html");
  await privacy(false);
  const current = await page.locator('button[data-month][aria-pressed="true"]').getAttribute("data-month");
  const other = current === "2" ? "3" : "2";
  await click('button[data-month="' + current + '"]');
  await click('button[data-month="' + other + '"]');
  await expect("se-qld/2027/annual/compare/0" + other);
  await page.selectOption("[data-edition-year]", "2026");
  await page.waitForURL("**/sites/se-qld/2026/**");
  await expect("se-qld/2027/annual/switch/se-qld/2026","/nabhastala/sites/se-qld/2026/");
  await visit(edition + "months/08.html");
  await click('button[data-night][aria-pressed="false"]');
  await click("#night-planets summary");
  await expect("se-qld/2027/months/08/night/calendar", "se-qld/2027/months/08/open/night-planets");
  await visit(edition + "data/");
  await page.fill("#search","secret");
  await page.locator("#search").blur();
  await click("#reset");
  await page.locator("[data-shard]").first().selectOption("2");
  await click(".data-row:has([data-shard]) .file-link");
  await expect("se-qld/2027/data/search/empty","se-qld/2027/data/reset",
    "se-qld/2027/data/file-month/planetary-night-tracks/03","se-qld/2027/data/download/planetary-nights-03.json.gz");
  await visit(edition + "planetary-observing/");
  await click('[data-planet="Saturn"]');
  await click("#satJump");
  await click("#openOptics");
  await expect("se-qld/2027/planetary-observing/planet/saturn",
    "se-qld/2027/planetary-observing/satellites/jump/saturn","se-qld/2027/planetary-observing/optics/open");
  await visit(edition + "galactic-centre/");
  await page.waitForSelector("#time:enabled");
  await click('[data-mode="moon"]');
  await click("#zoomIn");
  await page.locator("#night").press("ArrowRight");
  await expect("se-qld/2027/galactic-centre/mode/moon","se-qld/2027/galactic-centre/view/zoom-in",
    "se-qld/2027/galactic-centre/time/chart");
  console.log("Checking a completed drag and a cancelled drag");
  const night = page.locator("#night");
  await night.scrollIntoViewIfNeeded();
  const box = await night.boundingBox();
  for (const cancel of [false,true]) {
    await page.mouse.move(box.x+box.width*.3,box.y+30);
    await page.mouse.down();
    await page.mouse.move(box.x+box.width*.7,box.y+30,{steps:8});
    if (cancel) await night.dispatchEvent("pointercancel",{pointerId:1,isPrimary:true});
    await page.mouse.up();
    if (cancel) await expect();
    else await expect("se-qld/2027/galactic-centre/time/chart");
  }
  await visit(edition + "sky/");
  await page.waitForFunction(() => !document.querySelector("#site").disabled);
  await page.selectOption("#site","malabar_coast");
  await page.waitForFunction(() => location.search.includes("malabar_coast"));
  const year = await page.inputValue("#date-year");
  await click('[data-panel="layers"]');
  await click("#grid");
  await click('[data-panel="find"]');
  await page.fill("#search","Saturn");
  await page.locator("#search").press("Enter");
  await expect("se-qld/2027/sky/switch/malabar-coast/" + year,
    "malabar-coast/"+year+"/sky/panel/layers","malabar-coast/"+year+"/sky/layer/grid/off",
    "malabar-coast/"+year+"/sky/panel/find","malabar-coast/"+year+"/sky/object/search/saturn");
  const sky = "malabar-coast/"+year+"/sky/";
  console.log("Checking zoom bursts, repeated choices and a change of year");
  await page.locator("#sky").evaluate(canvas => {
    for (let i=0;i<8;i++) canvas.dispatchEvent(new WheelEvent("wheel",{deltaY:-4,cancelable:true}));
  });
  await expect(sky+"view/zoom-in");
  await page.locator("#sky").press("0");
  await click('[data-panel="layers"]');
  await click("#grid");
  await click("#grid");
  await expect(sky+"view/reset",sky+"panel/layers",sky+"layer/grid/on",sky+"layer/grid/off");
  const otherYear = year === "2027" ? "2026" : "2027";
  await page.fill("#date",otherYear+"-06-01");
  await click("#play");
  await page.waitForTimeout(650);
  await click("#play");
  const switched = "malabar-coast/"+otherYear+"/sky/";
  await expect(sky+"date/"+otherYear,switched+"playback/start",switched+"playback/pause");
  await visit("sites/se-qld/");
  await page.selectOption("#year","2026");
  await expect("se-qld/today/archive/2026");
  await page.setViewportSize({width:375,height:740});
  await page.emulateMedia({colorScheme:"dark"});
  await visit("");
  await privacy(true);
  await visit(edition);
  await privacy(false);
  for (const variant of ["standard","photo"]) {
    await visit(edition+"field-editions/nabhastala-2027-se-qld-field-edition"+(variant==="photo"?"-photo":"")+".html");
    await click("#privacy-link");
    await click('#privacy a[href="#privacy-link"]');
    await click("a[download]");
    const prefix = "se-qld/2027/field-editions/"+variant;
    await expect(prefix+"/open/privacy",prefix+"/download-pdf");
  }
  console.log("Checking actions during slow loading");
  let release;
  delay = new Promise(resolve => { release=resolve; });
  await page.goto(base+edition, {waitUntil:"domcontentloaded"});
  await page.locator(".annual-events-disclosure").tap();
  await expect();
  release();
  await expect("/nabhastala/sites/se-qld/2027/","se-qld/2027/annual/highlights/expand");
  delay = null;
  console.log("Checking silent preview and blocked analytics");
  const previous = loads;
  await page.goto("https://preview.invalid/nabhastala/");
  assert.equal(loads,previous);
  blocked = true;
  await page.goto(base+edition);
  await click('[data-month="3"]');
  assert.equal(await page.textContent("#selectedMonth"), "March");
  await expect();
  assert.deepEqual(errors,[]);
  console.log("Usage checks passed");
}
(async () => {
  const browser = await chromium.launch({executablePath:process.env.CHROMIUM});
  try { await run(browser); } finally { await browser.close(); }
})().catch(err=>{ console.error(err); process.exitCode = 1; });
