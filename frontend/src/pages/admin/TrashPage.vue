<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { decideSimilar, fetchTrashList, type TrashItem } from '../../api/admin'
import { fmtBytes } from '../../admin/format'
import { confirmDanger } from '../../composables/useConfirm'
import { useNotifyStore } from '../../stores/notify'

/**
 * 回收站（/admin/trash）：已回收图片集中管理，支持恢复 / 彻底删除 / 清空。
 *
 * 动效（ui-motion skill）：
 *   - 15 骨架屏扫光：首屏 6 张骨架卡（与真实卡片同形），成功/失败两条路径都会收起；
 *   - 17 加载更多：滚动哨兵 + 「加载更多」按钮（保留分页器与总数/占用统计）；
 *     新卡片下方 24px 滑入 450ms（错开 50ms），有「没有更多了」与失败重试；
 *   - 217 批量塌陷：恢复/删除后卡片收起；
 *   - 96 确认对话框：彻底删除（danger）、清空回收站（danger ×2）。
 *   - 分页保留：顶部统计始终是全表总数（review.trash_totals），不是当前页。
 */
const notify = useNotifyStore()

const loading = ref(true)
const busy = ref(false)
const busyId = ref<number | null>(null)
const items = ref<TrashItem[]>([])
const total = ref(0)
const totalBytes = ref(0)
const retainDays = ref(7)
const pageSize = ref(60)
const loaded = ref(0)
const hasMore = ref(false)
const message = ref('')
const failedImages = ref<Set<string>>(new Set())
const leaving = ref<Set<number>>(new Set())
const newIds = ref<Set<number>>(new Set())
const sentinel = ref<HTMLElement | null>(null)
let observer: IntersectionObserver | null = null
let loadSeq = 0
let messageTimer: number | null = null

/** 操作反馈只保留几秒，后续静默刷新不再把它清掉。 */
function setMessage(text: string, autoClearMs = 6000): void {
  message.value = text
  if (messageTimer !== null) window.clearTimeout(messageTimer)
  messageTimer = text ? window.setTimeout(() => { message.value = ''; messageTimer = null }, autoClearMs) : null
}

const statsText = computed(() => {
  const space = fmtBytes(totalBytes.value)
  const suffix = space ? ` · 占用约 ${space}（按记录的文件大小合计）` : (total.value ? ' · 占用空间暂不可统计' : '')
  return `当前 ${total.value} 张${suffix}`
})

const moreMeta = computed(() => {
  if (!total.value) return ''
  return loaded.value < total.value ? `已显示 ${loaded.value} / ${total.value} 张，向下滚动继续加载` : `已加载全部 ${total.value} 张`
})

function remainLabel(created: number): string {
  const elapsedDays = Math.floor((Date.now() / 1000 - created) / 86400)
  const remain = retainDays.value - elapsedDays
  if (remain <= 0) return '保留期已满，等待自动清理'
  return `剩 ${remain} 天`
}

function fileName(info: TrashItem['image_id_info'], id: number): string {
  const path = String(info?.file_path || '')
  return path.split('/').pop() || `#${id}`
}

function markFailed(id: number): void {
  const next = new Set(failedImages.value)
  next.add(String(id))
  failedImages.value = next
}function isFailed(id: number): boolean {
  return failedImages.value.has(String(id))
}

function applyStats(data: { total?: number; total_bytes?: number; retain_days?: number; limit?: number; has_more?: boolean }): void {
  if (typeof data.retain_days === 'number' && data.retain_days > 0) retainDays.value = data.retain_days
  if (typeof data.limit === 'number' && data.limit > 0) pageSize.value = data.limit
  if (typeof data.total === 'number') total.value = data.total
  if (typeof data.total_bytes === 'number') totalBytes.value = data.total_bytes
  hasMore.value = !!data.has_more
}

async function load(force = false): Promise<void> {
  if (busy.value && !force) return
  const seq = ++loadSeq
  if (!force) loading.value = true
  try {
    const data = await fetchTrashList(0, Math.max(pageSize.value, loaded.value))
    if (seq !== loadSeq) return
    applyStats(data)
    items.value = data.items
    loaded.value = data.items.length
    failedImages.value = new Set()
  } catch (error) {
    if (seq !== loadSeq) return
    message.value = error instanceof Error ? error.message : '加载失败'
    notify.error(message.value)
  } finally {
    if (seq === loadSeq) loading.value = false
  }
}

