// Exercise the actual gallery request handler with out-of-order responses.
const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const path = require('node:path');
const source = fs.readFileSync(path.join(__dirname, '../app/static/gallery.js'), 'utf8');
const start = source.indexOf('var imageRequestId=');
const code = source.slice(start, source.indexOf('function loadNext()', start));
const pending = [];
const ctx = {
  AbortController, currentView: 'grid', currentPage: 1, pageSize: 60,
  currentCat: 'a', loading: false, noMore: false, allItems: [], loadedIds: new Set(),
  totalPages: 0, grid: { replaceChildren() {}, textContent: '' },
  gridFooter: {}, loadMoreBtn: {}, gridProgress: {}, renderItems() {}, setAuthBadge() {},
  currentFilters: () => ({ category: ctx.currentCat }),
  api: (url, params) => new Promise(resolve => pending.push({ params, resolve })),
};
vm.createContext(ctx);
vm.runInContext(code, ctx);
(async () => {
  const old = ctx.loadImages(true);
  ctx.currentCat = 'b';
  const fresh = ctx.loadImages(true);
  assert.equal(pending.length, 2);
  pending[1].resolve({ pages: 3, items: [{ id: 'b1' }] });
  await fresh;
  pending[0].resolve({ pages: 3, items: [{ id: 'a1' }] });
  await old;
  assert.deepEqual(Array.from(ctx.allItems, x => x.id), ['b1']);
  assert.equal(ctx.currentPage, 2);
  assert.equal(ctx.loading, false);
  const page = ctx.loadImages(false);
  ctx.currentCat = 'c';
  const reset = ctx.loadImages(true);
  pending[2].resolve({ pages: 3, items: [{ id: 'b2' }] });
  await page;
  assert.equal(ctx.loading, true, 'a stale completion cannot clear the active loading flag');
  pending[3].resolve({ pages: 1, items: [{ id: 'c1' }] });
  await reset;
  assert.deepEqual(Array.from(ctx.allItems, x => x.id), ['c1']);
  console.log('PASS: stale category and pagination responses are discarded');
})().catch(error => { console.error(error); process.exitCode = 1; });
