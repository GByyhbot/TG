import { buildQuery, httpRequest } from './http'
import type {
  AnalyticsResponse,
  DeleteResult,
  GalleryGroupsResponse,
  GalleryItem,
  GalleryMetaResponse,
  GalleryResponse,
  MediaRefreshResponse,
  RandomImageResponse,
  TagsResponse,
  WriteEnvelope,
} from '../types/api'

/**
 * 图库页端点封装（全部是既有 JSON 接口，方案 §2.6 B「不新造 /admin/api/*」）。
 *
 * 读接口：会话 Cookie 或 API Key（sessionStorage['tg-api-key'] → X-API-Key 头）。
 *   ⚠️ 密钥只走请求头，不拼进查询串（护栏 tests/test_botproxy_auth.py）。
 * 写接口：另一套保护（app/webapi.py::_check_write_auth）——无 CSRF token，
 *   要求会话 Cookie + 同源 Origin + `X-Requested-With: XMLHttpRequest`。
 */

const API_KEY_STORAGE = 'tg-api-key'

function apiKeyHeaders(): Record<string, string> {
  let key = ''
  try {
    key = sessionStorage.getItem(API_KEY_STORAGE) || ''
  } catch {
    key = ''
  }
  return key ? { 'X-API-Key': key } : {}
}

export interface GalleryQuery {
  category?: string
  q?: string
  channel?: string
  min_width?: string | number
  max_width?: string | number
  min_height?: string | number
  max_height?: string | number
  ratio?: string
  date_from?: string
  date_to?: string
  favorite?: number
  untagged?: number
  tag?: string
  page?: number
  page_size?: number
}

export function fetchGallery(params: GalleryQuery, signal?: AbortSignal): Promise<GalleryResponse> {
  return httpRequest<GalleryResponse>(`/api/gallery${buildQuery({ ...params })}`, {
    headers: apiKeyHeaders(),
    signal,
    // 大库分页查询实测 50–300ms，NAS 上可能更慢；给足超时，避免误判成失败
    timeout: 30000,
  })
}

export function fetchGalleryGroups(
  params: { category?: string; q?: string; group_by?: string },
  signal?: AbortSignal,
): Promise<GalleryGroupsResponse> {
  return httpRequest<GalleryGroupsResponse>(`/api/gallery/groups${buildQuery({ ...params })}`, {
    headers: apiKeyHeaders(),
    signal,
    timeout: 30000,
  })
}

export function fetchGalleryMeta(category: string, signal?: AbortSignal): Promise<GalleryMetaResponse> {
  return httpRequest<GalleryMetaResponse>(`/api/gallery/meta${buildQuery({ category })}`, {
    headers: apiKeyHeaders(),
    signal,
  })
}

export function fetchTags(limit = 50): Promise<TagsResponse> {
  return httpRequest<TagsResponse>(`/api/tags${buildQuery({ limit })}`, { headers: apiKeyHeaders() })
}

export function fetchAnalytics(days = 14): Promise<AnalyticsResponse> {
  return httpRequest<AnalyticsResponse>(`/api/stats/analytics${buildQuery({ days })}`, {
    headers: apiKeyHeaders(),
    timeout: 30000,
  })
}

export function fetchRandomImage(type: string): Promise<RandomImageResponse> {
  return httpRequest<RandomImageResponse>(`/api/image${buildQuery({ type })}`, {
    headers: apiKeyHeaders(),
  })
}

/** 刷新单张图片的签名地址（签名 15 分钟过期，长时间停留的页面靠它恢复）。 */
export function fetchMedia(id: number): Promise<MediaRefreshResponse> {
  return httpRequest<MediaRefreshResponse>(`/api/gallery/media${buildQuery({ id })}`, {
    headers: apiKeyHeaders(),
  })
}

/** 图库写接口统一出口：JSON body + X-Requested-With（_check_write_auth 的三件套之一）。 */
export function galleryWrite<T>(path: string, payload: unknown): Promise<T> {
  return httpRequest<T>(path, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'X-Requested-With': 'XMLHttpRequest',
    },
    body: JSON.stringify(payload),
  })
}

export function postFavorite(
  id: number,
  favorite: number,
): Promise<WriteEnvelope<{ id: number; favorite: number }>> {
  return galleryWrite('/api/gallery/favorite', { id, favorite })
}

export function postTags(payload: {
  id: number
  tags: string
  /** 后端只区分 remove 与其它（add/set 都是合并写入） */
  mode: 'set' | 'add' | 'remove'
}): Promise<WriteEnvelope<{ id: number; tags: string }>> {
  return galleryWrite('/api/gallery/tags', payload)
}

export function postDelete(ids: number[]): Promise<WriteEnvelope<DeleteResult>> {
  return galleryWrite('/api/gallery/delete', { ids })
}

export function isItem(item: unknown): item is GalleryItem {
  return !!item && typeof item === 'object' && typeof (item as GalleryItem).id === 'number'
}
