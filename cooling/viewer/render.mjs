// Render PNG images of every view with headless Chrome: CHROME=/path/to/chrome node render.mjs
import puppeteer from 'puppeteer-core';
import { pathToFileURL } from 'node:url';
import { resolve } from 'node:path';
const chrome = process.env.CHROME;
if (!chrome) { console.error('set CHROME=/path/to/chrome'); process.exit(2); }
const views = (process.argv[2] || 'hero,exploded,airflow,section,backplate,duct,rack').split(',');
const browser = await puppeteer.launch({ executablePath: chrome, headless: true,
  args: ['--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'] });
const page = await browser.newPage();
await page.setViewport({ width: 1600, height: 1000, deviceScaleFactor: 1.5 });
page.on('pageerror', e => console.error('pageerror', e.message));
const url = pathToFileURL(resolve('bc250-cooling-3d.html')).href;
for (const v of views) {
  await page.goto(`${url}?view=${v}&ui=0`, { waitUntil: 'load' });
  await page.waitForFunction('window.__ready === true', { timeout: 120000 });
  await page.screenshot({ path: `../images/3d-${v}.png` });
  console.log('rendered', v);
}
await browser.close();
