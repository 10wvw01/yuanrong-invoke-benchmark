/* Run with a Playwright installation on NODE_PATH and Chrome in CHROME_BIN. */
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { chromium } = require("playwright");

async function main() {
  const [reports, output, requestedVersion] = process.argv.slice(2);
  const versions = fs.readdirSync(reports).flatMap((name) => {
    const match = /^openYuanrong_V2\.5_(?:冷态|热态)实验报告_v(\d+)\.(\d)\.html$/.exec(name);
    return match ? [Number(match[1]) * 10 + Number(match[2])] : [];
  });
  assert.ok(requestedVersion || versions.length);
  const latest = Math.max(...versions);
  const version = requestedVersion || `v${Math.floor(latest / 10)}.${latest % 10}`;
  const browser = await chromium.launch({
    executablePath: process.env.CHROME_BIN,
    headless: true,
  });
  try {
    const result = { chromium: browser.version(), reports: {} };
    for (const state of ["冷态", "热态"]) {
      const name = `openYuanrong_V2.5_${state}实验报告_${version}.html`;
      const views = [];
      for (const viewport of [{ width: 1440, height: 900 }, { width: 390, height: 844 }]) {
        const page = await browser.newPage({ viewport, offline: true });
        const errors = [];
        page.on("pageerror", (error) => errors.push(String(error)));
        await page.goto(pathToFileURL(path.resolve(reports, name)).href, { waitUntil: "load" });
        await page.evaluate(() => document.fonts.ready);
        const layout = await page.evaluate(() => ({
          documentWidth: document.documentElement.scrollWidth,
          viewportWidth: window.innerWidth,
          diagramWidth: document.querySelector(".diagram").clientWidth,
          diagramScrollWidth: document.querySelector(".diagram").scrollWidth,
          sections: document.querySelectorAll("main section").length,
          title: document.title,
        }));
        assert.equal(layout.sections, 6);
        assert.ok(layout.documentWidth <= layout.viewportWidth + 1);
        assert.ok(layout.diagramScrollWidth >= layout.diagramWidth);
        assert.ok(layout.title.includes(version));
        assert.deepEqual(errors, []);
        const screenshot = path.join(output, `${state}-${viewport.width}.png`);
        await page.screenshot({ path: screenshot, fullPage: true });
        if (viewport.width === 1440) {
          const pdf = await page.pdf({ printBackground: true, format: "A4" });
          assert.ok(pdf.length > 1000);
          layout.printBytes = pdf.length;
        }
        views.push({ ...layout, screenshotBytes: fs.statSync(screenshot).size });
        await page.close();
      }
      result.reports[state] = views;
    }
    console.log(JSON.stringify(result, null, 2));
  } finally {
    await browser.close();
  }
}

main().catch((error) => { console.error(error); process.exitCode = 1; });
