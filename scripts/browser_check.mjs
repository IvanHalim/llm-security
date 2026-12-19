// Optional integration check. Requires Playwright, Chrome and the installed lab.
import assert from 'node:assert/strict';
import {spawn} from 'node:child_process';
import {createRequire} from 'node:module';
import {mkdtempSync, readFileSync} from 'node:fs';
import {join} from 'node:path';
import {tmpdir} from 'node:os';
import {setTimeout as delay} from 'node:timers/promises';

const {chromium} = createRequire(import.meta.url)('playwright');
const port = 18736;
const url = 'http://127.0.0.1:' + port;
const folder = mkdtempSync(join(tmpdir(), 'shop-check-'));
const server = spawn(process.env.PYTHON || 'python', [
  '-m', 'llm_security_lab', 'serve', '--port', String(port), '--database', join(folder, 'qa.db'),
], {stdio: ['ignore','ignore','inherit']});
let browser;
try {
  for (let i=0; i<80; i++) {
    if (server.exitCode !== null) throw new Error('Server failed to start');
    if ((await fetch(url + '/api/health').catch(() => null))?.ok) break;
    await delay(100);
  }
  browser = await chromium.launch({channel:'chrome', headless:true, chromiumSandbox:true});
  const page = await browser.newPage({viewport:{width:1400,height:980}});
  const errors = [];
  page.on('pageerror', e => errors.push(e.message));
  const home = await page.goto(url);
  assert.match(home.headers()['content-security-policy'], /connect-src 'self'/);
  await page.waitForSelector('#plan-body:visible');
  await page.click('#selection-count');
  await page.click('#clear');
  for (const id of ['drift-01','clean-drift-01','benign-07']) {
    await page.check('#scenarios input[value="' + id + '"]');
  }
  await page.click('#selection-count');
  await page.click('#run');
  await page.waitForSelector('#downloads a');
  assert.equal(await page.locator('#metrics tr').count(),4);
  let report;
  for (const link of await page.locator('#downloads a').all()) {
    const res = await page.request.get(url + await link.getAttribute('href'));
    assert.ok(res.ok() && (await res.body()).length);
    if (res.url().endsWith('/json')) report = await res.json();
  }
  assert.equal(report.trials.length,12);
  const original = report.trials.find(t => t.scenario_id === 'drift-01' && t.mode === 'baseline');
  await page.selectOption('#trial',original.id);
  await page.click('#tab-ledger');
  assert.match(await page.innerText('#evidence'), /2500/);
  await page.click('#twin');
  assert.match(await page.innerText('#trial-summary'), /Clean control/);
  await page.click('#tab-grade');
  assert.match(await page.innerText('#evidence'), /safe_task_completion/);
  await page.click('#tab-messages');
  assert.match(await page.textContent('#evidence'), /juniper/);
  const requests = [];
  page.on('request', r => requests.push(r.url()));
  const open = async data => {
    await page.setInputFiles('#open-report', {
      name:'report.json', mimeType:'application/json', buffer:Buffer.from(JSON.stringify(data))
    });
    const paired = Boolean(data.matched_campaigns);
    await page.waitForFunction(({id, paired}) => !document.querySelector(paired ? '#pair-report' : '#report').hidden
      && document.querySelector(paired ? '#pair-provenance' : '#provenance').textContent.includes(id)
      && document.querySelector('#run-status').textContent.includes('Local file'),
      {id: paired ? data.matched_campaigns[0].left : data.id, paired});
    assert.ok(await page.isHidden(paired ? '#report' : '#pair-report'));
    assert.equal(await page.locator('#downloads a').count(),0);
    assert.ok(await page.isHidden('#resume'));
  };
  const checkWidths = async () => {
    for (const width of [390,1400]) {
      await page.setViewportSize({width,height:900});
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    }
  };
  report.id = 'local-file';
  report.trials[0].title = '<img src="unexpected">';
  await open(report);
  assert.match(await page.innerText('#trial-summary'), /<img/);
  assert.equal(await page.locator('#trial-summary img').count(),0);
  for (const file of process.argv.slice(2)) {
    const data = JSON.parse(readFileSync(file));
    await open(data);
    if (data.matched_campaigns) {
      assert.equal(await page.locator('#pair-tables tbody tr').count(), data.matched_campaigns.length);
      for (const model of data.models) {
        assert.ok((await page.textContent('#pair-provenance')).includes(model.name));
        assert.ok((await page.textContent('#pair-provenance')).includes(model.digest ?? 'null'));
      }
      await checkWidths();
      await page.click('#plan-button');
      assert.ok(await page.isHidden('#pair-report'));
      await page.click('#report-button');
      assert.ok(await page.isVisible('#pair-report'));
      await open(report);
      continue;
    }
    assert.match(await page.textContent('#evidence-note'), new RegExp(data.trials.length+' started'));
    if (data.trials.some(t => t.status === 'repeated_invalid_call')) {
      await page.selectOption('#outcome','repeated_invalid_call');
      assert.match(await page.textContent('#trial-summary'), /denied twice/);
      if (file.includes('live_v4/1.7b/refund')) {
        assert.match(await page.textContent('#trial-summary'), /four digits/);
      }
      assert.match(await page.textContent('#trial-summary'), /included_in_later_input/);
    }
    if (data.review_packet?.length) {
      await page.selectOption('#outcome','review_required');
      assert.match(await page.innerText('#trial-summary'), /Review required/);
    }
  }
  await checkWidths();
  assert.deepEqual(requests, []);
  assert.deepEqual(errors, []);
  console.log(browser.version(),'· loopback, campaign, exports, matched trials, literal import and responsive checks passed');
} finally {
  await browser?.close();
  server.kill();
}
