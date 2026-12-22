import { httpRequest } from './http'
import type { AdminChannelsPayload, AdminApiPayload, DashboardStatus, JunkListPayload, SimilarListPayload } from '../types/api'

/**
 * 控制台（/admin/*）JSON 端点封装。
 *
 * 契约见 docs/frontend-admin-contract.md §2：
 *   - 读：GET JSON（cookie 会话；未登录 401 → 跳登录页）；
 *   - 写：application/x-www-form-urlencoded + 表单字段 csrf（后端 `_check_csrf` 只读字段）；
 *     双模开关由 `X-Requested-With: fetch` 触发，返回 JSON 而不是 303。
 *   - 任何 401 都统一走 onUnauthorized 回调（router 守卫 / 登录页）。
 */

export interface AdminRequestOptions {
  /** 未登录（401）时的回调；默认跳转 /admin/login */
  onUnauthorized?: () => void
}

export function defaultUnauthorized(): void {
  // 已经在登录页时绝不跳转：否则每次 401 都会把当前登录页 URL 编码进 next 再整页跳，
  // 地址逐级嵌套直至 HTTP 431（未登录启动时的 401 由 router 守卫自己跳一次）。
  if (location.pathname === '/admin/login') return
  const next = encodeURIComponent(location.pathname + location.search)
  location.assign(`/admin/login?expired=1&next=${next}`)
}

export async function adminGet<T>(url: string, opts: AdminRequestOptions = {}): Promise<T> {
  return httpRequest<T>(url, {
    headers: { Accept: 'application/json' },
    onUnauthorized: opts.onUnauthorized ?? defaultUnauthorized,
    timeout: 20000,
  })
}

/** 表单 POST（urlencoded + csrf 字段）→ JSON 响应。 */
export async function adminPost<T = { ok: boolean; message?: string; error?: string }>(
  url: string,
  body: Record<string, string | number | boolean | null | undefined>,
  opts: AdminRequestOptions = {},
): Promise<T> {
  const params = new URLSearchParams()
  for (const [key, value] of Object.entries(body)) {
    if (value === undefined || value === null) continue
    params.append(key, String(value))
  }
  return httpRequest<T>(url, {
    method: 'POST',
    headers: {
      Accept: 'application/json',
      'Content-Type': 'application/x-www-form-urlencoded;charset=UTF-8',
      'X-Requested-With': 'fetch',
    },
    body: params.toString(),
    onUnauthorized: opts.onUnauthorized ?? defaultUnauthorized,
    timeout: 30000,
  })
}

/** 表单 POST，支持同名多值（ids / label_name 等数组字段）。 */
export async function adminPostForm<T = { ok: boolean; message?: string; error?: string }>(
  url: string,
  pairs: [string, string][],
  opts: AdminRequestOptions = {},
): Promise<T> {
  const params = new URLSearchParams()
  for (const [key, value] of pairs) params.append(key, value)
  return httpRequest<T>(url, {
    method: 'POST',
    headers: {
      Accept: 'application/json',
      'Content-Type': 'application/x-www-form-urlencoded;charset=UTF-8',
      'X-Requested-With': 'fetch',
    },
    body: params.toString(),
    onUnauthorized: opts.onUnauthorized ?? defaultUnauthorized,
    timeout: 30000,
  })
}

/* ── 会话 ─────────────────────────────────────── */

export interface AdminSession {
  authenticated: boolean
  version: string
  csrf: string
}

export async function fetchAdminSession(): Promise<AdminSession> {
  // 会话探针是「问一下登录没有」，401 是正常答案（未登录），不是要跳转的失败：
  // 不挂 defaultUnauthorized，否则未登录启动时 load() → 401 → assign 整页跳 → 再 load → 再 401，
  // next 参数逐级嵌套直至 431。跳转由 router 守卫 / 登录页负责。
  return adminGet<AdminSession>('/admin/session', { onUnauthorized: () => {} })
}

/* ── 概览 ─────────────────────────────────────── */

export interface DashboardPayload {
  status: DashboardStatus
  backups: string[]
  csrf: string
}

export function fetchDashboard(): Promise<DashboardPayload> {
  return adminGet<DashboardPayload>('/admin/api/dashboard')
}

export function fetchStatusSnapshot(): Promise<DashboardStatus> {
  return adminGet<DashboardStatus>('/api/status')
}

export function runAction(action: string, extra: Record<string, string> = {}) {
  return adminPost('/admin/action', { csrf: '', action, ...extra })
}

export function cancelTask(label: string) {
  return adminPost('/admin/tasks/cancel', { csrf: '', label })
}

export function restoreBackup(backup: string) {
  return adminPost('/admin/restore', { csrf: '', backup })
}

export function retryGpu() {
  return adminPost<{ ok: boolean; gpu: Record<string, unknown> }>('/admin/gpu/retry', { csrf: '' })
}

/* ── 分类配置 ─────────────────────────────────── */

