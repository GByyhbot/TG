<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { decideSimilar, fetchSimilarList } from '../../api/admin'
import { useNotifyStore } from '../../stores/notify'
import type { SimilarItem, SimilarImageInfo } from '../../types/api'

/**
 * 相似审核（/admin/similar）：并排对比 + 逐组决策（移入回收站 / 保留两张）+ 回收站快捷恢复。
 *
 * 动效（ui-motion skill）与交互：
 *   - 15 骨架屏扫光（首屏 4 个候选骨架 + 1 个回收站骨架，与真实卡片同形）；
 *   - 300ms 交叉淡入：并排比较图（取消 72 横向滑，对比场景需要同时看清两张）；
 *   - 217 批量塌陷：决策后卡片收起（0.42s，错开 0.07s）再移除；
 *   - 96 确认：移入回收站 / 保留 / 恢复均不弹确认（可逆操作），彻底删除走 danger 确认；
 *   - 键盘：←/→ 切换候选，1=移入回收站 2=保留两张 s=批量回收勾选项（与旧 similar.js 同）；
 *   - 「顶栏唯一当前页」：侧栏 is-context 弱高亮由 AdminLayout 统一处理。
 */
const notify = useNotifyStore()

const loading = ref(true)
const busy = ref(false)
const candidates = ref<SimilarItem[]>([])
const trash = ref<SimilarItem[]>([])
const checked = ref<Set<number>>(new Set())
const leaving = ref<Set<number>>(new Set())
const hoverId = ref<number | null>(null)
const processed = ref(0)
const message = ref('')
const failedImages = ref<Set<string>>(new Set())

const progressText = computed(() => {
  const list = candidates.value
  if (!list.length) return '候选已清空'
  const idx = hoverId.value !== null ? list.findIndex((c) => idOf(c) === hoverId.value) : -1
  return `第 ${idx >= 0 ? idx + 1 : '–'} / ${list.length} 组 · 已处理 ${processed.value} 组`
})

const activeText = computed(() => {
  const list = candidates.value
  const idx = hoverId.value !== null ? list.findIndex((c) => idOf(c) === hoverId.value) : -1
  return idx >= 0 ? `第 ${idx + 1} / ${list.length} 组` : '未选中候选组 · ←/→ 切换'
})

const activeIdx = computed(() => {
  if (hoverId.value === null) return -1
  return candidates.value.findIndex((c) => idOf(c) === hoverId.value)
})

function idOf(item: SimilarItem): number {
  return item.drop_id || item.image_id || 0
}

function imgSrc(id: number | undefined): string {
  return `/admin/similar/image/${id}`
}

function picCaption(info: SimilarImageInfo | undefined, title: string, id: number | undefined): string {
  const i = info || {}
  return `${title} #${id} · ${i.width || 0}×${i.height || 0} · ${((Number(i.size_bytes) || 0) / 1048576).toFixed(2)} MB${i.favorite ? ' · 已收藏' : ''}`
}

function markFailed(key: string): void {
  const next = new Set(failedImages.value)
  next.add(key)
  failedImages.value = next
}

function isFailed(key: string): boolean {
  return failedImages.value.has(key)
}

function setHover(item: SimilarItem): void {
  hoverId.value = idOf(item)
}

function toggleCheck(id: number): void {
  const next = new Set(checked.value)
  if (next.has(id)) next.delete(id)
  else next.add(id)
  checked.value = next
}

async function load(): Promise<void> {
  if (busy.value) return
  busy.value = true
  loading.value = true
  message.value = ''
  try {
    const d = await fetchSimilarList()
    candidates.value = d.candidates || []
    trash.value = d.trash || []
    hoverId.value = null
    checked.value = new Set()
    failedImages.value = new Set()
  } catch (error) {
    message.value = error instanceof Error ? error.message : '加载失败'
    notify.error(message.value)
  } finally {
    loading.value = false
    busy.value = false
  }
}

