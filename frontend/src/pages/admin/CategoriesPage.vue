<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { adminGet, adminPost, fetchChannels, saveChannels, type PickerChannel } from '../../api/admin'
import { parseFieldError } from '../../admin/format'
import SubmitButton from '../../components/admin/SubmitButton.vue'
import { confirmDanger } from '../../composables/useConfirm'
import { trapFocus } from '../../composables/useFocusTrap'
import { useNotifyStore } from '../../stores/notify'
import { useSessionStore } from '../../stores/session'

/**
 * 分类配置（/admin/categories）。
 *
 * 动效（ui-motion skill）/ 交互：
 *   - 221 行内插入：新增分类行撑开 0.54s 带轻回弹（.row-insert），光标落到名称输入；
 *   - 217 批量塌陷（单行）：删除确认后行收起 0.42s ease-in-out（.row-leave），下方行平滑补位；
 *   - 04 提交按钮三连变：保存成功后变绿画勾；
 *   - 21 实时打勾（只取 blur 必填校验）：名称/目录名离开输入框时校验；
 *   - 96 确认对话框：恢复备份 / 删除行 / 清空保存。
 * 表单字段契约（name_{i} / category_{i} / sources_{i} / rule_*_{i} / count）与
 * parse_channel_form 解析一一对应（见 app/admin.py）。
 */
const notify = useNotifyStore()
const session = useSessionStore()

interface RuleState {
  min_width: string
  min_height: string
  min_size_kb: string
  max_size_mb: string
  max_pixels: string
  phash_distance: string
  dhash_distance: string
  history_limit: string
  phash_enabled: string
}

interface Row {
  key: number
  name: string
  category: string
  enabled: boolean
  sources: string
  rules: RuleState
  count: number
  open: boolean
  leaving: boolean
  inserting: boolean
  touched: { name: boolean; category: boolean }
}

function emptyRules(): RuleState {
  return {
    min_width: '', min_height: '', min_size_kb: '', max_size_mb: '', max_pixels: '',
    phash_distance: '', dhash_distance: '', history_limit: '', phash_enabled: 'inherit',
  }
}

const RULE_FIELDS: { key: keyof RuleState; label: string; min?: string; max?: string; step?: string }[] = [
  { key: 'min_width', label: '最小宽度', min: '0' },
  { key: 'min_height', label: '最小高度', min: '0' },
  { key: 'min_size_kb', label: '最小体积 KB', min: '0' },
  { key: 'max_size_mb', label: '最大体积 MB', min: '0', step: '0.1' },
  { key: 'max_pixels', label: '最大像素数', min: '0' },
  { key: 'phash_distance', label: 'pHash 距离', min: '0', max: '64' },
  { key: 'dhash_distance', label: 'dHash 距离', min: '0', max: '64' },
  { key: 'history_limit', label: '历史补采量', min: '0' },
]

const rows = ref<Row[]>([])
const backups = ref<string[]>([])
const loadError = ref('')
const loadErrorField = ref<{ index: number; field: 'name' | 'category' | 'sources' } | null>(null)
const search = ref('')
const hideDisabled = ref(false)
const dirty = ref(false)
const loading = ref(true)
const restoreName = ref('')
const restoring = ref(false)
const searchRef = ref<HTMLInputElement | null>(null)
let nextKey = 1

function normalizeDownload(download: Record<string, unknown> | undefined): { rules: RuleState; open: boolean } {
  const rules = emptyRules()
  const src = download || {}
  const mapping: [keyof RuleState, string][] = [
    ['min_width', 'min_width'], ['min_height', 'min_height'], ['min_size_kb', 'min_size_kb'],
    ['max_size_mb', 'max_size_mb'], ['max_pixels', 'max_pixels'],
    ['phash_distance', 'phash_distance'], ['dhash_distance', 'dhash_distance'],
    ['history_limit', 'history_limit'],
  ]
  let any = false
  for (const [rk, dk] of mapping) {
    const v = src[dk]
    if (v !== undefined && v !== null && v !== '') {
      rules[rk] = String(v)
      any = true
    }
  }
  if (src.phash_enabled === true) { rules.phash_enabled = 'on'; any = true }
  else if (src.phash_enabled === false) { rules.phash_enabled = 'off'; any = true }
  else { rules.phash_enabled = 'inherit' }
  return { rules, open: any }
}

