import { httpRequest } from './http'
import type { StatusSnapshot, TgSessionResponse } from '../types/api'

/** 门户页三个探针端点（全部是既有 JSON 接口，方案 §2.6 B「无需新增读接口」）。 */

export function fetchHealth(): Promise<unknown> {
  return httpRequest('/api/health', { timeout: 6000 })
}

export function fetchTgSession(): Promise<TgSessionResponse> {
  return httpRequest<TgSessionResponse>('/api/tg/session/info', { timeout: 6000 })
}

/** GET /api/status：未登录返回 401（HttpError.status === 401），已登录直接是快照本体。 */
export function fetchStatus(): Promise<StatusSnapshot> {
  return httpRequest<StatusSnapshot>('/api/status', { timeout: 8000 })
}
