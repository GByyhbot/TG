import { describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import CountUp from '../src/components/admin/CountUp.vue'
import CopyButton from '../src/components/admin/CopyButton.vue'
import SubmitButton from '../src/components/admin/SubmitButton.vue'

/**
 * 控制台共享动效组件（ui-motion skill）：92 数字滚动 / 40 复制变勾 / 04 提交三连变。
 * 断言可见文本与状态类，不依赖动画时钟。
 */

describe('CountUp', () => {
  it('reduced-motion 下直接显示最终值（千分位 + 前后缀）', async () => {
    window.matchMedia = vi.fn().mockReturnValue({ matches: true } as MediaQueryList)
    const wrapper = mount(CountUp, { props: { value: 1234567, suffix: ' 张', prefix: '≈ ' } })
    await new Promise((r) => setTimeout(r, 0))
    await wrapper.vm.$nextTick()
    expect(wrapper.find('span.count-up').text()).toBe('≈ 1,234,567 张')
    expect(wrapper.find('span.count-up').attributes('aria-label')).toBe('1,234,567')
  })

  it('默认通过 requestAnimationFrame 滚动，卸载时取消', async () => {
    window.matchMedia = vi.fn().mockReturnValue({ matches: false } as MediaQueryList)
    const raf = vi.spyOn(window, 'requestAnimationFrame').mockImplementation((cb) => {
      cb(performance.now() + 100000)
      return 1
    })
    const cancel = vi.spyOn(window, 'cancelAnimationFrame').mockImplementation(() => {})
    const wrapper = mount(CountUp, { props: { value: 42 } })
    await new Promise((r) => setTimeout(r, 0))
    await wrapper.vm.$nextTick()
    expect(raf).toHaveBeenCalled()
    expect(wrapper.find('span.count-up').text()).toBe('42')
    wrapper.unmount()
    expect(cancel).toHaveBeenCalled()
  })
})

describe('CopyButton', () => {
  it('点击复制成功后切到「已复制」并写剪贴板', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined)
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true })
    const wrapper = mount(CopyButton, { props: { text: 'abc', label: '复制' } })
    expect(wrapper.text()).toContain('复制')
    await wrapper.find('button.copy-btn').trigger('click')
    await Promise.resolve()
    expect(writeText).toHaveBeenCalledWith('abc')
    expect(wrapper.text()).toContain('已复制')
    expect(wrapper.find('button.copy-btn').classes()).toContain('copied')
  })
})

describe('SubmitButton', () => {
  it('提交中按钮禁用并显示 pending 文本，成功后进入 done 态', async () => {
    let resolve!: () => void
    const action = vi.fn(() => new Promise<void>((r) => { resolve = r }))
    const wrapper = mount(SubmitButton, { props: { action }, slots: { default: '保存并应用' } })
    const btn = wrapper.find('button')
    expect(btn.text()).toContain('保存并应用')
    await btn.trigger('click')
    expect(btn.attributes('disabled')).toBeDefined()
    resolve()
    await new Promise((r) => setTimeout(r, 0))
    expect(action).toHaveBeenCalledTimes(1)
    expect(wrapper.find('button').classes()).toContain('is-success')
  })
})
