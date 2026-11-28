// M16：瀑布流「每帧只重排一次」。直接跑 app/static/gallery.js 里的那段布局代码。
const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const path = require('node:path');

const source = fs.readFileSync(path.join(__dirname, '../app/static/gallery.js'), 'utf8');
const start = source.indexOf('var MASONRY_GAP_FALLBACK=');
const end = source.indexOf("window.addEventListener('resize'", start);
assert.ok(start > 0 && end > start, 'masonry block not found in gallery.js');
const code = source.slice(start, end);

let reads = 0; // getComputedStyle(grid)：每趟布局应当只读一次容器尺寸
let writes = 0; // gridRowEnd 赋值：跨度没变就不该重写
let timers = 0; // 200ms 兜底
let rafQueue = [];

function makeCard(ratio) {
  const style = { aspectRatio: String(ratio), _span: '' };
  Object.defineProperty(style, 'gridRowEnd', {
    get: () => style._span,
    set: (value) => { writes++; style._span = value; },
  });
  return { style };
}

const cards = [];
for (let i = 0; i < 20; i++) cards.push(makeCard(1.5));

const grid = {
  clientWidth: 1200,
  querySelectorAll: () => cards,
};

const ctx = {
  currentView: 'grid',
  grid,
  getComputedStyle: () => {
    reads++;
    return { gridTemplateColumns: '200px 200px 200px 200px 200px 200px', columnGap: '12px' };
  },
  requestAnimationFrame: (fn) => { rafQueue.push(fn); return rafQueue.length; },
  setTimeout: (fn, ms) => { assert.equal(ms, 200, 'fallback must stay a 200ms timer'); timers++; rafQueue.push(fn); return timers; },
  Math,
  parseFloat,
  Array,
};
vm.createContext(ctx);
vm.runInContext(code, ctx);

function flush() {
  const pending = rafQueue;
  rafQueue = [];
  pending.forEach((fn) => fn());
  return pending.length;
}

// 1) 一帧内 20 次 onload：只排一次，容器尺寸只读一次
for (let i = 0; i < 20; i++) ctx.queueMasonryLayout();
assert.equal(reads, 0, 'a non-urgent queue must not lay out synchronously');
assert.equal(flush(), 1, '20 queued calls must collapse into a single frame pass');
assert.equal(reads, 1, 'one pass reads the container metrics once');
assert.equal(writes, 20, 'first pass positions every card once');

// 2) 尺寸没变的第二轮：仍然只排一次，但没有任何多余写入
const writesAfterFirst = writes;
for (let i = 0; i < 20; i++) ctx.queueMasonryLayout();
assert.equal(flush(), 1, 'second burst is still one pass');
assert.equal(reads, 2);
assert.equal(writes, writesAfterFirst, 'unchanged spans must not be rewritten');

// 3) 兜底 timer 只跟 urgent 绑定：普通 onload 不再每次装一个 200ms
assert.equal(timers, 0, 'plain queue must not arm the fallback timer');
ctx.queueMasonryLayout(true);
assert.equal(reads, 3, 'urgent lays out inside the current frame');
assert.equal(timers, 1, 'urgent arms exactly one fallback timer');
ctx.queueMasonryLayout(true);
assert.equal(timers, 1, 'a pending fallback is not duplicated');
flush();

// 4) 列间距来自 CSS：改成 8px（移动端 --space-2）后跨度要跟着变小
grid.clientWidth = 600;
ctx.getComputedStyle = () => { reads++; return { gridTemplateColumns: '200px 200px', columnGap: '8px' }; };
const before = cards[0].style._span;
ctx.queueMasonryLayout(true);
flush();
assert.notEqual(cards[0].style._span, before, 'span follows the measured column width');
assert.match(cards[0].style._span, /^span \d+$/, 'span stays an integer row count');

console.log('gallery masonry: ok (' + reads + ' metric reads, ' + writes + ' span writes, ' + timers + ' fallback timers)');
