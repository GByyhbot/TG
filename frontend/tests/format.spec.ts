import { describe, expect, it } from 'vitest'
import { cardAriaLabel, cardMetaText, fmtBytes, parseTags } from '../src/gallery/format'
import type { GalleryItem } from '../src/types/api'

/**
 * 卡片文案与体积格式化（对应 app/static/gallery.js 的 fmtBytes / 悬浮层信息行）。
 * 口径与迁移前逐字一致：尺寸 · 频道 · 入库时间（到分钟）。
 */

function item(partial: Partial<GalleryItem>): GalleryItem {
  return { id: 1, ...partial } as GalleryItem
}

describe('fmtBytes', () => {
  it('0 与非法值不出现 "NaN B"', () => {
    expect(fmtBytes(0)).toBe('0 B')
    expect(fmtBytes(-1)).toBe('—')
    expect(fmtBytes(Number.NaN)).toBe('—')
  })

  it('按 1024 进位，位数随量级收敛', () => {
    expect(fmtBytes(512)).toBe('512 B')
    expect(fmtBytes(1536)).toBe('1.50 KB')
    expect(fmtBytes(15 * 1024)).toBe('15.0 KB')
    expect(fmtBytes(150 * 1024)).toBe('150 KB')
    expect(fmtBytes(5 * 1024 * 1024)).toBe('5.00 MB')
  })
})

describe('parseTags', () => {
  it('逗号分隔、去空白、丢空项', () => {
    expect(parseTags('风景, 人像 ,,')).toEqual(['风景', '人像'])
  })

  it('空值返回空数组', () => {
    expect(parseTags(null)).toEqual([])
    expect(parseTags('')).toEqual([])
  })
})

describe('cardMetaText', () => {
  it('尺寸 · 频道 · 入库时间（到分钟）', () => {
    expect(
      cardMetaText(item({ width: 1200, height: 800, channel: '壁纸', created_at: '2026-12-20 09:30:11' })),
    ).toBe('1200×800 · 壁纸 · 2026-12-20 09:30')
  })

  it('缺尺寸时只留频道与时间', () => {
    expect(cardMetaText(item({ channel: '壁纸', created_at: '2026-12-20 09:30:11' }))).toBe(
      '壁纸 · 2026-12-20 09:30',
    )
  })
})

describe('cardAriaLabel', () => {
  it('文件名 + 收藏态', () => {
    expect(cardAriaLabel(item({ filename: 'a.jpg' }))).toBe('a.jpg')
    expect(cardAriaLabel(item({ filename: 'a.jpg', favorite: 1 }))).toBe('a.jpg（已收藏）')
  })

  it('没有文件名时给兜底词', () => {
    expect(cardAriaLabel(item({}))).toBe('图片')
  })
})