async function submit(action: 'recycle' | 'keep' | 'restore', ids: number[], card?: SimilarItem): Promise<void> {
  if (busy.value || !ids.length) return
  busy.value = true
  try {
    const result = await decideSimilar(action, ids)
    const done = result.done || []
    if (result.ok && done.length) {
      processed.value += done.length
      // 217：先标记收起，再移出
      leaving.value = new Set(done)
      window.setTimeout(() => {
        candidates.value = candidates.value.filter((c) => !done.includes(idOf(c)))
        trash.value = trash.value.filter((c) => !done.includes(c.image_id || 0))
        leaving.value = new Set()
      }, 460)
      if (card && hoverId.value === idOf(card)) hoverId.value = null
    }
    message.value = result.ok ? '操作已保存' : result.error || '操作失败'
    if (!result.ok) notify.error(message.value)
  } catch (error) {
    message.value = error instanceof Error ? error.message : '操作失败'
    notify.error(message.value)
  } finally {
    busy.value = false
  }
}

async function bulkRecycle(): Promise<void> {
  const ids = [...checked.value]
  if (!ids.length) {
    message.value = '请先勾选要批量回收的候选图片'
    return
  }
  await submit('recycle', ids)
}

function currentCard(): SimilarItem | null {
  if (hoverId.value === null) return null
  return candidates.value.find((c) => idOf(c) === hoverId.value) || null
}

function onKeydown(event: KeyboardEvent): void {
  const target = event.target as HTMLElement | null
  if (target && /^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName)) return
  if (event.ctrlKey || event.metaKey || event.altKey) return
  const list = candidates.value
  if (!list.length) return
  if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') {
    let idx = activeIdx.value
    if (event.key === 'ArrowLeft') idx = Math.max(0, idx < 0 ? 0 : idx - 1)
    else idx = Math.min(list.length - 1, idx < 0 ? 0 : idx + 1)
    hoverId.value = idOf(list[idx])
    const el = document.querySelector(`[data-sim-id="${hoverId.value}"]`)
    el?.scrollIntoView({ behavior: 'smooth', block: 'center' })
  } else if (event.key === '1') {
    const card = currentCard()
    if (card) void submit('recycle', [idOf(card)], card)
  } else if (event.key === '2') {
    const card = currentCard()
    if (card) void submit('keep', [idOf(card)], card)
  } else if (event.key === 's' || event.key === 'S') {
    void bulkRecycle()
  }
}

onMounted(() => {
  window.addEventListener('keydown', onKeydown)
  void load()
})
onBeforeUnmount(() => window.removeEventListener('keydown', onKeydown))
</script>

