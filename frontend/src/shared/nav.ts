/**
 * 顶栏主导航的唯一来源（对应 app/ui_nav.py 的 NAV_ITEMS / current_nav）。
 *
 * 三条语义与迁移前逐字一致（护栏 tests/test_ui_nav_current.py + 前端单测）：
 *   1. 顺序即渲染顺序：工具箱 / 图库 / 控制台；
 *   2. 「当前页」按最长前缀命中（/admin/similar、/admin/trash 都归「控制台」）；
 *   3. 整条导航至多一个 aria-current="page"，登录页不给任何当前页语义。
 */

export interface NavItem {
  href: string
  label: string
}

export const NAV_ITEMS: readonly NavItem[] = [
  { href: '/', label: '🧰 工具箱' },
  { href: '/gallery', label: '🖼 图库' },
  { href: '/admin', label: '⚙ 控制台' },
]

/** 返回 `active` 命中的导航 href；未给 active（如登录页）返回空串，不给「当前页」。 */
export function currentNav(active: string): string {
  if (!active) return ''
  const key = active.split('?', 1)[0].split('#', 1)[0] || '/'
  let best = ''
  for (const { href } of NAV_ITEMS) {
    const matched = href === '/' ? key === href : key.startsWith(href)
    if (matched && href.length > best.length) best = href
  }
  return best
}
