import { afterEach, describe, expect, it, vi } from 'vitest'
import {
  MASONRY_GAP_FALLBACK,
  createMasonryScheduler,
  layoutMasonry,
} from '../src/gallery/masonry'

/**
 * 瀑布流布局数学（对应被删除的 tests/test_gallery_masonry.py + gallery_masonry.cjs）。
 *
 * 断言口径不变：列间距必须来自计算样式（桌面 --space-3 / 移动端 --space-2），
 * 每趟只读一次容器尺寸，span 不变就不重写，同步排 + 200ms 兜底只属于 urgent 分支。
 */

interface FakeCard {
  card: HTMLElement
  span: string
  writes: number
}

function makeCard(aspectRatio: string): FakeCard {
  let value = ''
  let writes = 0
  const style = {
    aspectRatio,
    get gridRowEnd(): string {
      return value
    },
    set gridRowEnd(next: string) {
      writes += 1
      value = next
    },
  }
  return {
    card: { style } as unknown as HTMLElement,
    get span() {
      return value
    },
    get writes() {
      return writes
    },
  }
}

function makeGrid(cards: FakeCard[], clientWidth: number): HTMLElement {
  return {
    clientWidth,
    querySelectorAll: () => cards.map((c) => c.card),
  } as unknown as HTMLElement
}

function stubComputedStyle(columns: string, columnGap: string): ReturnType<typeof vi.fn> {
  const spy = vi.fn(() => ({ gridTemplateColumns: columns, columnGap }) as unknown as CSSStyleDeclaration)
  vi.stubGlobal('getComputedStyle', spy)
  return spy
}

afterEach(() => {
  vi.unstubAllGlobals()
  vi.useRealTimers()
})

describe('layoutMasonry', () => {
  it('span = ceil(列宽 / 比例 + 列间距)，列间距取自计算样式', () => {
    const cards = [makeCard('0.8')]
    const grid = makeGrid(cards, 300)
    stubComputedStyle('100px 100px 100px', '12px')

    layoutMasonry(grid)

    // 列宽 (300 - 2×12) / 3 = 92；92 / 0.8 = 115；+ 12 = 127
    expect(cards[0].span).toBe('span 127')
  })

  it('每趟只读一次容器尺寸（读第二次就变成读写交替）', () => {
    const grid = makeGrid([makeCard('1')], 300)
    const spy = stubComputedStyle('300px', '12px')

    layoutMasonry(grid)

    expect(spy).toHaveBeenCalledTimes(1)
  })

  it('span 不变时不重写 style（避免无谓的样式失效）', () => {
    const cards = [makeCard('0.8')]
    const grid = makeGrid(cards, 300)
    stubComputedStyle('100px 100px 100px', '12px')

    layoutMasonry(grid)
    expect(cards[0].writes).toBe(1)

    layoutMasonry(grid)
    expect(cards[0].writes).toBe(1)
  })

  it('列间距读不到时回落到常量，而不是写死 12', () => {
    const cards = [makeCard('1')]
    const grid = makeGrid(cards, 100)
    stubComputedStyle('100px', 'normal')

    layoutMasonry(grid)

    // 列宽 100 - 0 = 100；100 / 1 = 100；+ MASONRY_GAP_FALLBACK
    expect(cards[0].span).toBe(`span ${100 + MASONRY_GAP_FALLBACK}`)
  })

  it('span 至少为 2 行（1px 行高下 span 1 会塌成一条线）', () => {
    const cards = [makeCard('1000')]
    const grid = makeGrid(cards, 100)
    stubComputedStyle('100px', '0px')

    layoutMasonry(grid)

    expect(cards[0].span).toBe('span 2')
  })

  it('没有解析出列数时不碰任何卡片', () => {
    const cards = [makeCard('0.8')]
    const grid = makeGrid(cards, 300)
    stubComputedStyle('', '12px')

    layoutMasonry(grid)

    expect(cards[0].writes).toBe(0)
  })

  it('容器还没量出宽度时不写 span', () => {
    const cards = [makeCard('0.8')]
    const grid = makeGrid(cards, 0)
    stubComputedStyle('100px', '12px')

    layoutMasonry(grid)

    expect(cards[0].writes).toBe(0)
  })

  it('grid 为空（视图已卸载）时直接返回', () => {
    const spy = stubComputedStyle('100px', '12px')
    expect(() => layoutMasonry(null)).not.toThrow()
    expect(spy).not.toHaveBeenCalled()
  })
})

describe('createMasonryScheduler', () => {
  function harness() {
    const frames: FrameRequestCallback[] = []
    vi.stubGlobal('requestAnimationFrame', (cb: FrameRequestCallback) => {
      frames.push(cb)
      return frames.length
    })
    vi.stubGlobal('cancelAnimationFrame', (id: number) => {
      frames[id - 1] = () => {}
    })
    // 调度器内部直接调闭包里的 layout()，spy 返回对象上的属性拦不到；
    // 每趟布局都会取一次容器，所以数 getGrid 的调用次数就是布局次数。
    let layouts = 0
    const getGrid = () => {
      layouts += 1
      return null
    }
    return { frames, getGrid, layouts: () => layouts }
  }

  it('urgent：立即排一次，并装 200ms 兜底（标签页被遮挡时 rAF 会停）', () => {
    vi.useFakeTimers()
    const { frames, getGrid, layouts } = harness()
    const scheduler = createMasonryScheduler(getGrid)

    scheduler.queue(true)
    expect(layouts()).toBe(1)

    vi.advanceTimersByTime(200)
    expect(layouts()).toBe(2)
    expect(frames).toHaveLength(1)
    scheduler.dispose()
  })

  it('非 urgent：不排同步那一趟，只挂一帧', () => {
    vi.useFakeTimers()
    const { frames, getGrid, layouts } = harness()
    const scheduler = createMasonryScheduler(getGrid)

    scheduler.queue()
    expect(layouts()).toBe(0)
    expect(frames).toHaveLength(1)

    frames[0](0)
    expect(layouts()).toBe(1)
    scheduler.dispose()
  })

  it('一帧只挂一次 rAF（批量 onload 时不会每张图排一遍全量）', () => {
    const { frames, getGrid } = harness()
    const scheduler = createMasonryScheduler(getGrid)

    scheduler.queue()
    scheduler.queue()
    scheduler.queue()

    expect(frames).toHaveLength(1)
    scheduler.dispose()
  })

  it('dispose 取消挂起的帧与兜底定时器', () => {
    vi.useFakeTimers()
    const { frames, getGrid, layouts } = harness()
    const scheduler = createMasonryScheduler(getGrid)

    scheduler.queue(true)
    scheduler.dispose()
    vi.advanceTimersByTime(500)
    frames[0](0)

    expect(layouts()).toBe(1) // 只剩 dispose 前那一次同步排
  })
})
