// Tier 2 of skill listing_page_fetch: render one public page in headless Chromium and print
// {status, final_url, text, json[]} as one JSON line. Run from frontend/ (local Playwright install).
// Requests to non-public hosts are aborted; images, media and fonts are not loaded.
// Resolved from the working directory (frontend/), where the local Playwright install lives.
const {chromium} = require(require.resolve('@playwright/test', {paths: [process.cwd()]}));
const net = require('node:net');

const url = process.argv[2];
const privateHost = host => !host || host === 'localhost' || host.endsWith('.local') || host.endsWith('.internal') || net.isIP(host) !== 0;

(async () => {
  let browser;
  try {
    if (!url || !url.startsWith('https://') || privateHost(new URL(url).hostname)) throw new Error('unsafe');
    browser = await chromium.launch({headless: true});
    const context = await browser.newContext({userAgent: 'DwellwiseListingReader/1.0 (+local single-user rental advisor)',
      javaScriptEnabled: true, acceptDownloads: false, serviceWorkers: 'block'});
    await context.route('**/*', route => {
      const request = route.request();
      let host = '';
      try { host = new URL(request.url()).hostname; } catch { return route.abort(); }
      if (!request.url().startsWith('https://') || privateHost(host)) return route.abort();
      if (['image', 'media', 'font'].includes(request.resourceType())) return route.abort();
      return route.continue();
    });
    const page = await context.newPage();
    const response = await page.goto(url, {waitUntil: 'domcontentloaded', timeout: 15000});
    await page.waitForLoadState('networkidle', {timeout: 6000}).catch(() => {});
    const status = response ? response.status() : 0;
    if (status === 404 || status === 410) { console.log(JSON.stringify({status: 'dead'})); return; }
    if ([401, 403, 429, 503].includes(status)) { console.log(JSON.stringify({status: 'blocked'})); return; }
    const data = await page.evaluate(() => {
      const tables = [];
      let remaining = 4000;
      for (const table of document.querySelectorAll('table')) {
        if (!remaining) break;
        if (!table.getClientRects().length || table.querySelector('table')) continue;
        const rows = [];
        for (const row of table.rows) {
          if (!remaining) break;
          if (!row.getClientRects().length || !row.cells.length || row.cells.length > 40) continue;
          const cells = Array.from(row.cells);
          if (cells.some(c => c.colSpan !== 1 || c.rowSpan !== 1)) continue;
          remaining = Math.max(0, remaining - cells.length);
          rows.push(cells.map(c => c.innerText.replace(/\s+/g, ' ').trim().slice(0, 500)));
        }
        if (rows.length) tables.push(rows);
      }
      return {
        tables,
        text: (document.body ? document.body.innerText : '').slice(0, 400000),
        json: [...document.querySelectorAll('script[type="application/ld+json"],script#__NEXT_DATA__')].map(node => node.textContent.slice(0, 200000)),
      };
    });
    // Read publisher-declared covers from the DOM without downloading the image gallery.
    data.images = await page.evaluate(() => {
      const covers = [...document.querySelectorAll('meta[property="og:image"],meta[property="og:image:secure_url"],meta[property="og:image:url"],meta[name="twitter:image"],meta[name="twitter:image:src"]')]
        .slice(0, 4).map(node => node.content);
      const primary = document.querySelectorAll('img[alt^="Primary Photo - " i]');
      if (primary.length === 1) covers.push(primary[0].dataset.src || primary[0].src);
      return covers.filter(value => value && value.length <= 2000);
    });
    console.log(JSON.stringify({status: 'ok', final_url: page.url(), ...data}));
  } catch (error) {
    console.log(JSON.stringify({status: String(error && error.message) === 'unsafe' ? 'unsafe' : 'error'}));
  } finally {
    if (browser) await browser.close();
  }
})();
