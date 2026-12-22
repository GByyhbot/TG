<script setup lang="ts">
import { useGallery } from '../../gallery/store'

/** 筛选面板 + 已生效条件 chips（对应 gallery.js 的 filterPanel / renderActiveChips）。 */
const store = useGallery()
</script>

<template>
  <div
    class="filter-panel"
    id="filterPanel"
    :class="{ open: store.filterPanelOpen.value }"
  >
    <div>
      <label class="f-label" for="filterChannel">来源频道</label>
      <select id="filterChannel" v-model="store.filters.channel">
        <option value="">全部频道</option>
        <option
          v-for="option in store.channelOptions.value"
          :key="option.value"
          :value="option.value"
        >{{ option.label }}</option>
      </select>
    </div>
    <div>
      <label class="f-label" for="filterMinW">最小宽度</label>
      <input id="filterMinW" v-model="store.filters.minW" type="number" min="0" placeholder="不限" value="" />
    </div>
    <div>
      <label class="f-label" for="filterMaxW">最大宽度</label>
      <input id="filterMaxW" v-model="store.filters.maxW" type="number" min="0" placeholder="不限" value="" />
    </div>
    <div>
      <label class="f-label" for="filterMinH">最小高度</label>
      <input id="filterMinH" v-model="store.filters.minH" type="number" min="0" placeholder="不限" value="" />
    </div>
    <div>
      <label class="f-label" for="filterMaxH">最大高度</label>
      <input id="filterMaxH" v-model="store.filters.maxH" type="number" min="0" placeholder="不限" value="" />
    </div>
    <div>
      <label class="f-label" for="filterRatio">宽高比</label>
      <select id="filterRatio" v-model="store.filters.ratio">
        <option value="">全部</option>
        <option value="landscape">横图</option>
        <option value="portrait">竖图</option>
        <option value="square">方形</option>
      </select>
    </div>
    <div>
      <label class="f-label" for="filterDateFrom">起始日期</label>
      <input
        id="filterDateFrom"
        v-model="store.filters.dateFrom"
        type="date"
        :min="store.dateMin.value || undefined"
        :max="store.dateMax.value || undefined"
      />
    </div>
    <div>
      <label class="f-label" for="filterDateTo">结束日期</label>
      <input
        id="filterDateTo"
        v-model="store.filters.dateTo"
        type="date"
        :min="store.dateMin.value || undefined"
        :max="store.dateMax.value || undefined"
      />
    </div>
    <div class="filter-actions">
      <button class="primary" id="filterApply" type="button" @click="store.applyFilters()">应用筛选</button>
      <button class="reset" id="filterReset" type="button" @click="store.resetFilters()">重置</button>
    </div>
  </div>
  <div class="active-filters" id="activeFilters" :hidden="!store.chips.value.length">
    <span
      v-for="chip in store.chips.value"
      :key="chip.key"
      class="filter-chip"
    >{{ chip.label }}<button type="button" title="移除该条件" @click="store.removeChip(chip.key)">×</button></span>
    <button
      v-if="store.chips.value.length"
      type="button"
      class="filter-chip ui-clear-all"
      title="一键清除全部筛选条件"
      @click="store.resetFilters()"
    >清除全部</button>
  </div>
</template>