async function loadMore(): Promise<void> {
  if (busy.value || loading.value || !hasMore.value) return
  busy.value = true
  try {
    const data = await fetchTrashList(loaded.value, pageSize.value)
    applyStats(data)
    const known = new Set(items.value.map((it) => it.image_id))
    const fresh = data.items.filter((it) => !known.has(it.image_id))
    if (!fresh.length) {
      hasMore.value = false
      return
    }
    items.value = [...items.value, ...fresh]
    loaded.value += fresh.length
    const ids = new Set(newIds.value)
    for (const it of fresh) ids.add(it.image_id)
    newIds.value = ids
    window.setTimeout(() => {
      const next = new Set(newIds.value)
      for (const it of fresh) next.delete(it.image_id)
      newIds.value = next
    }, 900)
  } catch (error) {
    message.value = error instanceof Error ? error.message : '加载更多失败，请重试'
  } finally {
    busy.value = false
  }
}

function removeCards(ids: number[]): void {
  leaving.value = new Set(ids)
  window.setTimeout(() => {
    items.value = items.value.filter((it) => !ids.includes(it.image_id))
    const remain = new Set([...newIds.value].filter((id) => !ids.includes(id)))
    newIds.value = remain
    leaving.value = new Set()
  }, 460)
}

async function submit(action: 'restore' | 'purge', id: number): Promise<void> {
  if (busy.value) return
  busy.value = true
  busyId.value = id
  try {
    const result = await decideSimilar(action, [id])
    if (action === 'purge' && result.purged === 1) {
      removeCards([id])
      setMessage(`已彻底删除 1 张${result.freed_bytes ? '，释放 ' + fmtBytes(result.freed_bytes) : ''}${result.skipped ? '，跳过 ' + result.skipped + ' 张' : ''}`)
    } else if (result.done && result.done.length) {
      removeCards(result.done)
      setMessage(action === 'restore' ? `已恢复 ${result.done.length} 张` : '操作已保存')
    } else if (result.skipped) {
      setMessage(result.error || `已跳过 ${result.skipped} 张（任务进行中）`)
    } else {
      setMessage(result.error || '操作失败')
    }
    if (!result.ok) notify.error(message.value)
    // 静默刷新统计（不闪骨架、不清提示；已加载窗口保持，便于补位）
    window.setTimeout(() => void load(true), 500)
  } catch (error) {
    setMessage(error instanceof Error ? error.message : '操作失败')
    notify.error(message.value)
  } finally {
    busy.value = false
    busyId.value = null
  }
}

async function purgeOne(item: TrashItem): Promise<void> {
  const name = fileName(item.image_id_info, item.image_id)
  if (!(await confirmDanger(`彻底删除 ${name}（#${item.image_id}）？\n回收文件与缩略图将被立即清除，此操作不可恢复。`, '彻底删除'))) return
  await submit('purge', item.image_id)
}

async function restoreOne(item: TrashItem): Promise<void> {
  await submit('restore', item.image_id)
}

async function purgeAll(): Promise<void> {
  if (busy.value) return
  if (!(await confirmDanger(`清空回收站：${statsText.value}。\n仅彻底删除保留期内的已回收图片，进行中的移动/恢复任务会跳过。确定继续？`, '继续'))) return
  if (!(await confirmDanger('最后确认：彻底删除后无法恢复（哈希记录仍保留以防重复采集）。确定清空？', '清空'))) return
  busy.value = true
  try {
    const result = await decideSimilar('purge-all', [])
    const parts = [`彻底删除 ${result.purged || 0} 张`]
    if (result.freed_bytes) parts.push(`释放 ${fmtBytes(result.freed_bytes)}`)
    parts.push(`跳过 ${result.skipped || 0} 张`)
    setMessage(parts.join('，'))
    notify.ok(message.value)
    items.value = []
    loaded.value = 0
    await load(true)
  } catch (error) {
    setMessage(error instanceof Error ? error.message : '清空失败')
    notify.error(message.value)
  } finally {
    busy.value = false
  }
}

onMounted(() => {
  void load()
  if ('IntersectionObserver' in window && sentinel.value) {
    observer = new IntersectionObserver(
      (entries) => {
        if (entries.some((e) => e.isIntersecting)) void loadMore()
      },
      { rootMargin: '300px 0px' },
    )
    observer.observe(sentinel.value)
  }
})