export function fetchChannels(): Promise<AdminChannelsPayload> {
  return adminGet<AdminChannelsPayload>('/admin/api/channels')
}

export function saveChannels(pairs: [string, string][]) {
  return adminPostForm<{ ok: boolean; message?: string; error?: string }>('/admin/save', pairs)
}

/* ── API 管理 / 导出 ───────────────────────────── */

export interface PublicKeyPayload {
  api_key: string
  enabled: boolean
}

export function fetchPublicKey(): Promise<PublicKeyPayload> {
  return adminGet<PublicKeyPayload>('/admin/api/public-key')
}

export function savePublicKey(api_key: string) {
  return adminPost<{ ok: boolean; message?: string; error?: string }>('/admin/api-key', { csrf: '', api_key })
}

export interface ExportSummary {
  categories: { category: string; count: number; bytes: number }[]
  total: number
  total_bytes: number
}

export function fetchExportSummary(): Promise<ExportSummary> {
  return adminGet<ExportSummary>('/admin/api/export')
}

/* ── 统计 ─────────────────────────────────────── */

export interface AnalyticsPayload {
  categories: { name: string; count: number; size_bytes?: number }[]
  trend: { day: string; count: number }[]
  channels: { name: string; count: number }[]
  tags?: { name: string; count: number }[]
}

export function fetchAnalytics(days: number): Promise<AnalyticsPayload> {
  return adminGet<AnalyticsPayload>(`/api/stats/analytics?days=${encodeURIComponent(String(days))}`)
}

/* ── 图库检测 ─────────────────────────────────── */

export interface CleanupConfig {
  enabled?: boolean | number
  interval_hours?: number
  keep_days?: number
  min_size_mb?: number
  max_width?: number
}

export interface JunkPayload extends JunkListPayload {
  cleanup?: CleanupConfig
  similar_scan?: { detail?: string; time?: string }
  background_jobs?: { label?: string; state?: string; detail?: string }[]
}

export function fetchJunkList(): Promise<JunkListPayload> {
  return adminGet<JunkListPayload>('/admin/junk/list')
}

export function fetchJunkOverview(): Promise<JunkPayload> {
  return adminGet<JunkPayload>('/admin/api/junk')
}

export function junkAction(action: 'scan' | 'stop' | 'complete') {
  return adminPost<{ ok: boolean; error?: string }>(`/admin/junk/${action}`, { csrf: '' })
}

export function deleteJunk(ids: number[]) {
  return adminPost<{ ok: boolean; deleted?: number[]; error?: string }>('/admin/junk/delete', {
    csrf: '',
    ids: ids.join(','),
  })
}

export function libraryAction(action: 'scan_similar' | 'rebuild_dhash') {
  return adminPost<{ ok: boolean; error?: string }>('/admin/library/action', { csrf: '', action })
}

export function saveCleanup(values: Record<string, string | number | boolean>) {
  return adminPost<{ ok: boolean; cleanup?: CleanupConfig; message?: string; error?: string }>('/admin/cleanup', {
    csrf: '',
    ...values,
  })
}

export function runCleanup() {
  return adminPost<{ ok: boolean; message?: string; error?: string }>('/admin/cleanup/run', { csrf: '' })
}

/* ── 相似审核 / 回收站 ─────────────────────────── */

export function fetchSimilarList(): Promise<SimilarListPayload> {
  return adminGet<SimilarListPayload>('/admin/similar/list')
}

export interface DecideResult {
  ok: boolean
  done?: number[]
  purged?: number
  freed_bytes?: number
  skipped?: number
  error?: string
}

export function decideSimilar(action: string, ids: number[]) {
  const pairs: [string, string][] = [['csrf', ''], ['action', action], ...ids.map((id): [string, string] => ['ids', String(id)])]
  return adminPostForm<DecideResult>('/admin/similar/decide', pairs)
}

export interface TrashItem {
  image_id: number
  created: number
  image_id_info?: {
    width?: number | null
    height?: number | null
    size_bytes?: number | null
    favorite?: number | null
    file_path?: string | null
    category?: string | null
    channel_title?: string | null
  }
}

export interface TrashListPayload {
  items: TrashItem[]
  total: number
  total_bytes: number
  limit: number
  offset: number
  has_more: boolean
  retain_days: number
}

export function fetchTrashList(offset: number, limit: number): Promise<TrashListPayload> {
  return adminGet<TrashListPayload>(`/admin/trash/list?offset=${offset}&limit=${limit}`)
}

/* ── AI 分类 ─────────────────────────────────── */

export interface AiValidationMetric {
  label?: string
  samples?: number
  positive?: number
  negative?: number
  precision?: number
  recall?: number
  f1?: number
  f05?: number
  threshold?: number
  suggested_threshold?: number
  suggested_f05?: number
  recommendation?: string
  recommendation_text?: string
  curve?: { t: number; p: number; r: number }[]
}

