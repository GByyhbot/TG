import { currentNav, NAV_ITEMS, type NavItem } from '../shared/nav'

/**
 * 控制台分组侧边栏的唯一来源（对应 app/ui_nav.py 的 ADMIN_NAV_GROUPS）。
 * 9 个管理页 1:1；「图库画廊 / 返回门户」由顶栏主导航承接，不再重复。
 *
 * 语义（护栏 tests/test_ui_nav_current.py / frontend 单测）：
 *   - 分组标题 + 组内链接，顺序即渲染顺序；
 *   - 控制台内部页面：当前项 `nav-link active` + aria-current="page"；
 *     而「顶栏唯一当前页」约定下，顶栏已经承担 /admin 的 aria-current，
 *     所以侧栏用 `markCurrent=false`（静态页）或 `true`（组件页）两种模式，
 *     由 AdminLayout 统一传 markCurrent=false（aria-current 只归顶栏）。
 */
export interface AdminNavGroup {
  title: string
  items: NavItem[]
}

export const ADMIN_NAV_GROUPS: AdminNavGroup[] = [
  {
    title: '运行与数据',
    items: [
      { href: '/admin', label: '运行概览' },
      { href: '/admin/stats', label: '图库统计' },
    ],
  },
  {
    title: '采集与智能',
    items: [
      { href: '/admin/categories', label: '分类配置' },
      { href: '/admin/ai-classify', label: 'AI 分类' },
    ],
  },
  {
    title: '审核与清理',
    items: [
      { href: '/admin/junk', label: '图库检测' },
      { href: '/admin/similar', label: '相似审核' },
      { href: '/admin/trash', label: '回收站' },
    ],
  },
  {
    title: '系统与开放',
    items: [
      { href: '/admin/api', label: 'API 管理' },
      { href: '/admin/export', label: '数据导出' },
    ],
  },
]

export function adminCurrent(href: string, active: string): boolean {
  const key = (active || '').split('?', 1)[0].split('#', 1)[0]
  return key === href
}

export function sidebarNavActive(active: string): string {
  return currentNav(active)
}

export { NAV_ITEMS }
