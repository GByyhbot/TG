<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { fetchPublicKey, savePublicKey } from '../../api/admin'
import CopyButton from '../../components/admin/CopyButton.vue'
import SubmitButton from '../../components/admin/SubmitButton.vue'
import { useNotifyStore } from '../../stores/notify'

/**
 * API 管理（/admin/api）：接口密钥 + 用法示例。
 *   动效：40 复制变勾（CopyButton）；96 保存密钥走提交流程；字段级错误落到 #err-api-key
 *        （pattern 与后端 [A-Za-z0-9_\-]{4,64} 同口径，浏览器自拦也写同一条说明）。
 */
const notify = useNotifyStore()

const apiKey = ref('')
const enabled = ref(false)
const loading = ref(true)
const errorText = ref('')

const keyPattern = computed(() => /^[A-Za-z0-9_-]{4,64}$/)

const examples = computed(() => [
  { tag: '随机图', text: `/api/random?api_key=${apiKey.value}` },
  { tag: '指定分类', text: `/api/random?type=coser&api_key=${apiKey.value}` },
  { tag: '批量 N 张', text: `/api/random?count=10&api_key=${apiKey.value}` },
  { tag: '返回 JSON', text: `/api/random?format=json&api_key=${apiKey.value}` },
])

function validate(): string {
  const v = apiKey.value.trim()
  if (!v) return '请输入接口密钥'
  if (!keyPattern.value.test(v)) return '仅支持字母 / 数字 / 下划线 / 短横线，长度 4-64 位'
  return ''
}

async function onSave(): Promise<void> {
  errorText.value = validate()
  if (errorText.value) throw new Error(errorText.value)
  try {
    const res = await savePublicKey(apiKey.value.trim())
    enabled.value = true
    notify.ok(res.message || 'API 密钥已保存并生效。')
  } catch (error) {
    errorText.value = error instanceof Error ? error.message : '保存失败，请重试。'
    throw error
  }
}

onMounted(async () => {
  try {
    const d = await fetchPublicKey()
    apiKey.value = d.api_key || ''
    enabled.value = !!d.enabled
  } catch (error) {
    errorText.value = error instanceof Error ? error.message : '读取接口密钥失败'
  } finally {
    loading.value = false
  }
})
</script>

<template>
  <section class="config-section" id="public-api" aria-labelledby="public-api-title">
    <div class="section-head">
      <div>
        <span class="eyebrow">API MANAGEMENT</span>
        <h2 id="public-api-title">API 管理</h2>
      </div>
      <span class="api-badge" :class="enabled ? 'on' : 'off'"><i></i>{{ enabled ? '已启用' : '未启用' }}</span>
    </div>

    <div class="api-panel">
      <div class="api-card api-setup">
        <div class="api-card-head"><b>接口密钥</b></div>
        <form class="api-key-form" @submit.prevent="onSave">
          <div class="api-key-row">
            <label class="sr-only" for="api-key-input">接口密钥</label>
            <input
              id="api-key-input"
              v-model="apiKey"
              type="text"
              name="api_key"
              maxlength="64"
              required
              :pattern="'[A-Za-z0-9_\\-]{4,64}'"
              autocomplete="off"
              spellcheck="false"
              :aria-invalid="errorText ? 'true' : undefined"
              :aria-describedby="errorText ? 'err-api-key' : undefined"
              :disabled="loading"
              @input="errorText = ''"
            />
            <SubmitButton kind="primary" :action="onSave" :disabled="loading">保存密钥</SubmitButton>
          </div>
          <small class="api-hint">4-64 位字母 / 数字 / 下划线 / 短横线</small>
          <small class="ui-help ui-field-error" role="alert" id="err-api-key" :hidden="!errorText">{{ errorText }}</small>
        </form>
      </div>

      <div class="api-card api-examples">
        <div class="api-card-head"><b>用法示例</b><span class="api-examples-hint">点击复制</span></div>
        <div v-for="ex in examples" :key="ex.tag" class="code-line">
          <span class="code-tag">{{ ex.tag }}</span>
          <code>{{ ex.text }}</code>
          <CopyButton :text="ex.text" :label="'复制'" />
        </div>
      </div>
    </div>
  </section>
</template>
