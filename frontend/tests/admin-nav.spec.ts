import { describe, expect, it } from 'vitest'
import { ADMIN_NAV_GROUPS, adminCurrent, sidebarNavActive } from '../src/shared/adminNav'

/**
 * 控制台分组侧边栏唯一来源（与 app/ui_nav.py::ADMIN_NAV_GROUPS 同源，9 页 1:1）。
 */

describe('ADMIN_NAV_GROUPS', () => {
  it('4 组 9 页，无重复入口', () => {
    const pages = ADMIN_NAV_GROUPS.flatMap((group) => group.items.map((item) => item.href))
    expect(ADMIN_NAV_GROUPS).toHaveLength(4)
    expect(new Set(pages).size).toBe(9)
    expect(pages).not.toContain('/gallery')
    expect(pages).not.toContain('/')
    expect(pages).toEqual([
      '/admin', '/admin/stats',
      '/admin/categories', '/admin/ai-classify',
      '/admin/junk', '/admin/similar', '/admin/trash',
      '/admin/api', '/admin/export',
    ])
  })
})

describe('adminCurrent', () => {
  it('精确命中当前页（含查询串与锚点）', () => {
    expect(adminCurrent('/admin/stats', '/admin/stats')).toBe(true)
    expect(adminCurrent('/admin/stats', '/admin/stats?days=7')).toBe(true)
    expect(adminCurrent('/admin/stats', '/admin/stats#trend')).toBe(true)
    expect(adminCurrent('/admin/stats', '/admin')).toBe(false)
  })

  it('侧栏 active 落回顶栏主导航（控制台子页归 /admin）', () => {
    expect(sidebarNavActive('/admin/stats')).toBe('/admin')
    expect(sidebarNavActive('/admin/trash')).toBe('/admin')
  })
})
