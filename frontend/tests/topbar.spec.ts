import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import UiTopbar from '../src/components/shell/UiTopbar.vue'

/**
 * 顶栏外壳（对应迁移前 index_html.py / gallery_html.py 的 <header class="ui-topbar">）。
 *
 * 主题按钮的 DOM 契约由 /ui-theme.js 按 id 接管：组件只渲染同一个 id，
 * 既不绑 click 也不写 aria-pressed —— 绑了就会和 ui-theme.js 抢同一个属性。
 */

describe('UiTopbar', () => {
  it('渲染顶栏与主导航', () => {
    const wrapper = mount(UiTopbar, { props: { active: '/gallery', brandName: 'TG 图库' } })

    expect(wrapper.find('header.ui-topbar').exists()).toBe(true)
    expect(wrapper.find('nav.ui-nav').exists()).toBe(true)
    expect(wrapper.find('.ui-brand-name').text()).toBe('TG 图库')
  })

  it('图标型主题按钮带 .theme-icon 子元素（门户口径）', () => {
    const wrapper = mount(UiTopbar, {
      props: { active: '/', brandName: 'TG 工具箱', themeButton: 'icon' },
    })
    const button = wrapper.find('#themeToggle')

    expect(button.exists()).toBe(true)
    expect(button.find('.theme-icon').exists()).toBe(true)
  })

  it('纯文本主题按钮不带 .theme-icon（图库口径）', () => {
    const wrapper = mount(UiTopbar, {
      props: { active: '/gallery', brandName: 'TG 图库', themeButton: 'plain' },
    })
    const button = wrapper.find('#themeToggle')

    expect(button.exists()).toBe(true)
    expect(button.find('.theme-icon').exists()).toBe(false)
  })

  it('主题按钮不自带 aria-pressed（由 ui-theme.js 写）', () => {
    const wrapper = mount(UiTopbar, { props: { active: '/', brandName: 'TG 工具箱' } })

    expect(wrapper.find('#themeToggle').attributes('aria-pressed')).toBeUndefined()
  })

  it('主题按钮点击不改变任何状态（组件不接管切换）', async () => {
    const wrapper = mount(UiTopbar, { props: { active: '/', brandName: 'TG 工具箱' } })
    const before = wrapper.find('#themeToggle').html()

    await wrapper.find('#themeToggle').trigger('click')

    expect(wrapper.find('#themeToggle').html()).toBe(before)
  })
})
