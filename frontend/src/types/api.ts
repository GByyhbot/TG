/** 与后端 JSON 端点一一对应的类型（只声明前端实际读取的字段）。 */

export interface GalleryItem {
  id: number
  file_id: string
  file_path?: string
  category: string
  channel: string
  channel_key: string
  filename: string
  message_date: string | null
  created_at: string | null
  width: number | null
  height: number | null
  size: number | null
  url: string
  thumbnail_url: string
  favorite: number
  tags: string
}

export interface GalleryResponse {
  items: GalleryItem[]
  total: number
  page: number
  page_size: number
  pages: number
}

export interface GalleryGroup {
  key: string
  name: string
  count: number
  cover: string
  group_by: string
}

export interface GalleryGroupsResponse {
  groups: GalleryGroup[]
  group_by: string
}

export interface GalleryChannel {
  key: string
  name: string
  count: number
}

export interface GalleryMetaResponse {
  channels: GalleryChannel[]
  date_min: string
  date_max: string
}

export interface MediaRefreshResponse {
  code: number
  data: { url: string; thumbnail_url: string }
}

export interface WriteEnvelope<T> {
  code: number
  data: T
}

export interface CategoryStat {
  name: string
  count: number
  size_bytes: number
}

export interface AnalyticsResponse {
  categories: CategoryStat[]
}

export interface TagStat {
  tag: string
  count: number
}

export interface TagsResponse {
  code: number
  data: TagStat[]
}

export interface RandomImageResponse {
  code: number
  msg?: string
  data?: { type: string; path: string; url: string }
}

export interface DeleteResult {
  ok: number[]
  failed: { id: number; error: string }[]
}

export interface StatusLastImage {
  time?: string
  [key: string]: unknown
}

/** GET /api/status：未登录时 401（{"error":"需要登录"}），已登录时直接是快照本体。 */
export interface StatusSnapshot {
  telegram_connected?: boolean
  total_images?: number | null
  today_saved?: number | null
  monitored_channels?: number | null
  last_image?: StatusLastImage | null
  inference_backend?: string | null
  inference_gpu_available?: boolean
  [key: string]: unknown
}

export interface TgSessionInfo {
  session_dir?: string
  api_id?: string | number | null
  api_hash_configured?: boolean
}

export interface TgSessionResponse {
  code: number
  data?: TgSessionInfo
}

/* ── 控制台（/admin/*）端点：app/admin_web.py 的 JSON 响应 ── */

export interface AdminSessionInfo {
  authenticated: boolean
  version: string
  /** 只有已登录会话会返回 CSRF token；未登录为空串 */
  csrf: string
}

export interface AdminChannel {
  name: string
  category: string
  enabled: boolean
  sources: string[]
  download?: Record<string, unknown>
}

export interface AdminChannelsPayload {
  channels: AdminChannel[]
  backups: string[]
  counts: Record<string, number>
}

export interface AdminApiPayload {
  ok: boolean
  error?: string
  categories?: { category: string; count: number; bytes: number }[]
  total?: number
  api_key?: string
  enabled?: boolean
}

export interface DashboardStatus extends StatusSnapshot {
  healthy?: boolean
  database_ok?: boolean
  library_writable?: boolean
  uptime?: string
  today_failed?: number
  today_duplicate?: number
  today_skipped?: number
  total_images?: number
  total_size?: string
  total_size_bytes?: number
  monitored_channels?: number
  database_size?: string
  database_backups?: number
  memory?: string
  memory_percent?: number | null
  memory_limit?: string | null
  disk_free?: string
  disk_free_percent?: number | null
  category_rows?: { category?: string; count?: number; size?: string }[]
  recent_errors?: { time?: string; reason?: string; channel_key?: string; message_id?: string }[]
  recent_events?: { time?: string; status?: string; reason?: string; channel_key?: string; message_id?: string }[]
  channel_health?: { channel?: string; status?: string; status_text?: string; today_count?: number }[]
  background_jobs?: { label?: string; state?: string; time?: string; detail?: string }[]
  similar_scan?: { detail?: string; time?: string }
  ai_classify?: { running?: boolean; queue?: Record<string, unknown>; [key: string]: unknown }
  inference_backend?: string | null
  inference_gpu_available?: boolean
  inference_gpu_name?: string | null
  inference_fallback_count?: number | null
  inference_last_fallback?: string | null
  inference_last_error?: string | null
  inference_cooldown_seconds?: number | null
  inference_models?: Record<string, { backend?: string; cooldown_remaining?: number }>
}

export interface JunkItem {
  id: number
  rel: string
  boxes: number
  ratio: number
  texts: string[]
  reason: string
  thumb: string
}

export interface JunkListPayload {
  items: JunkItem[]
  pending_count: number
  kept_count: number
  deleted_count: number
  unscanned: number
  log: string[]
  log_limit: number
  log_total: number
  running: boolean
  cancelled: boolean
  scanned: number
  total: number
  library_total: number
  scan_total: number
  pct: number
  found: number
  started: string
  finished: string
  error: string
}

export interface SimilarImageInfo {
  width?: number | null
  height?: number | null
  size_bytes?: number | null
  favorite?: number | null
  status?: string | null
  file_path?: string | null
  category?: string | null
  channel_title?: string | null
}

export interface SimilarItem {
  drop_id?: number
  keep_id?: number
  image_id?: number
  phash_distance?: number
  dhash_distance?: number
  created?: number
  drop_id_info?: SimilarImageInfo
  keep_id_info?: SimilarImageInfo
  image_id_info?: SimilarImageInfo
}

export interface SimilarListPayload {
  candidates: SimilarItem[]
  trash: SimilarItem[]
}

