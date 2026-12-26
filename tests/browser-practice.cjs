const assert = require('node:assert/strict');
const path = require('node:path');
const { pathToFileURL } = require('node:url');
const { chromium } = require(process.env.SEED_PLAYWRIGHT_DIR || 'playwright');

(async () => {
  const browser = await chromium.launch({ headless: true });
  try {
    for (const width of [1280, 375]) {
      const page = await browser.newPage({ viewport: { width, height: 800 } });
      await page.goto(pathToFileURL(path.join(__dirname, '../docs/try-it.html')).href);
      const status = () => page.locator('#custom-status').textContent();
      const result = () => page.locator('#custom-result').textContent();
      const reduce = () => page.getByRole('button', { name: 'Reduce fixture' }).click();
      const input = page.getByLabel('Fictional input');
      const condition = page.getByLabel('Failure condition');
      const format = page.getByLabel('Input format');
      const presetBefore = await page.locator('#output').innerText();
      const stale = async () => {
        assert.match(await status(), /Inputs changed/);
        assert.equal(await result(), '');
        assert.equal(await page.locator('#output').innerText(), presetBefore);
      };
      await reduce();
      assert.match(await status(), /^2 records reduced to 1 · Failure preserved/);
      assert.deepEqual(JSON.parse(await result()), [{ bug: 'yes', id: 'seed_2' }]);
      await input.fill('[{"bug":"no","id":"fictional","secret":"fiction"}]');
      await stale();
      await reduce();
      assert.match(await status(), /No failure to preserve/);
      assert.equal(await result(), '');
      await input.fill('[{"bug":"yes","id":"fictional","secret":"fiction"}]');
      await reduce();
      assert.match(await status(), /^1 record reduced to 1 · Failure preserved/);
      assert.deepEqual(JSON.parse(await result()), [{ bug: 'yes', id: 'seed_1' }]);
      await input.fill('{broken');
      await stale();
      await reduce();
      assert.match(await status(), /^Invalid JSON(?: at line 1, column 2)?\. Check the input syntax/);
      assert.equal(await result(), '');
      await input.fill('[{"bug":1e400,"id":"fictional","secret":"fiction"}]');
      await reduce();
      assert.match(await status(), /string fields/);
      await input.fill('[{"bug":"yes","id":"same","secret":"a"},{"bug":"no","id":"same","secret":"b"},{"bug":"no","id":"other","secret":"c"}]');
      await reduce();
      await condition.selectOption('duplicate');
      await stale();
      await reduce();
      const reduced = JSON.parse(await result());
      assert.equal(reduced.length, 2);
      assert.equal(reduced[0].id, reduced[1].id);
      await format.selectOption('csv');
      await stale();
      await condition.selectOption('bug');
      await input.fill('bug,id,secret\nno,alpha,"fictional, one"\nyes,beta,"fictional, two"');
      await reduce();
      assert.match(await status(), /Failure preserved/);
      assert.deepEqual(JSON.parse(await result()), [{ bug: 'yes', id: 'seed_2' }]);
      for (const header of ['"bug,id,secret"', '"bug,id",secret']) {
        await input.fill(header + '\nyes,alpha,"fictional, one"');
        await stale();
        await reduce();
        assert.equal(await status(), 'Use the exact CSV header bug,id,secret and three columns per row.');
        assert.equal(await result(), '');
      }
      await input.fill('"bug","id","secret"\nyes,alpha,"fictional, one"');
      await reduce();
      assert.match(await status(), /Failure preserved/);
      assert.deepEqual(JSON.parse(await result()), [{ bug: 'yes', id: 'seed_1' }]);
      await page.getByRole('button', { name: 'Reset', exact: true }).click();
      assert.match(await status(), /Choose a fixture/);
      assert.equal(await result(), '');
      await page.close();
      console.log('Seed practice regression passed at ' + width + 'px');
    }
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exitCode = 1; });
