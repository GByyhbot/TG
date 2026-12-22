/** 控制台共用格式化 / 文案工具（与旧 admin.js / views 的输出保持同口径）。 */

export const BACKEND_TEXT_MAP: Record<string, string> = {
  'ov-gpu': '核显 GPU（OpenVINO）',
  'ort-cpu': 'CPU（onnxruntime）',
}

export function backendText(backend: string | null | undefined): string {
  if (!backend) return '尚未加载模型'
  return BACKEND_TEXT_MAP[backend] ?? '未知'
}

export function fmtCount(value: number | string | null | undefined): string {
  return Number(value || 0).toLocaleString('zh-CN')
}

export function fmtBytes(bytes: number | string | null | undefined): string {
  const n = Number(bytes || 0)
  if (!Number.isFinite(n) || n <= 0) return ''
  const units = ['B', 'KB', 'MB', 'GB']
  let v = n
  let i = 0
  while (v >= 1024 && i < units.length - 1) {
    v /= 1024
    i += 1
  }
  return (i === 0 ? v : v.toFixed(2)) + ' ' + units[i]
}

/** 把 `已处理 3 / 10` 这样的后台任务 detail 解析成百分比（0-100）；无进度返回 null。 */
export function parseJobPct(detail: string | undefined): number | null {
  const m = String(detail || '').match(/已处理\s*(\d+)\s*\/\s*(\d+)/)
  if (!m) return null
  const done = parseInt(m[1], 10)
  const total = parseInt(m[2], 10)
  if (!(total > 0)) return 0
  return Math.min(100, Math.round((done / total) * 100))
}

/** 把 0-1 的浮点格式成百分比文本。 */
export function pct(v: number): string {
  return `${Math.round(v * 100)}%`
}

/** 字段错误定位：`第 N 行名称/目录名/来源` → { index, field }。 */
export function parseFieldError(error: string): { index: number; field: 'name' | 'category' | 'sources' } | null {
  const m = String(error || '').match(/第 (\d+) 行(名称|目录名|来源)/)
  if (!m) return null
  const map: Record<string, 'name' | 'category' | 'sources'> = {
    名称: 'name',
    目录名: 'category',
    来源: 'sources',
  }
  return { index: parseInt(m[1], 10) - 1, field: map[m[2]] }
}

export function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms))
}