async function load(): Promise<void> {
  loading.value = true
  loadError.value = ''
  try {
    const d = await fetchChannels()
    rows.value = (d.channels || []).map((ch) => {
      const { rules, open } = normalizeDownload(ch.download)
      const cat = String(ch.category || '')
      return {
        key: nextKey++,
        name: String(ch.name || ''),
        category: cat,
        enabled: ch.enabled !== false,
        sources: (ch.sources || []).join('\n'),
        rules,
        count: Number((d.counts || {})[cat] || 0),
        open,
        leaving: false,
        inserting: false,
        touched: { name: false, category: false },
      }
    })
    backups.value = d.backups || []
    dirty.value = false
  } catch (error) {
    loadError.value = error instanceof Error ? error.message : '读取分类配置失败'
  } finally {
    loading.value = false
  }
}

/* ── 派生 ── */
const filteredRows = computed(() => {
  const q = search.value.trim().toLowerCase()
  return rows.value.filter((row) => {
    if (hideDisabled.value && !row.enabled) return false
    if (!q) return true
    return `${row.name} ${row.category} ${row.sources}`.toLowerCase().includes(q)
  })
})

const resultCount = computed(() =>
  search.value.trim() ? `${filteredRows.value.length} / ${rows.value.length} 个分类` : `${rows.value.length} 个分类`,
)

const emptyFilterText = computed(() =>
  rows.value.length ? '没有匹配的分类，请换一个关键词。' : '还没有分类，点击“新增分类”开始配置。',
)

const showEmptyFilter = computed(() => filteredRows.value.length === 0)

function rowTitle(row: Row): string {
  return row.name.trim() || '未命名分类'
}
function sourceCount(row: Row): number {
  return row.sources.split(/\r?\n/).filter((l) => l.trim()).length
}
function overrideCount(row: Row): number {
  let n = 0
  for (const f of RULE_FIELDS) if (row.rules[f.key] !== '') n += 1
  if (row.rules.phash_enabled !== 'inherit') n += 1
  return n
}
function ruleBadge(row: Row): string {
  const n = overrideCount(row)
  return n ? `已覆盖 ${n} 项` : '使用全局设置'
}
function fieldErrorOf(row: Row, field: 'name' | 'category'): string {
  if (row.touched[field] && !row[field].trim()) {
    return field === 'name' ? '名称不能为空' : '目录名不能为空'
  }
  const fe = loadErrorField.value
  const idx = rows.value.indexOf(row)
  if (fe && fe.index === idx && fe.field === field) return loadError.value
  return ''
}

/* ── 行操作 ── */
function markDirty(): void {
  dirty.value = true
}

function addRow(): void {
  const row: Row = {
    key: nextKey++, name: '', category: '', enabled: true, sources: '',
    rules: emptyRules(), count: 0, open: false, leaving: false, inserting: true,
    touched: { name: false, category: false },
  }
  rows.value.push(row)
  dirty.value = true
  window.setTimeout(() => {
    row.inserting = false
  }, 600)
}

async function removeRow(row: Row): Promise<void> {
  const ok = await confirmDanger(`确认删除“${rowTitle(row)}”分类配置？保存后才会生效。`, '删除')
  if (!ok) return
  row.leaving = true
  window.setTimeout(() => {
    rows.value = rows.value.filter((r) => r.key !== row.key)
    dirty.value = true
  }, 420)
}

function batchToggle(enable: boolean): void {
  for (const row of rows.value) row.enabled = enable
  dirty.value = true
}

function toggleHideDisabled(): void {
  hideDisabled.value = !hideDisabled.value
}

/* ── 提交 ── */
async function doSave(): Promise<void> {
  const pairs: [string, string][] = [['csrf', session.csrf], ['count', String(rows.value.length)]]
  rows.value.forEach((row, i) => {
    pairs.push([`name_${i}`, row.name])
    pairs.push([`category_${i}`, row.category])
    pairs.push([`sources_${i}`, row.sources])
    if (row.enabled) pairs.push([`enabled_${i}`, '1'])
    for (const f of RULE_FIELDS) {
      if (row.rules[f.key] !== '') pairs.push([`rule_${f.key}_${i}`, row.rules[f.key]])
    }
    if (row.rules.phash_enabled !== 'inherit') pairs.push([`rule_phash_enabled_${i}`, row.rules.phash_enabled])
  })
  try {
    const res = await saveChannels(pairs)
    dirty.value = false
    loadError.value = ''
    loadErrorField.value = null
    notify.ok(res.message || '配置已保存并应用。')
  } catch (error) {
    loadError.value = error instanceof Error ? error.message : '保存失败'
    loadErrorField.value = parseFieldError(loadError.value)
    throw error
  }
}