onBeforeUnmount(() => {
  observer?.disconnect()
  if (messageTimer !== null) window.clearTimeout(messageTimer)
})
</script>

<template>
  <div class="trash-wrap">
    <section class="ui-card trash-card">
      <div class="trash-card-head">
        <div class="sh-left">
          <span class="eyebrow">TRASH</span>
          <h2 class="trash-title">回收站</h2>
        </div>
        <p class="trash-stats" id="trash-stats">{{ loading && !total ? '正在加载…' : statsText }}</p>
        <div class="trash-tools">
          <button type="button" id="reload" class="btn secondary" :disabled="busy || loading" @click="load()">刷新列表</button>
          <button type="button" id="purge-all" class="btn danger" :disabled="busy || total === 0" @click="purgeAll">清空回收站</button>
        </div>
      </div>
      <p class="sub">已移入回收站的图片在此集中管理；到期由维护任务自动清理，哈希记录始终保留、不会重复采集。<b>彻底删除不可恢复</b>（仅清除回收文件与缩略图）；移入后保留 <b id="retain-days">{{ retainDays }}</b> 天，进行中的移动/恢复任务会被跳过。</p>
      <div id="message" role="status" aria-live="polite" class="trash-message" :class="{ notice: !!message }">{{ message }}</div>
    </section>

    <section class="ui-card trash-card">
      <h3>已回收图片</h3>
      <div id="trash-grid" :aria-busy="loading ? 'true' : 'false'">
        <template v-if="loading && !items.length">
          <div v-for="i in 6" :key="`sk-${i}`" class="trash-skel" aria-hidden="true">
            <span class="ui-skeleton sk-img"></span>
            <span class="ui-skeleton sk-line"></span>
            <span class="ui-skeleton sk-line sk-short"></span>
          </div>
        </template>
        <template v-else-if="items.length">
          <article
            v-for="(item, i) in items"
            :key="item.image_id"
            class="trash-item"
            :class="{ 'trash-enter': newIds.has(item.image_id), 'trash-leave': leaving.has(item.image_id) }"
            :data-id="item.image_id"
            :style="{ '--i': String(newIds.has(item.image_id) ? Math.min(i, 12) : 0) }"
          >
            <figure :class="{ 'img-failed': isFailed(item.image_id) }">
              <img :src="`/admin/similar/image/${item.image_id}`" :alt="`回收图片 #${item.image_id}`" loading="lazy" @error="markFailed(item.image_id)" />
            </figure>
            <div class="trash-meta">
              <span class="name">{{ fileName(item.image_id_info, item.image_id) }}</span>
              <span class="row">分类：{{ item.image_id_info?.category || '—' }} · 频道：{{ item.image_id_info?.channel_title || '—' }}</span>
              <span>移入时间：{{ new Date((item.created || 0) * 1000).toLocaleString() }}</span>
            </div>
            <span class="trash-remain" :class="{ expired: (item.created || 0) * 1000 <= Date.now() - retainDays * 86400000 }">{{ remainLabel(item.created || 0) }}</span>
            <div class="trash-item-actions">
              <button type="button" :disabled="busy" @click="restoreOne(item)">{{ busyId === item.image_id ? '处理中…' : '恢复' }}</button>
              <button type="button" class="danger-btn" :disabled="busy" @click="purgeOne(item)">{{ busyId === item.image_id ? '处理中…' : '彻底删除' }}</button>
            </div>
          </article>
        </template>
        <div v-else class="ui-empty">
          <div>🗑</div>
          <div>回收站为空</div>
          <div>从相似审核移入回收站的图片会出现在这里。</div>
        </div>
      </div>

      <div class="ui-load-more" id="trash-more-box" :hidden="!loaded">
        <button type="button" class="ui-load-more-btn" id="trash-more" :hidden="!hasMore" :disabled="busy" @click="loadMore">{{ busy ? '加载中…' : '加载更多' }}</button>
        <span class="ui-load-more-meta" id="trash-more-meta" role="status" aria-live="polite">{{ moreMeta }}</span>
      </div>
      <div id="trash-sentinel" ref="sentinel" aria-hidden="true"></div>
    </section>
  </div>
</template>
