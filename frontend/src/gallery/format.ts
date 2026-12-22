import type { GalleryItem } from '../types/api'

/** 体积格式化（对应 app/static/gallery.js 的 fmtBytes）。 */
export function fmtBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes < 0) return '—'
  if (bytes === 0) return '0 B'
  const units = ['B', 'KB', 'MB', 'GB', 'TB']
  const i = Math.min(Math.floor(Math.log(bytes) / Math.log(1024)), units.length - 1)
  const v = bytes / Math.pow(1024, i)
  const digits = v >= 100 || i === 0 ? 0 : v >= 10 ? 1 : 2
  return `${v.toFixed(digits)} ${units[i]}`
}

export function parseTags(value: string | null | undefined): string[] {
  return String(value ?? '')
    .split(',')
    .map((s) => s.trim())
    .filter(Boolean)
}

/** 卡片悬浮层信息行：尺寸 · 频道 · 入库时间（到分钟）。 */
export function cardMetaText(item: GalleryItem): string {
  const dims = item.width && item.height ? `${item.width}×${item.height} · ` : ''
  const created = item.created_at ? ` · ${String(item.created_at).slice(0, 16)}` : ''
  return `${dims}${item.channel || ''}${created}`
}

export function cardAriaLabel(item: GalleryItem): string {
  return `${item.filename || '图片'}${item.favorite ? '（已收藏）' : ''}`
}