async function doRestore(): Promise<void> {
  if (!restoreName.value) return
  if (!(await confirmDanger(`恢复备份 ${restoreName.value} 后将覆盖当前配置，确认继续？`, '恢复'))) return
  restoring.value = true
  try {
    const res = await adminPost<{ ok: boolean; message?: string }>('/admin/restore', {
      csrf: session.csrf,
      backup: restoreName.value,
    })
    notify.ok(res.message || '配置备份已恢复并应用。')
    await load()
  } catch (error) {
    notify.error(error instanceof Error ? error.message : '恢复失败')
  } finally {
    restoring.value = false
  }
}

/* ── 频道选择器（97 弹窗：锚定在行内按钮附近弹出；Telegrap 弹到 body，加焦点陷阱） ── */
const pickerPanelRef = ref<HTMLElement | null>(null)
let pickerTrap: (() => void) | null = null

function releasePickerTrap(): void {
  if (pickerTrap) {
    pickerTrap()
    pickerTrap = null
  }
  document.body.classList.remove('picker-open')
}
const picker = reactive({
  open: false,
  rowKey: 0,
  loading: false,
  error: '',
  channels: [] as PickerChannel[],
  selected: new Set<string>(),
  query: '',
  busy: false,
})

const pickerFiltered = computed(() => {
  const q = picker.query.trim().toLowerCase()
  if (!q) return picker.channels
  return picker.channels.filter(
    (c) =>
      (c.title || '').toLowerCase().includes(q) ||
      (c.ref || '').toLowerCase().includes(q) ||
      (c.username || '').toLowerCase().includes(q),
  )
})

function lineMatchesChannel(line: string, ch: PickerChannel): boolean {
  if (!line) return false
  if (ch.ref && ch.ref !== '@' && line.includes(ch.ref)) return true
  if (ch.id && line.includes(String(ch.id))) return true
  return false
}

function channelTypeText(t: string): string {
  const map: Record<string, string> = { channel: '频道', supergroup: '超级群', group: '群组', bot: '机器人', user: '私聊' }
  return map[t] || t || '频道'
}

function openPicker(row: Row): void {
  picker.rowKey = row.key
  picker.open = true
  // 旧实现靠 body.picker-open{overflow:hidden} 锁背景滚动；Vue 版必须自己挂这个类，
  // 否则弹层打开时主列表仍可滚动（且 admin.css 里那条规则会变成死规则）。
  document.body.classList.add('picker-open')
  void nextTick(() => {
    if (pickerPanelRef.value && picker.open) {
      pickerTrap = trapFocus(pickerPanelRef.value, { restore: false })
    }
  })
  picker.query = ''
  picker.error = ''
  picker.selected = new Set()
  const lines = row.sources.split(/\r?\n/).map((s) => s.trim()).filter(Boolean)
  picker.channels = []
  picker.loading = true
  adminGet<PickerChannel[]>('/admin/api/account-channels')
    .then((data) => {
      picker.channels = Array.isArray(data) ? data : []
      for (const line of lines) {
        for (const ch of picker.channels) {
          if (lineMatchesChannel(line, ch)) picker.selected.add(ch.ref)
        }
      }
    })
    .catch((error: unknown) => {
      picker.error = `获取频道列表失败：${error instanceof Error ? error.message : '网络错误'}，可手动输入。`
    })
    .finally(() => {
      picker.loading = false
    })
}

function refreshPicker(): void {
  picker.loading = true
  picker.error = ''
  adminGet<PickerChannel[]>('/admin/api/account-channels?refresh=1')
    .then((data) => {
      picker.channels = Array.isArray(data) ? data : []
    })
    .catch((error: unknown) => {
      picker.error = `获取频道列表失败：${error instanceof Error ? error.message : '网络错误'}，可手动输入。`
    })
    .finally(() => {
      picker.loading = false
    })
}

function togglePickerItem(ref: string): void {
  const next = new Set(picker.selected)
  if (next.has(ref)) next.delete(ref)
  else next.add(ref)
  picker.selected = next
}

function applyPicker(): void {
  const row = rows.value.find((r) => r.key === picker.rowKey)
  if (row) {
    const originals = row.sources.split(/\r?\n/).map((s) => s.trim()).filter(Boolean)
    const keep = originals.filter((line) => !picker.channels.some((ch) => lineMatchesChannel(line, ch)))
    const merged = keep.slice()
    for (const ref of picker.selected) if (!merged.includes(ref)) merged.push(ref)
    row.sources = merged.join('\n')
    dirty.value = true
  }
  releasePickerTrap()
  picker.open = false
}

function pickerClose(): void {
  releasePickerTrap()
  picker.open = false
}

function onKeydown(event: KeyboardEvent): void {
  if (picker.open && event.key === 'Escape') {
    event.stopPropagation()
    releasePickerTrap()
    picker.open = false
  }
}