<template>
  <div class="sim-wrap">
    <section class="ui-card sim-card">
      <div class="sim-card-head">
        <div class="sh-left">
          <span class="eyebrow">SIMILAR</span>
          <h2 class="sim-title">相似图审核与回收站</h2>
        </div>
        <div class="sh-right">
          <p class="sim-progress" id="sim-progress" aria-live="polite">{{ progressText }}</p>
          <div class="sim-tools">
            <button type="button" id="reload" class="btn secondary" :disabled="loading || busy" @click="load">刷新列表</button>
            <button type="button" id="bulk" class="btn primary" :disabled="busy" @click="bulkRecycle">将选中候选移入回收站</button>
          </div>
        </div>
      </div>
      <p class="sub">比较两张原图后再确认。收藏、分辨率、文件大小依次作为保留建议；哈希得分仅供参考。</p>
      <div id="message" role="status" aria-live="polite" :class="{ notice: !!message }">{{ message }}</div>
    </section>

    <section class="ui-card sim-card">
      <h3>待确认候选</h3>
      <p class="sub">每次展示最多 100 项，处理后刷新可查看后续候选。</p>
      <div id="candidates" :aria-busy="loading ? 'true' : 'false'">
        <template v-if="loading && !candidates.length">
          <div v-for="i in 4" :key="`sk-${i}`" class="sim-skel" aria-hidden="true">
            <div class="pair"><span class="ui-skeleton sk-img"></span><span class="ui-skeleton sk-img"></span></div>
            <span class="ui-skeleton sk-line"></span>
            <span class="ui-skeleton sk-line sk-short"></span>
          </div>
        </template>
        <template v-else-if="candidates.length">
          <article
            v-for="item in candidates"
            :key="`c-${idOf(item)}`"
            class="sim-item sim-enter"
            :class="{ 'is-active': hoverId === idOf(item), 'sim-leave': leaving.has(idOf(item)) }"
            :data-sim-id="idOf(item)"
            :data-id="idOf(item)"
            @mouseenter="setHover(item)"
            @focusin="setHover(item)"
            @click="setHover(item)"
          >
            <div class="pair">
              <figure class="keep" :class="{ 'img-failed': isFailed(`keep-${item.keep_id}`) }">
                <img :src="imgSrc(item.keep_id)" :alt="`建议保留 #${item.keep_id}`" loading="lazy" @error="markFailed(`keep-${item.keep_id}`)" />
                <figcaption>{{ picCaption(item.keep_id_info, '建议保留', item.keep_id) }}</figcaption>
              </figure>
              <figure :class="{ 'img-failed': isFailed(`drop-${idOf(item)}`) }">
                <img :src="imgSrc(idOf(item))" :alt="`候选 #${idOf(item)}`" loading="lazy" @error="markFailed(`drop-${idOf(item)}`)" />
                <figcaption>{{ picCaption(item.drop_id_info, '候选', idOf(item)) }}</figcaption>
              </figure>
            </div>
            <p class="sim-hash">pHash {{ (100 * (64 - Number(item.phash_distance || 0)) / 64).toFixed(1) }}% · dHash {{ (100 * (64 - Number(item.dhash_distance || 0)) / 64).toFixed(1) }}%</p>
            <div class="choices">
              <label><input type="checkbox" :checked="checked.has(idOf(item))" @change="toggleCheck(idOf(item))" /> 选择此候选</label>
              <button type="button" :disabled="busy" @click.stop="submit('recycle', [idOf(item)], item)">移入回收站</button>
              <button type="button" :disabled="busy" @click.stop="submit('keep', [idOf(item)], item)">保留两张</button>
            </div>
          </article>
        </template>
        <p v-else-if="!loading">暂无候选，请从图库检测发起相似图扫描。</p>
      </div>
    </section>

    <section class="ui-card sim-card">
      <h3>回收站 <a class="trash-page-link" href="/admin/trash">打开回收站页面 →</a></h3>
      <div id="trash" :aria-busy="loading ? 'true' : 'false'">
        <div v-if="loading && !trash.length && !candidates.length" class="sim-skel" aria-hidden="true">
          <div class="pair"><span class="ui-skeleton sk-img"></span></div>
          <span class="ui-skeleton sk-line"></span>
          <span class="ui-skeleton sk-line sk-short"></span>
        </div>
        <template v-else-if="trash.length">
          <article
            v-for="item in trash"
            :key="`t-${item.image_id}`"
            class="sim-item sim-enter"
            :data-id="item.image_id"
            @mouseenter="setHover(item)"
          >
            <div class="pair">
              <figure :class="{ 'img-failed': isFailed(`trash-${item.image_id}`) }">
                <img :src="imgSrc(item.image_id)" :alt="`回收图片 #${item.image_id}`" loading="lazy" @error="markFailed(`trash-${item.image_id}`)" />
                <figcaption>{{ picCaption(item.image_id_info, '回收图片', item.image_id) }}</figcaption>
              </figure>
            </div>
            <p class="sim-hash">移入时间：{{ new Date((item.created || 0) * 1000).toLocaleString() }}</p>
            <div class="choices">
              <button type="button" :disabled="busy" @click.stop="submit('restore', [item.image_id || 0])">恢复图片</button>
            </div>
          </article>
        </template>
        <p v-else-if="!loading">回收站为空</p>
      </div>
    </section>
  </div>

  <div class="sim-actionbar" id="sim-actionbar" :class="{ idle: activeIdx < 0 }">
    <span class="sim-active" id="sim-active" title="悬停或点按候选卡片选择当前组，←/→ 键切换；快捷键：1=移入回收站 2=保留两张 s=批量回收勾选项。确认后候选移入回收站并保留 7 天。">{{ activeText }}</span>
    <span class="sim-actionbar-btns">
      <button type="button" id="bar-recycle" class="ui-btn danger" :disabled="activeIdx < 0 || busy" @click="currentCard() && submit('recycle', [idOf(currentCard()!)], currentCard()!)">移入回收站</button>
      <button type="button" id="bar-keep" class="ui-btn primary" :disabled="activeIdx < 0 || busy" @click="currentCard() && submit('keep', [idOf(currentCard()!)], currentCard()!)">保留两张</button>
    </span>
  </div>
</template>
