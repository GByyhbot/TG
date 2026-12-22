import { describe, expect, it, vi } from 'vitest'
import {
  MEDIA_RETRY_BASE_MS,
  MEDIA_RETRY_LIMIT,
  mediaDelay,
  mediaToken,
  mediaUrl,
  setImageSource,
  waitForImage,
} from '../src/gallery/media'

/**
 * 签名图片地址与加载恢复（对应被删除的 tests/gallery_media_recovery.cjs）。
 *
 * 后端签名 15 分钟过期：失败必须能「刷新签名 + 退避重试」，而不是一次失败就永久报错。
 * 这里钉住三件事：地址一律相对化（origin 不进缓存键）、token 递增让过期回调失效、
 * waitForImage 结束后把 onload/onerror 原样还回去。
 */

function makeImage(): HTMLImageElement {
  return document.createElement('img')
}

describe('mediaUrl', () => {
  it('绝对地址相对化到当前文档，签名串保留在 query 里', () => {
    expect(mediaUrl('https://nas.example:8090/thumbs/a.jpg?sig=abc&exp=1')).toBe(
      '/thumbs/a.jpg?sig=abc&exp=1',
    )
  })

  it('已经是相对地址时原样返回', () => {
    expect(mediaUrl('/thumbs/a.jpg?sig=abc')).toBe('/thumbs/a.jpg?sig=abc')
  })

  it('空值返回空串（卡片不会去请求 "null"）', () => {
    expect(mediaUrl(null)).toBe('')
    expect(mediaUrl(undefined)).toBe('')
    expect(mediaUrl('')).toBe('')
  })
})

describe('setImageSource / mediaToken', () => {
  it('每次赋值都递增 token，过期回调据此作废', () => {
    const img = makeImage()
    const first = setImageSource(img, '/thumbs/a.jpg?sig=1')
    const second = setImageSource(img, '/thumbs/a.jpg?sig=2')

    expect(second).toBe(first + 1)
    expect(mediaToken(img)).toBe(second)
  })

  it('写入的是相对化后的地址', () => {
    const img = makeImage()
    setImageSource(img, 'https://nas.example:8090/thumbs/a.jpg?sig=1')
    expect(img.getAttribute('src')).toBe('/thumbs/a.jpg?sig=1')
  })
})

describe('waitForImage', () => {
  it('token 仍有效时加载成功 → true，并补调原有 onload', async () => {
    const img = makeImage()
    const token = setImageSource(img, '/thumbs/a.jpg?sig=1')
    let previousCalls = 0
    const previous = () => {
      previousCalls += 1
    }
    img.onload = previous

    const pending = waitForImage(img, token)
    img.onload?.(new Event('load'))

    await expect(pending).resolves.toBe(true)
    expect(previousCalls).toBe(1)
  })

  it('token 仍有效时加载失败 → false', async () => {
    const img = makeImage()
    const token = setImageSource(img, '/thumbs/a.jpg?sig=1')

    const pending = waitForImage(img, token)
    img.onerror?.(new Event('error'))

    await expect(pending).resolves.toBe(false)
  })

  it('token 已被新一次赋值作废 → 不结算，也不误调原有 onload', async () => {
    const img = makeImage()
    setImageSource(img, '/thumbs/a.jpg?sig=1')
    const stale = mediaToken(img)
    setImageSource(img, '/thumbs/a.jpg?sig=2')

    let previousCalls = 0
    img.onload = () => {
      previousCalls += 1
    }

    void waitForImage(img, stale)
    img.onload?.(new Event('load'))
    await Promise.resolve()

    expect(previousCalls).toBe(0)
  })

  it('结算后把 onload / onerror 原样还回去', async () => {
    const img = makeImage()
    const token = setImageSource(img, '/thumbs/a.jpg?sig=1')
    const previousLoad = () => {}
    const previousError = () => {}
    img.onload = previousLoad
    img.onerror = previousError

    const pending = waitForImage(img, token)
    img.onload?.(new Event('load'))
    await pending

    expect(img.onload).toBe(previousLoad)
    expect(img.onerror).toBe(previousError)
  })
})

describe('mediaDelay', () => {
  it('指数退避：第 n 次是 2000ms × 2^n，抖动 ±25%', () => {
    const random = vi.spyOn(Math, 'random').mockReturnValue(0)
    expect(mediaDelay(0)).toBe(Math.round(MEDIA_RETRY_BASE_MS * 0.75))
    expect(mediaDelay(1)).toBe(Math.round(MEDIA_RETRY_BASE_MS * 2 * 0.75))
    random.mockRestore()

    for (let attempt = 0; attempt < MEDIA_RETRY_LIMIT; attempt += 1) {
      const base = MEDIA_RETRY_BASE_MS * Math.pow(2, attempt)
      const delay = mediaDelay(attempt)
      expect(delay).toBeGreaterThanOrEqual(Math.round(base * 0.75))
      expect(delay).toBeLessThanOrEqual(Math.round(base * 1.25))
    }
  })

  it('重试上限与基数没有在重构里被改小', () => {
    expect(MEDIA_RETRY_BASE_MS).toBe(2000)
    expect(MEDIA_RETRY_LIMIT).toBe(2)
  })
})