function onBeforeUnload(event: BeforeUnloadEvent): void {
  if (dirty.value) {
    event.preventDefault()
    event.returnValue = ''
  }
}

onMounted(() => {
  window.addEventListener('keydown', onKeydown)
  window.addEventListener('beforeunload', onBeforeUnload)
  void load()
})
onBeforeUnmount(() => {
  releasePickerTrap()
  window.removeEventListener('keydown', onKeydown)
  window.removeEventListener('beforeunload', onBeforeUnload)
})
</script>

<template>
  <section class="config-section" id="categories" aria-labelledby="categories-title">
    <div class="section-head">
      <div>
        <span class="eyebrow">CONFIGURATION</span>
        <h2 id="categories-title">分类监控</h2>
      </div>
      <div class="search-box ui-form">
        <label for="category-search" class="sr-only">搜索分类</label>
        <input
          id="category-search"
          ref="searchRef"
          v-model="search"
          type="search"
          placeholder="搜索名称、目录或来源"
          autocomplete="off"
        />
      </div>
    </div>

    <form id="config-form" novalidate @submit.prevent>
      <div class="toolbar">
        <div class="toolbar-meta" aria-live="polite">
          <span id="result-count">{{ resultCount }}</span>
          <span class="dirty-indicator" id="dirty-indicator" :hidden="!dirty">有未保存修改</span>
        </div>
        <div class="toolbar-actions">
          <button type="button" class="secondary" @click="batchToggle(true)">全部启用</button>
          <button type="button" class="secondary" @click="batchToggle(false)">全部停用</button>
          <button type="button" class="secondary" id="toggle-disabled" @click="toggleHideDisabled">{{ hideDisabled ? '显示停用' : '隐藏停用' }}</button>
          <button type="button" class="secondary" @click="addRow">＋ 新增分类</button>
          <SubmitButton kind="primary" :action="doSave">保存并应用</SubmitButton>
        </div>
      </div>

      <div class="empty-filter" id="empty-filter" :hidden="!showEmptyFilter">{{ emptyFilterText }}</div>

      <div id="rows" class="rows-grid">
        <section
          v-for="(row, i) in filteredRows"
          :key="row.key"
          class="category-row ui-card"
          :class="{ 'row-insert': row.inserting, 'row-leave': row.leaving }"
          :aria-labelledby="`category-title-${i}`"
        >
          <div class="row-head wide">
            <div class="row-identity">
              <span class="row-index" aria-hidden="true">#{{ String(i + 1).padStart(2, '0') }}</span>
              <div>
                <h3 class="row-title" :id="`category-title-${i}`">{{ rowTitle(row) }}</h3>
                <div class="row-meta">
                  <span class="status" :class="row.enabled ? 'on' : 'off'"><i></i>{{ row.enabled ? '监控中' : '已停用' }}</span>
                  <span class="count">{{ row.count }} 张</span>
                  <span class="source-count">{{ sourceCount(row) }} 个来源</span>
                </div>
              </div>
            </div>
            <div class="row-head-tools">
              <label class="switch-field">
                <span><b>启用监控</b></span>
                <span class="switch"><input v-model="row.enabled" class="enabled-input" type="checkbox" @change="markDirty"><i aria-hidden="true"></i></span>
              </label>
              <button type="button" class="danger" :aria-label="`删除分类 ${rowTitle(row)}`" @click="removeRow(row)">删除</button>
            </div>
          </div>

          <label class="field">
            <span>显示名称</span>
            <input
              v-model="row.name"
              class="name-input"
              maxlength="80"
              autocomplete="off"
              required
              :aria-invalid="fieldErrorOf(row, 'name') ? 'true' : undefined"
              :aria-describedby="fieldErrorOf(row, 'name') ? `err-name-${i}` : undefined"
              @input="markDirty"
              @blur="row.touched.name = true"
            />
            <small>用于控制台与通知显示</small>
            <small v-if="fieldErrorOf(row, 'name')" class="ui-help ui-field-error" role="alert" :id="`err-name-${i}`">{{ fieldErrorOf(row, 'name') }}</small>
          </label>

          <label class="field">
            <span>存储目录</span>
            <input
              v-model="row.category"
              class="category-input"
              maxlength="80"
              autocomplete="off"
              required
              :aria-invalid="fieldErrorOf(row, 'category') ? 'true' : undefined"
              :aria-describedby="fieldErrorOf(row, 'category') ? `err-category-${i}` : undefined"
              @input="markDirty"
              @blur="row.touched.category = true"
            />
            <small>图片保存到该分类目录</small>
            <small v-if="fieldErrorOf(row, 'category')" class="ui-help ui-field-error" role="alert" :id="`err-category-${i}`">{{ fieldErrorOf(row, 'category') }}</small>
          </label>

          <div class="field wide">
            <span>频道来源</span>
            <textarea
              v-model="row.sources"
              class="sources-input"
              rows="4"
              placeholder="@channel_name&#10;https://t.me/channel_name&#10;-1001234567890"
              @input="markDirty"
            ></textarea>
            <div class="sources-actions">
              <button type="button" class="picker-btn" @click="openPicker(row)">从我的频道选择</button>
            </div>
            <small>每行一个 @用户名、t.me 链接或频道 ID</small>
          </div>

          <details class="rules wide" :open="row.open" @toggle="row.open = ($event.target as HTMLDetailsElement).open">
            <summary>
              <span class="rule-summary-copy"><b>分类独立规则</b><small>留空则继承全局设置</small></span>
              <span class="rule-count">{{ ruleBadge(row) }}</span>
              <i class="chevron" aria-hidden="true"></i>
            </summary>
            <div class="rule-grid">
              <label v-for="f in RULE_FIELDS" :key="f.key">{{ f.label }}
                <input
                  v-model="row.rules[f.key]"
                  type="number"
                  :min="f.min"
                  :max="f.max"
                  :step="f.step"
                  placeholder="继承"
                  @input="markDirty"
                />
              </label>
              <label>相似图去重
                <select v-model="row.rules.phash_enabled" @change="markDirty">
                  <option value="inherit">继承</option>
                  <option value="on">启用</option>
                  <option value="off">关闭</option>
                </select>
              </label>
            </div>
          </details>
        </section>
      </div>
    </form>

    <div v-if="backups.length" class="backup-panel">
      <div><b>配置备份</b><small>恢复前会再备份一次当前配置</small></div>
      <form class="restore" @submit.prevent="doRestore">
        <label class="sr-only" for="backup-select">选择配置备份</label>
        <select id="backup-select" v-model="restoreName" required>
          <option value="" disabled>选择配置备份</option>
          <option v-for="name in backups" :key="name" :value="name">{{ name }}</option>
        </select>
        <button type="submit" class="warning" :disabled="restoring">{{ restoring ? '恢复中…' : '恢复配置备份' }}</button>
      </form>
    </div>
  </section>

  <Teleport to="body">
    <div v-if="picker.open" class="picker-overlay" @click.self="pickerClose">
      <div ref="pickerPanelRef" class="picker-panel ui-form" role="dialog" aria-modal="true" aria-label="选择频道来源">
        <div class="picker-head">
          <h3>从我的频道 / 群选择</h3>
          <div class="picker-tools">
            <input v-model="picker.query" class="picker-search" type="search" placeholder="搜索名称或用户名…" aria-label="搜索频道" />
            <button type="button" class="picker-refresh" title="重新从 Telegram 拉取" @click="refreshPicker">刷新列表</button>
            <button type="button" class="picker-close" aria-label="关闭" @click="pickerClose">×</button>
          </div>
        </div>
        <div class="picker-count">{{ picker.channels.length }} 个频道 / 已选 {{ picker.selected.size }}</div>
        <div class="picker-list">
          <div v-if="picker.loading" class="picker-empty">加载中…</div>
          <div v-else-if="picker.error" class="picker-empty">{{ picker.error }}</div>
          <div v-else-if="!picker.channels.length" class="picker-empty">未获取到频道/群列表（Telegram 连接或账号会话异常），可手动输入。</div>
          <div v-else-if="!pickerFiltered.length" class="picker-empty">没有匹配「{{ picker.query }}」的频道。</div>
          <template v-else>
            <label v-for="ch in pickerFiltered" :key="ch.ref || String(ch.id)" class="picker-item">
              <input type="checkbox" :checked="picker.selected.has(ch.ref)" @change="togglePickerItem(ch.ref)" />
              <span class="picker-info">
                <b>{{ ch.title || ch.ref || String(ch.id || '') }}</b>
                <small>{{ ch.ref }} · {{ channelTypeText(ch.type) }}{{ ch.members ? ' · ' + ch.members.toLocaleString('zh-CN') + ' 成员' : '' }}</small>
              </span>
            </label>
          </template>
        </div>
        <div class="picker-foot">
          <span class="picker-hint">勾选要设为频道来源的频道/群，可多选</span>
          <span class="picker-btns">
            <button type="button" class="picker-cancel" @click="pickerClose">取消</button>
            <button type="button" class="picker-ok primary" @click="applyPicker">确定</button>
          </span>
        </div>
      </div>
    </div>
  </Teleport>
</template>
