// 用系统 Edge + 2x 缩放抓取平台各页面截图
const { chromium } = require('playwright-core');

const PAGES = [
  ['home', 'http://39.106.101.94/', 9000],
  ['explorer', 'http://39.106.101.94/explorer/', 12000],
  ['reference', 'http://39.106.101.94/reference/', 10000],
  ['relations', 'http://39.106.101.94/relations/', 10000],
  ['structures3d', 'http://39.106.101.94/structures3d/', 12000],
  ['genes', 'http://39.106.101.94/genes/', 10000],
  ['pamirdb', 'http://39.106.101.94/pamirdb/', 10000],
  ['metabuli', 'http://39.106.101.94/metabuli/', 10000],
];

(async () => {
  const browser = await chromium.launch({ channel: 'msedge', headless: true });
  const ctx = await browser.newContext({
    viewport: { width: 1600, height: 1000 },
    deviceScaleFactor: 2,
    locale: 'zh-CN',
  });
  for (const [name, url, wait] of PAGES) {
    const page = await ctx.newPage();
    try {
      await page.goto(url, { waitUntil: 'load', timeout: 60000 });
      await page.waitForTimeout(wait);
      await page.screenshot({ path: `shots/${name}.png` });
      console.log('OK', name);
    } catch (e) {
      console.log('FAIL', name, e.message.split('\n')[0]);
    }
    await page.close();
  }
  await browser.close();
})();
