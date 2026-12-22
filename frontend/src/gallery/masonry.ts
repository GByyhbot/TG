/**
 * 瀑布流布局（对应 app/static/gallery.js 的 layoutMasonry / queueMasonryLayout）。
 *
 * 保序 grid row-span 方案：CSS 里 `grid-auto-rows:1px` + 无行间距，
 * span 数即像素高度（外加一个列间距作留白）。列间距从计算样式里读，
 * 桌面是 --space-3、移动端是 --space-2，JS 里写死会在两端错位。
 */

export const MASONRY_GAP_FALLBACK = 12

export function layoutMasonry(grid: HTMLElement | null): void {
  if (!grid) return
  const cs = getComputedStyle(grid)
  const cols = cs.gridTemplateColumns.split(' ').filter(Boolean).length
  if (!cols) return
  let gap = parseFloat(cs.columnGap)
  if (!(gap >= 0)) gap = MASONRY_GAP_FALLBACK
  const colW = (grid.clientWidth - (cols - 1) * gap) / cols
  if (colW <= 0) return
  grid.querySelectorAll<HTMLElement>('.image-card').forEach((card) => {
    const ratio = parseFloat(card.style.aspectRatio) || 0.8
    const span = `span ${Math.max(2, Math.ceil(colW / ratio + gap))}`
    if (card.style.gridRowEnd !== span) card.style.gridRowEnd = span
  })
}

export interface MasonryScheduler {
  /** urgent：刚追加卡片时在渲染帧内先排一次（否则新卡片只占 1px 会塌一下） */
  queue: (urgent?: boolean) => void
  layout: () => void
  dispose: () => void
}

export function createMasonryScheduler(getGrid: () => HTMLElement | null): MasonryScheduler {
  let raf = 0
  let timer = 0

  function layout(): void {
    try {
      layoutMasonry(getGrid())
    } catch {
      /* 容器已卸载等情况：布局失败不影响功能 */
    }
  }

  function queue(urgent?: boolean): void {
    if (urgent) {
      layout()
      // 200ms 兜底只在 urgent 时装：标签页被遮挡时 Chromium 暂停 rAF，
      // setTimeout 不受影响，批量操作后 span 不会缺失。
      if (!timer) {
        timer = window.setTimeout(() => {
          timer = 0
          layout()
        }, 200)
      }
    }
    if (raf) return
    raf = requestAnimationFrame(() => {
      raf = 0
      layout()
    })
  }

  function dispose(): void {
    if (raf) cancelAnimationFrame(raf)
    raf = 0
    if (timer) clearTimeout(timer)
    timer = 0
  }

  return { queue, layout, dispose }
}
