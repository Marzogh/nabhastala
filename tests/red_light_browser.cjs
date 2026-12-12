// Run from the repository root with Playwright installed. All requests stay local.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { chromium } = require("playwright");

async function check(browser, origin, root) {
  const page = await browser.newPage({ serviceWorkers: "block" });
  page.setDefaultTimeout(7000);
  const files = fs.readdirSync(path.join(root, "downloads")).filter(f => f.endsWith("-red-light.pdf"));
  assert.ok(files.length);
  let edition;
  for (const file of files) {
    const [, year, slug] = file.match(/^nabhastala-(\d+)-(.+)-field-edition-red-light.pdf$/);
    edition = origin + "/sites/" + slug + "/" + year + "/";
    const viewer = edition + "field-editions/" + file.replace(".pdf", ".html");
    const pdf = origin + "/downloads/" + file;
    console.log("Checking", slug, year, "annual and library links, viewer and download");
    for (const [index, entry] of ["index.html", "data/index.html"].entries()) {
      await page.setViewportSize({ width: index ? 390 : 1280, height: 850 });
      await page.emulateMedia({ colorScheme: index ? "light" : "dark" });
      await page.goto(edition + entry, {waitUntil:"domcontentloaded"});
      const link = page.getByRole("link", {name:"Red light edition (PDF)",exact:true});
      assert.equal(await link.evaluate(a => a.href), viewer);
      await link.focus();
      await page.keyboard.press("Enter");
      await page.waitForURL(viewer, {waitUntil:"domcontentloaded"});
      assert.equal(await page.locator("iframe").evaluate(f => f.src), pdf);
      assert.equal(await page.getByText("Open PDF directly").evaluate(a => a.href), pdf);
      assert.equal(await page.locator("header").evaluate(h => getComputedStyle(h).backgroundColor), "rgb(0, 0, 0)");
      assert.equal(await page.locator("h1").evaluate(h => getComputedStyle(h).color), "rgb(255, 0, 0)");
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    }
    const button = page.getByText("Download PDF");
    await button.focus();
    assert.ok(await button.evaluate(a => a.matches(":focus-visible") && getComputedStyle(a).outlineStyle !== "none"));
    const [download] = await Promise.all([page.waitForEvent("download"), page.keyboard.press("Enter")]);
    assert.equal(download.suggestedFilename(), file);
    assert.ok(fs.readFileSync(await download.path()).equals(fs.readFileSync(path.join(root, "downloads", file))));
    await page.getByRole("link", {name:"Nabhastala field editions"}).click();
    await page.waitForURL(edition+"index.html#downloads");
  }
  console.log("Checking narrow and wide layouts");
  for (const width of [320, 540, 600, 760, 761, 768, 1024, 1151, 1280]) {
    await page.setViewportSize({width,height:820});
    for (const entry of ["index.html", "data/index.html"]) {
      await page.emulateMedia({ colorScheme: width % 2 ? "light" : "dark" });
      await page.goto(edition + entry, {waitUntil:"domcontentloaded"});
      await page.evaluate(() => document.fonts.ready);
      const links = page.locator(".field-edition-links a");
      assert.ok(await links.count() >= 2);
      const red = links.last();
      await red.focus();
      assert.ok(await red.evaluate(a => getComputedStyle(a).outlineStyle !== "none"));
      const contrast = await red.evaluate(a => {
        const luminance = value => value.match(/[0-9]+/g).slice(0,3).reduce((sum, channel, i) => {
          const c = channel/255;
          const linear = c <= 0.04045 ? c/12.92 : ((c+0.055)/1.055)**2.4;
          return sum + linear * [0.2126,0.7152,0.0722][i];
        }, 0);
        const style = getComputedStyle(a);
        const bg = luminance(style.backgroundColor), ink = luminance(style.color);
        return (Math.max(bg,ink)+0.05)/(Math.min(bg,ink)+0.05);
      });
      assert.ok(contrast >= 4.5, "Button contrast " + contrast);
      for (const link of await links.all()) {
        const box = await link.boundingBox();
        assert.ok(box.x >= 0 && box.x + box.width <= width + 1 && box.height >= 44, JSON.stringify({width,entry,box}));
      }

    }
  }
  await page.emulateMedia({forcedColors:"active"});
  await page.locator(".field-edition-links a").last().click();
  await page.waitForURL("**/*-red-light.html");
  await page.keyboard.press("Tab");
  assert.ok(await page.locator("header a").first().evaluate(a =>
    a.matches(":focus-visible") && getComputedStyle(a).outlineStyle !== "none"));
  console.log("Red light PDF checks passed");
}
(async () => {
  const browser = await chromium.launch({executablePath:process.env.CHROMIUM});
  const root = fs.realpathSync(process.argv[2] || "site");
  const types = {".pdf":"application/pdf",".html":"text/html", ".js":"text/javascript", ".css":"text/css"};
  const server = require("node:http").createServer((req,res) => {
    const file = path.resolve(root, "." + new URL(req.url,"http://localhost").pathname);
    if (!file.startsWith(root+path.sep) || !fs.statSync(file,{throwIfNoEntry:false})?.isFile()) {
      res.writeHead(404).end();
      return;
    }
    res.setHeader("Content-Type", types[path.extname(file)] || "application/octet-stream");
    fs.createReadStream(file).pipe(res);
  });
  try {
    await new Promise(resolve => server.listen(0, "127.0.0.1", resolve));
    await check(browser, "http://127.0.0.1:" + server.address().port, root);
  } finally {
    server.close();
    await browser.close();
  }
})().catch(error => {console.error(error);process.exitCode=1;});
