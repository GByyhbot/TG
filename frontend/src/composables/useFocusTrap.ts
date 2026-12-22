/**
 * 焦点陷阱（对应 app/static/ui-dialog.js 的 window.uiTrapFocus，语义 1:1）：
 *   - Tab / Shift+Tab 在 container 内循环；
 *   - 背景 <main id="main-content"> 设 inert（弹层必须挂在 main 之外）；
 *   - 返回 release()：解绑监听、恢复 inert、restore !== false 时归还焦点。
 */

const FOCUSABLE =
  'button,[href],input,select,textarea,[tabindex]:not([tabindex="-1"])'

export interface TrapOptions {
  /** false 表示调用方自己归还焦点（灯箱/标签弹窗就是这么用的） */
  restore?: boolean
}

export function trapFocus(container: HTMLElement, opts: TrapOptions = {}): () => void {
  const shell = document.getElementById('main-content') || document.querySelector('main')
  const wasInert = !shell || shell.hasAttribute('inert')
  const lastFocused = document.activeElement as HTMLElement | null

  function onKey(event: KeyboardEvent): void {
    if (event.key !== 'Tab') return
    const list = Array.prototype.filter.call(
      container.querySelectorAll<HTMLElement>(FOCUSABLE),
      (el) => !el.disabled && el.offsetParent !== null,
    ) as HTMLElement[]
    if (!list.length) return
    const first = list[0]
    const last = list[list.length - 1]
    const active = document.activeElement
    const outside = !container.contains(active)
    if (event.shiftKey && (active === first || outside)) {
      event.preventDefault()
      last.focus()
    } else if (!event.shiftKey && (active === last || outside)) {
      event.preventDefault()
      first.focus()
    }
  }

  container.addEventListener('keydown', onKey)
  if (shell && !wasInert) shell.setAttribute('inert', '')

  let released = false
  return function release(): void {
    if (released) return
    released = true
    container.removeEventListener('keydown', onKey)
    if (shell && !wasInert) shell.removeAttribute('inert')
    if (opts.restore !== false && lastFocused && document.contains(lastFocused)) {
      try {
        lastFocused.focus()
      } catch {
        /* 元素可能已移除 */
      }
    }
  }
}
