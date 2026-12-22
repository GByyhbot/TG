<script setup lang="ts">
import { onBeforeUnmount, onMounted } from 'vue'
import { useGallery } from '../../gallery/store'

/** 随机背景设置浮层（对应 gallery.js 的 bgSettings / randomBg / scheduleBg）。 */
const store = useGallery()

function close(): void {
  store.setSettingsOpen(false)
}

onMounted(() => document.addEventListener('click', close))
onBeforeUnmount(() => document.removeEventListener('click', close))
</script>

<template>
  <div class="settings-wrap">
    <button
      id="settingsToggle"
      class="settings-trigger"
      type="button"
      :aria-expanded="store.settingsOpen.value ? 'true' : 'false'"
      aria-controls="backgroundSettings"
      title="随机背景设置"
      @click.stop="store.setSettingsOpen(!store.settingsOpen.value)"
    ><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><rect x="3" y="4" width="18" height="16" rx="3"></rect><circle cx="9" cy="10" r="2"></circle><path d="m5 18 4.4-4.3a2 2 0 0 1 2.8 0l1.4 1.4 1.2-1.2a2 2 0 0 1 2.8 0L20 16.3"></path></svg></button>
    <aside
      id="backgroundSettings"
      class="settings-popover"
      :hidden="!store.settingsOpen.value"
      @click.stop
    >
      <p class="section-label">随机背景设置</p>
      <div class="field">
        <label for="backgroundCategory">背景分类</label>
        <div class="input-row">
          <select
            id="backgroundCategory"
            v-model="store.bgCat.value"
            :disabled="store.bgDisabled.value"
            @change="store.selectBgCat()"
          >
            <option v-if="store.bgDisabled.value" value="">请先加载分类</option>
            <option
              v-for="option in store.bgOptions.value"
              :key="option.value"
              :value="option.value"
            >{{ option.label }}</option>
          </select>
          <button
            id="bgRefresh"
            class="icon-button"
            type="button"
            title="重新加载分类"
            @click="store.loadCategories()"
          >↻</button>
        </div>
      </div>
      <div class="input-row">
        <button
          id="randomBackground"
          class="secondary bg-random"
          type="button"
          :disabled="store.bgBusy.value"
          @click="store.randomBg(true)"
        >更换随机背景</button>
        <button
          id="bgPauseToggle"
          class="secondary bg-pause"
          type="button"
          :title="store.bgPaused.value ? '继续自动切换' : '暂停自动切换'"
          @click="store.toggleBgPause()"
        >{{ store.bgPaused.value ? '▶' : '❚❚' }}</button>
      </div>
      <p class="auto-note" id="bgAutoNote">
        {{ store.bgPaused.value ? '已暂停自动切换（点击 ▶ 继续）' : '背景每 15-30 秒自动切换' }}
      </p>
      <p id="bgMessage" class="hint" :class="store.bgMessage.value.kind">
        {{ store.bgMessage.value.text }}
      </p>
    </aside>
  </div>
</template>
