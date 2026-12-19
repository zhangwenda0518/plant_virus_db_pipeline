// 用系统 Edge + 2x 缩放抓取平台各页面截图
const fs = require('fs');
const path = require('path');
const { chromium } = require('playwright-core');

// 2026-12-07: Explorer 已退役，改抓 /explore/、/viruspage/、/metabuli/ 等现行页面
const PAGES = [
  ['home', 'http://39.106.101.94/', 9000],
  ['explore', 'http://39.106.101.94/explore/', 12000],
  ['viruspage', 'http://39.106.101.94/viruspage/?q=Tomato%20mosaic%20virus', 12000],
  ['reference', 'http://39.106.101.94/reference/', 10000],
  ['relations', 'http://39.106.101.94/vector/', 10000],
  ['structures3d', 'http://39.106.101.94/structures3d/', 12000],
  ['genes', 'http://39.106.101.94/genes/', 10000],
  ['pamirdb', 'http://39.106.101.94/pamirdb/', 10000],
  ['metabuli', 'http://39.106.101.94/metabuli/', 12000],
  ['primers', 'http://39.106.101.94/primers/', 10000],
  ['photos', 'http://39.106.101.94/photos/', 10000],
];

// 2026-12-07: /knowledge/ RAG 问答页需要真实提问后截图（HTTPS 自签证书）
const KNOWLEDGE_URL = process.env.KB_URL || 'https://39.106.101.94/knowledge/';
const KNOWLEDGE_QUESTION =
  process.env.KB_QUESTION || 'What are the symptoms of tomato mosaic virus?';

const OUT = process.env.SHOT_DIR || 'shots';
const ONLY = process.env.SHOT_ONLY || '';
fs.mkdirSync(OUT, { recursive: true });

async function shootKnowledge(ctx) {
  const page = await ctx.newPage();
  const errors = [];
  page.on('console', m => {
    if (m.type() === 'error') errors.push('console: ' + m.text().slice(0, 200));
  });
  page.on('pageerror', e => errors.push('pageerror: ' + e.message.slice(0, 200)));
  try {
    const resp = await page.goto(KNOWLEDGE_URL, { waitUntil: 'load', timeout: 60000 });
    console.log('KNOWLEDGE status', resp && resp.status(), 'url', page.url());
    await page.waitForSelector('#AQ', { timeout: 20000 });
    await page.waitForSelector('#ASKBTN', { timeout: 20000 });

    await page.fill('#AQ', KNOWLEDGE_QUESTION);
    await page.click('#ASKBTN');
    console.log('KNOWLEDGE asked:', KNOWLEDGE_QUESTION);

    await page.waitForFunction(
      () => {
        const a = document.querySelector('#AO .answer');
        return a && a.innerText.trim().length > 100;
      },
      { timeout: 90000 }
    );
    await page.waitForFunction(() => window.BUSY === false, { timeout: 120000 });
    try {
      await page.waitForLoadState('networkidle', { timeout: 15000 });
    } catch (e) {
      console.log('KNOWLEDGE networkidle timeout (ignored)');
    }
    await page.waitForTimeout(4000);

    const state = await page.evaluate(() => {
      const ao = document.getElementById('AO');
      return {
        answerLen: ao ? ao.innerText.length : 0,
        citations: document.querySelectorAll('#AO .cit').length,
        refRows: document.querySelectorAll('#AO .ref-row').length,
        evidence: (document.querySelector('#AO .evidence, #AO .ev, #AO .coverage') || {}).innerText || '',
      };
    });
    console.log('KNOWLEDGE state', JSON.stringify(state));

    // Focus 模式：避免左侧搜索栏遮住 AI 面板标题
    await page.click('#FOCUSBTN').catch(() => {});
    await page.waitForTimeout(1200);
    await page.evaluate(() => {
      const ao = document.getElementById('AO');
      if (ao) ao.scrollTop = 0;
    });
    await page.waitForTimeout(600);

    await page.screenshot({ path: path.join(OUT, 'knowledge.png') });
    console.log('OK knowledge');

    const aiCard = page.locator('.ai-card');
    if (await aiCard.count()) {
      await aiCard.screenshot({ path: path.join(OUT, 'knowledge_answer.png') });
      console.log('OK knowledge_answer');
    }
    if (errors.length) console.log('KNOWLEDGE console errors:', errors.slice(0, 5));
  } catch (e) {
    console.log('FAIL knowledge', e.message.split('\n')[0], 'url', page.url());
    if (errors.length) console.log('KNOWLEDGE console errors:', errors.slice(0, 5));
  }
  await page.close();
}

(async () => {
  const browser = await chromium.launch({ channel: 'msedge', headless: true });
  const ctx = await browser.newContext({
    viewport: { width: 1600, height: 1000 },
    deviceScaleFactor: 2,
    locale: 'en-US',
    ignoreHTTPSErrors: true,
  });
  for (const [name, url, wait] of PAGES) {
    if (ONLY && ONLY !== name) continue;
    const page = await ctx.newPage();
    try {
      await page.goto(url, { waitUntil: 'load', timeout: 60000 });
      await page.waitForTimeout(wait);
      await page.screenshot({ path: path.join(OUT, `${name}.png`) });
      console.log('OK', name);
    } catch (e) {
      console.log('FAIL', name, e.message.split('\n')[0]);
    }
    await page.close();
  }
  if (!ONLY || ONLY === 'knowledge') await shootKnowledge(ctx);
  await browser.close();
})();
