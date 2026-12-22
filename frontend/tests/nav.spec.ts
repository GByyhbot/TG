import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import UiNav from '../src/components/shell/UiNav.vue'
import { NAV_ITEMS, currentNav } from '../src/shared/nav'

/**
 * 顶栏主导航（对应 tests/test_ui_nav_current.py 的「导航意图 → 前端单测」拆分）。
 *
 * 口径与 app/ui_nav.py 逐字一致：顺序即渲染顺序；「当前页」按最长前缀命中；
 * 整条导航至多一个 aria-current="page"；不给 active（登录页）时一个都不给。
 */

describe('NAV_ITEMS', () => {
  it('顺序与文案固定为 工具箱 / 图库 / 控制台', () => {
    expect(NAV_ITEMS.map((item) => item.href)).toEqual(['/', '/gallery', '/admin'])
    expect(NAV_ITEMS.map((item) => item.label)).toEqual(['🧰 工具箱', '🖼 图库', '⚙ 控制台'])
  })
})

describe('currentNav', () => {
  it('精确命中自己那一项', () => {
    expect(currentNav('/')).toBe('/')
    expect(currentNav('/gallery')).toBe('/gallery')
    expect(currentNav('/admin')).toBe('/admin')
  })

  it('控制台承接全部 /admin 子页', () => {
    expect(currentNav('/admin/similar')).toBe('/admin')
    expect(currentNav('/admin/trash')).toBe('/admin')
    expect(currentNav('/admin/stats')).toBe('/admin')
  })

  it('查询串与锚点不改变命中', () => {
    expect(currentNav('/gallery?fav=1')).toBe('/gallery')
    expect(currentNav('/admin/similar#top')).toBe('/admin')
  })

  it('根路径只匹配它自己（否则所有页面都会被判成「工具箱」）', () => {
    expect(currentNav('/gallery')).not.toBe('/')
  })

  it('不给 active 时不给当前页', () => {
    expect(currentNav('')).toBe('')
  })
})

describe('UiNav', () => {
  it('按 NAV_ITEMS 顺序渲染三条链接', () => {
    const wrapper = mount(UiNav, { props: { active: '/gallery' } })
    const links = wrapper.findAll('a.ui-nav-link')
    expect(links.map((link) => link.attributes('href'))).toEqual(['/', '/gallery', '/admin'])
  })

  it('只有当前页带 aria-current="page"', () => {
    const wrapper = mount(UiNav, { props: { active: '/gallery' } })
    const current = wrapper.findAll('[aria-current="page"]')
    expect(current).toHaveLength(1)
    expect(current[0].attributes('href')).toBe('/gallery')
  })

  it('控制台子页仍只标顶栏那一项', () => {
    const wrapper = mount(UiNav, { props: { active: '/admin/similar' } })
    const current = wrapper.findAll('[aria-current="page"]')
    expect(current).toHaveLength(1)
    expect(current[0].attributes('href')).toBe('/admin')
  })

  it('无 active 时整条导航不带当前页语义', () => {
    const wrapper = mount(UiNav, { props: { active: '' } })
    expect(wrapper.findAll('[aria-current]')).toHaveLength(0)
  })

  it('导航块保留 aria-label="主导航"', () => {
    const wrapper = mount(UiNav, { props: { active: '/' } })
    expect(wrapper.find('nav').attributes('aria-label')).toBe('主导航')
  })
})
