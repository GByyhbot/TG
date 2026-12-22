import { describe, expect, it } from 'vitest'
import { mount } from '@vue/test-utils'
import UiConfirm from '../src/components/ui/UiConfirm.vue'
import { confirmDanger, confirmDialog, useConfirmState } from '../src/composables/useConfirm'

/**
 * 统一确认弹窗（ui-motion skill 96）：DOM/class 与旧 ui-dialog.js 一致。
 * 覆盖：标题文案、danger 口径、Esc 取消、点确定 resolve true。
 */

describe('UiConfirm', () => {
  it('确认后 resolve true，DOM 带 aria-modal 与 dialog 语义', async () => {
    const wrapper = mount(UiConfirm)
    const pending = confirmDialog('确认删除？', { danger: true, okText: '删除' })
    await new Promise((r) => setTimeout(r, 0))
    await wrapper.vm.$nextTick()
    const root = wrapper.find('#ui-dialog-root')
    expect(root.exists()).toBe(true)
    expect(wrapper.find('.ui-dialog-card').attributes('role')).toBe('dialog')
    expect(wrapper.find('.ui-dialog-card').attributes('aria-modal')).toBe('true')
    expect(wrapper.find('.ui-dialog-text').text()).toBe('确认删除？')
    expect(wrapper.find('.ui-dialog-ok').text()).toBe('删除')
    expect(wrapper.find('.ui-dialog-ok').classes()).toContain('danger')
    await wrapper.find('.ui-dialog-ok').trigger('click')
    await new Promise((r) => setTimeout(r, 250))
    expect(await pending).toBe(true)
  })

  it('Esc 取消 resolve false', async () => {
    mount(UiConfirm)
    const pending = confirmDanger('确定？')
    await new Promise((r) => setTimeout(r, 0))
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }))
    await new Promise((r) => setTimeout(r, 250))
    expect(await pending).toBe(false)
    expect(useConfirmState().value.open).toBe(false)
  })
})
