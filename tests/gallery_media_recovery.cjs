const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const path = require('node:path');

const sourcePath = process.env.GALLERY_SOURCE || path.join(__dirname, '../app/gallery_html.py');
const source = fs.readFileSync(sourcePath, 'utf8');
const start = source.indexOf('var MEDIA_RETRY_BASE_MS=');
const end = source.indexOf('function renderItems(', start);
assert.ok(start >= 0 && end > start, 'media recovery block not found in gallery_html.py');
const code = source.slice(start, end);

let delays = [];
let refreshCalls = 0;
let refreshFails = false;
const ctx = {
  URL,
  location: { href: 'https://gallery.example/gallery', origin: 'https://gallery.example' },
  Math: { pow: Math.pow, round: Math.round, random: () => 0.5 },
  setTimeout: (fn, ms) => { delays.push(ms); queueMicrotask(fn); return delays.length; },
  correctRatio() {},
  queueMasonryLayout() {},
  api: async (url, params) => {
    assert.equal(url, '/api/gallery/media');
    assert.equal(params.id, 7);
    refreshCalls++;
    if (refreshFails) throw new Error('refresh unavailable');
    return { data: {
      url: 'http://127.0.0.1:8090/images/cat/a.jpg?expires=fresh&sig=original',
      thumbnail_url: 'http://127.0.0.1:8090/thumbs/cat/a.jpg.webp?expires=fresh&sig=thumbnail',
    } };
  },
};
vm.createContext(ctx);
vm.runInContext(code, ctx);

function makeCard(connected = true) {
  const classes = new Set(['loading']);
  return {
    isConnected: connected,
    classList: {
      add: (...names) => names.forEach(name => classes.add(name)),
      remove: (...names) => names.forEach(name => classes.delete(name)),
      contains: name => classes.has(name),
    },
  };
}

function makeImage(outcomes, card, item) {
  const img = {
    assignments: [],
    onerror: () => {},
    set src(value) {
      this.assignments.push(value);
      const ok = outcomes.length ? outcomes.shift() : true;
      queueMicrotask(() => ok ? this.onload() : this.onerror());
    },
  };
  img.onload = () => ctx.imageLoaded(card, img, item);
  return img;
}

function makeItem() {
  return {
    id: 7,
    thumbnail_url: 'http://192.168.31.95:58231/thumbs/cat/a.jpg.webp?expires=old&sig=thumbnail',
    url: 'http://192.168.31.95:58231/images/cat/a.jpg?expires=old&sig=original',
  };
}

(async () => {
  assert.equal(ctx.mediaUrl('http://192.168.31.95:58231/thumbs/cat/a.jpg.webp?x=1'),
    '/thumbs/cat/a.jpg.webp?x=1', 'reverse-proxy media must stay on the page origin');

  delays = [];
  refreshCalls = 0;
  const retryCard = makeCard();
  const retryItem = makeItem();
  const retryImg = makeImage([false, true], retryCard, retryItem);
  await ctx.recoverImage(retryCard, retryImg, retryItem);
  assert.deepEqual(delays, [2000, 4000], 'retries must back off before hitting the saturated lane again');
  assert.equal(refreshCalls, 1, 'the second thumbnail attempt must refresh expired signatures');
  assert.equal(retryImg.assignments.length, 2);
  assert.equal(retryImg.assignments[0], '/thumbs/cat/a.jpg.webp?expires=old&sig=thumbnail');
  assert.equal(retryImg.assignments[1], '/thumbs/cat/a.jpg.webp?expires=fresh&sig=thumbnail');
  assert.equal(retryCard.classList.contains('img-error'), false);
  assert.equal(retryCard.classList.contains('loading'), false);

  delays = [];
  refreshCalls = 0;
  const fallbackCard = makeCard();
  const fallbackItem = makeItem();
  const fallbackImg = makeImage([false, false, true], fallbackCard, fallbackItem);
  await ctx.recoverImage(fallbackCard, fallbackImg, fallbackItem);
  assert.equal(fallbackImg.assignments.length, 3);
  assert.equal(fallbackImg.assignments[2], '/images/cat/a.jpg?expires=fresh&sig=original',
    'persistent thumbnail failures must fall back to the original');
  assert.equal(refreshCalls, 2);
  assert.equal(fallbackCard.classList.contains('loading'), false);

  delays = [];
  refreshCalls = 0;
  refreshFails = true;
  const offlineCard = makeCard();
  const offlineItem = makeItem();
  const offlineImg = makeImage([false, false, true], offlineCard, offlineItem);
  await ctx.recoverImage(offlineCard, offlineImg, offlineItem);
  assert.equal(offlineImg.assignments[2], '/images/cat/a.jpg?expires=old&sig=original',
    'a failed metadata refresh must not block the original-image fallback');
  refreshFails = false;

  const failedCard = makeCard();
  const failedItem = makeItem();
  const failedImg = makeImage([false, false, false], failedCard, failedItem);
  await ctx.recoverImage(failedCard, failedImg, failedItem);
  assert.equal(failedImg.assignments.length, 3, 'recovery must be bounded');
  assert.equal(failedCard.classList.contains('img-error'), true);
  assert.equal(failedCard.classList.contains('loading'), false);

  const detachedCard = makeCard(false);
  const detachedItem = makeItem();
  const detachedImg = makeImage([], detachedCard, detachedItem);
  await ctx.recoverImage(detachedCard, detachedImg, detachedItem);
  assert.equal(detachedImg.assignments.length, 0, 'removed cards must not keep retrying');

  console.log('gallery media recovery: ok (retry, refresh, fallback, exhaustion, detached card)');
})().catch(error => { console.error(error); process.exitCode = 1; });