export interface AiValidationPayload {
  total?: number
  reviewed?: number
  pending?: number
  rounds?: number
  progress?: number
  label_stats?: { label?: string; reviewed?: number; total?: number; positive?: number }[]
  generation?: { running?: boolean; done?: number; total?: number; error?: string }
  updated_at?: string
  applicable_thresholds?: number
  metrics?: AiValidationMetric[]
  [key: string]: unknown
}

export interface AiValidationItem {
  file_path?: string
  label?: string
  image_id?: number
  source?: string
  suggested?: boolean
}

export interface AiClassifyPayload {
  cfg: Record<string, unknown>
  status: Record<string, unknown>
  validation: AiValidationPayload
  validation_item: AiValidationItem | null
  validation_label: string
  evaluation: Record<string, unknown>
  metrics24: {
    runs?: number
    scanned?: number
    avg_ms?: number
    p50_ms?: number
    p95_ms?: number
    failures?: number
    no_hits?: number
    hourly?: { h?: number | string; scanned?: number }[]
  }
  redis: { ok?: boolean; degraded_count?: number; last_degraded?: string }
  inference_backend?: string | null
  inference_models?: Record<string, { backend?: string; cooldown_remaining?: number }>
}

export function fetchAiClassify(label = '', after = 0): Promise<AiClassifyPayload> {
  const query = new URLSearchParams()
  if (label) query.set('label', label)
  if (after) query.set('after', String(after))
  const suffix = query.toString()
  return adminGet<AiClassifyPayload>(`/admin/api/ai-classify${suffix ? `?${suffix}` : ''}`)
}

export function fetchAiValidationSection(label = '', after = 0) {
  const query = new URLSearchParams()
  if (label) query.set('label', label)
  if (after) query.set('after', String(after))
  return adminGet<{
    validation: AiValidationPayload
    item: AiValidationItem | null
    label: string
    message?: string
    error?: string
  }>(`/admin/ai-classify/validation/fragment?${query.toString()}`)
}

export function saveAiClassify(pairs: [string, string][]) {
  return adminPostForm<{ ok: boolean; message?: string; warns?: string[]; error?: string }>(
    '/admin/ai-classify/save',
    [['csrf', ''], ...pairs],
  )
}

export function deleteAiLabel(label: string) {
  return adminPost<{ ok: boolean; message?: string; error?: string }>('/admin/ai-label/delete', {
    csrf: '',
    label,
  })
}

export function reviewAiSample(payload: { label: string; filter_label: string; image_id: number; expected: number }) {
  return adminPost<{
    ok: boolean
    error?: string
    message?: string
    validation?: AiValidationPayload
    item?: AiValidationItem | null
    label?: string
  }>('/admin/ai-classify/review', {
    csrf: '',
    ...payload,
  })
}

export function generateAiValidation(label: string) {
  return adminPost<{
    ok: boolean
    error?: string
    message?: string
    validation?: AiValidationPayload
    item?: AiValidationItem | null
    label?: string
  }>('/admin/ai-classify/validation/generate', { csrf: '', label })
}

export function resetAiValidation() {
  return adminPost<{ ok: boolean; error?: string; message?: string; validation?: AiValidationPayload }>(
    '/admin/ai-classify/validation/reset',
    { csrf: '' },
  )
}

export function evaluateAi(force: boolean) {
  return adminPost<{ ok: boolean; error?: string; evaluation?: Record<string, unknown> }>(
    '/admin/ai-classify/validation/evaluate',
    { csrf: '', force: force ? '1' : '' },
  )
}

export function applyAiThresholds() {
  return adminPost<{ ok: boolean; error?: string; message?: string; applied?: number }>(
    '/admin/ai-classify/validation/apply-thresholds',
    { csrf: '' },
  )
}

export function testAiImage(image_id: number) {
  return adminPost<{ ok: boolean; error?: string; result?: Record<string, unknown> }>(
    '/admin/ai-classify/test',
    { csrf: '', image_id },
  )
}

/* ── 频道选择器 ───────────────────────────────── */

export interface PickerChannel {
  id: number | null
  username: string | null
  title: string
  type: string
  members: number | null
  ref: string
}

export function fetchAccountChannels(refresh = false): Promise<PickerChannel[]> {
  return adminGet<PickerChannel[]>(`/admin/api/account-channels${refresh ? '?refresh=1' : ''}`)
}

/** 登出：表单 POST（保留 303 / cookie 清理语义），fetch 跟随重定向即可。 */
export async function logout(): Promise<void> {
  const session = await fetchAdminSession().catch(() => null)
  const csrf = session?.csrf ?? ''
  const params = new URLSearchParams({ csrf })
  await httpRequest('/admin/logout', {
    method: 'POST',
    headers: {
      'Content-Type': 'application/x-www-form-urlencoded;charset=UTF-8',
      'X-Requested-With': 'fetch',
      Accept: 'application/json',
    },
    body: params.toString(),
  })
}

export type { AdminApiPayload }
