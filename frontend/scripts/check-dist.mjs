#!/usr/bin/env node
/**
 * 产物 CSP 静态扫描（方案 docs/frontend-refactor-plan.md §2.8 / §3.2-3）。
 *
 * 公开页的 CSP 是 `script-src 'self'`（无 unsafe-inline），管理台还禁 data: 资源，
 * 所以构建产物里不允许出现任何「会被 CSP 拦掉」的东西：
 *   1. 无 src 的 <script>（内联脚本不执行，页面会白屏）；
 *   2. on*= 内联事件属性；
 *   3. <style> 块与 style= 内联样式（style-src 同样没有 unsafe-inline）；
 *   4. data: 资源引用（管理台 CSP 无 img-src/font-src，回落 default-src 'self'）。
 * 另外核对两件与「视觉冻结 / 首帧不闪色」直接相关的结构：
 *   5. /ui-theme.js 必须排在所有样式表之前；
 *   6. 页面引用的每个 /assets/* 文件真实存在，且文件名带内容 hash。
 *
 * 由 `npm run build` 末尾调用；镜像里的同名检查见 tests/test_frontend_dist.py。
 */
import { readFileSync, existsSync, readdirSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'

const dist = resolve(fileURLToPath(new URL('../dist', import.meta.url)))
const problems = []

if (!existsSync(dist)) {
  console.error(`[check-dist] 找不到产物目录：${dist}`)
  process.exit(1)
}

// 4 个入口页：门户 / 图库 / 控制台（/admin* + /admin/login 共用 admin.html）/ TG 登录
const PAGES = ['portal.html', 'gallery.html', 'admin.html', 'tg-login.html']
const INLINE_SCRIPT = /<script(?![^>]*\bsrc=)[^>]*>/i
const INLINE_EVENT = /\son[a-z]+\s*=/i
const STYLE_BLOCK = /<style/i
const INLINE_STYLE_ATTR = /\sstyle\s*=\s*["']/i
const DATA_URI = /(?:src|href)\s*=\s*["']data:/i
const ASSET_REF = /(?:src|href)\s*=\s*["'](\/[^"']+)["']/g
const STYLESHEET = /<link[^>]+rel=["']stylesheet["'][^>]*>/gi
const HASHED = /^\/assets\/[A-Za-z0-9._-]+-[A-Za-z0-9_-]{6,}\.(js|css|svg|png|webp|woff2)$/

for (const page of PAGES) {
  const file = join(dist, page)
  if (!existsSync(file)) {
    problems.push(`${page} 缺失：多入口构建必须产出全部入口页`)
    continue
  }
  const html = readFileSync(file, 'utf-8')

  if (INLINE_SCRIPT.test(html)) problems.push(`${page} 出现无 src 的 <script>（CSP script-src 'self' 下不执行）`)
  if (INLINE_EVENT.test(html)) problems.push(`${page} 出现 on*= 内联事件属性`)
  if (STYLE_BLOCK.test(html)) problems.push(`${page} 出现 <style> 块`)
  if (INLINE_STYLE_ATTR.test(html)) problems.push(`${page} 出现 style= 内联样式`)
  if (DATA_URI.test(html)) problems.push(`${page} 引用了 data: 资源`)

  const refs = [...html.matchAll(ASSET_REF)].map((m) => m[1])
  for (const ref of refs) {
    if (!ref.startsWith('/assets/')) continue
    if (!HASHED.test(ref)) problems.push(`${page} 引用的 ${ref} 文件名缺内容 hash（immutable 缓存会失效不掉）`)
    const target = join(dist, ref.replace(/^\//, ''))
    if (!existsSync(target)) problems.push(`${page} 引用的 ${ref} 在产物里不存在`)
  }

  const themeAt = html.indexOf('/ui-theme.js')
  if (themeAt === -1) {
    problems.push(`${page} 没有引入 /ui-theme.js（主题唯一来源，首帧会闪色）`)
  } else {
    for (const match of html.matchAll(STYLESHEET)) {
      if (match.index < themeAt) {
        problems.push(`${page} 的样式表排在 /ui-theme.js 之前：首帧会先闪深色`)
        break
      }
    }
  }
}

const assetsDir = join(dist, 'assets')
if (!existsSync(assetsDir)) {
  problems.push('assets/ 目录缺失')
} else {
  const assets = readdirSync(assetsDir)
  if (!assets.some((name) => name.endsWith('.js'))) problems.push('assets/ 里没有 JS 产物')
  if (!assets.some((name) => name.endsWith('.css'))) problems.push('assets/ 里没有 CSS 产物')
}

if (problems.length) {
  console.error('[check-dist] 产物不合规：')
  for (const problem of problems) console.error(`  - ${problem}`)
  process.exit(1)
}

console.log(`[check-dist] OK：${PAGES.join(' / ')} 无内联脚本/事件/样式，资源均带 hash 且存在`)
