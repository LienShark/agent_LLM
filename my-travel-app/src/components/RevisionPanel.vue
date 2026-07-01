<script setup>
import RevisionDaySuggestionCard from './RevisionDaySuggestionCard.vue'

defineProps({
  revision: {
    type: Object,
    required: true,
  },
  selectedDays: {
    type: Object,
    default: () => ({}),
  },
})

const emit = defineEmits([
  'apply-all',
  'apply-selected',
  'discard',
  'toggle-day',
  'revision-activity-drag-start',
])

function money(value) {
  if (value == null || value === '') return '—'
  const n = Number(value)
  if (!Number.isFinite(n)) return String(value)
  return `TWD ${n.toLocaleString()}`
}

function forwardRevisionDrag(day, idx, line, patch) {
  emit('revision-activity-drag-start', patch.day, idx, line, patch)
}
</script>

<template>
  <section class="revision-panel">
    <div class="revision-head">
      <div>
        <div class="revision-kicker">AI 修改 · 尚未套用</div>
        <h3>修訂提案</h3>
      </div>
      <span class="revision-status">等待確認</span>
    </div>

    <p class="revision-reply">{{ revision.reply }}</p>

    <div v-if="revision.comparison" class="comparison-grid">
      <div class="comparison-cell">
        <span>原方案</span>
        <strong>{{ money(revision.comparison.original_total) }}</strong>
      </div>
      <div class="comparison-cell">
        <span>新方案</span>
        <strong>{{ money(revision.comparison.new_total) }}</strong>
      </div>
      <div class="comparison-cell">
        <span>差額</span>
        <strong
          :class="{
            cheaper: Number(revision.comparison.diff || 0) < 0,
            pricier: Number(revision.comparison.diff || 0) > 0,
          }"
        >
          {{ money(revision.comparison.diff) }}
        </strong>
      </div>
      <p v-if="revision.comparison.note" class="comparison-note">
        {{ revision.comparison.note }}
      </p>
    </div>

    <ul v-if="revision.change_summary?.length" class="revision-summary">
      <li v-for="(item, idx) in revision.change_summary" :key="idx">{{ item }}</li>
    </ul>

    <div v-if="revision.day_patches?.length" class="patch-list">
      <RevisionDaySuggestionCard
        v-for="patch in revision.day_patches"
        :key="patch.day"
        :patch="patch"
        :selected="!!selectedDays[patch.day]"
        @toggle-day="(day, checked) => emit('toggle-day', day, checked)"
        @revision-activity-drag-start="forwardRevisionDrag"
      />
    </div>

    <div v-else-if="revision.proposed_plan" class="top-level-change">
      這次提案主要修改日期、費用、住宿或航班等總體資訊；每日行程暫不改動。
    </div>

    <div class="revision-actions">
      <button type="button" class="btn-primary" @click="emit('apply-all')">全部套用</button>
      <button
        v-if="revision.day_patches?.length"
        type="button"
        class="btn-secondary"
        @click="emit('apply-selected')"
      >
        套用勾選天數
      </button>
      <button type="button" class="btn-secondary" @click="emit('discard')">保留原方案</button>
    </div>
  </section>
</template>

<style scoped>
.revision-panel {
  margin-bottom: 14px;
  padding: 16px;
  border: 1px solid #b8c2ff;
  border-radius: 10px;
  background: #f7f8ff;
  box-shadow: 0 1px 6px rgba(77, 91, 180, 0.08);
}

.revision-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 10px;
}

.revision-kicker {
  color: #4f5fd8;
  font-size: 12px;
  font-weight: 700;
}

.revision-head h3 {
  margin: 2px 0 0;
  font-size: 18px;
  color: #1f2937;
}

.revision-status {
  padding: 4px 9px;
  border-radius: 999px;
  background: #e9edff;
  color: #4a56a8;
  font-size: 12px;
  font-weight: 700;
  white-space: nowrap;
}

.revision-reply {
  margin: 0 0 12px;
  color: #374151;
  line-height: 1.55;
  white-space: pre-wrap;
}

.comparison-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 8px;
  margin: 12px 0;
}

.comparison-cell {
  padding: 10px;
  border: 1px solid #d9def7;
  border-radius: 8px;
  background: #fff;
}

.comparison-cell span {
  display: block;
  color: #6b7280;
  font-size: 12px;
}

.comparison-cell strong {
  display: block;
  margin-top: 4px;
  color: #111827;
}

.comparison-cell .cheaper {
  color: #047857;
}

.comparison-cell .pricier {
  color: #b91c1c;
}

.comparison-note {
  grid-column: 1 / -1;
  margin: 0;
  color: #4b5563;
  font-size: 13px;
}

.revision-summary {
  margin: 12px 0;
  padding-left: 20px;
  color: #374151;
}

.patch-list {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.day-patch-card,
.suggestion-day-card {
  padding: 12px;
  border: 1px solid #d9def7;
  border-radius: 10px;
  background: #fff;
}

.suggestion-day-card {
  border-left: 4px solid #2f7d3a;
  background: #fbfffb;
}

.suggestion-day-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 10px;
}

.suggestion-day-head h4 {
  margin: 2px 0 4px;
  color: #1f2937;
  font-size: 16px;
}

.suggestion-day-head p {
  margin: 0;
  color: #55705b;
  font-size: 12px;
  line-height: 1.45;
}

.patch-check {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 10px;
  color: #374151;
  font-weight: 700;
}

.diff-columns {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 10px;
}

.diff-box {
  padding: 10px;
  border: 1px solid #edf0f7;
  border-radius: 8px;
  background: #fafafa;
}

.diff-box.proposed {
  background: #f2f8f3;
  border-color: #cce7cf;
}

.diff-label {
  margin-bottom: 6px;
  color: #6b7280;
  font-size: 12px;
  font-weight: 700;
}

.diff-box strong {
  display: block;
  margin-bottom: 6px;
  color: #1f2937;
}

.diff-box pre {
  margin: 0;
  color: #374151;
  font-family: inherit;
  font-size: 13px;
  line-height: 1.55;
  white-space: pre-wrap;
}

.revision-activity-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.suggestion-empty {
  margin: 0;
  color: #374151;
  font-family: inherit;
  font-size: 13px;
  line-height: 1.55;
  white-space: pre-wrap;
}

.before-details {
  margin-top: 10px;
  padding: 8px 10px;
  border-radius: 8px;
  background: #f7f8fc;
  color: #4b5563;
  font-size: 12px;
}

.before-details summary {
  cursor: pointer;
  color: #4a56a8;
  font-weight: 700;
}

.before-details strong {
  display: block;
  margin: 8px 0 4px;
  color: #374151;
}

.before-details pre {
  margin: 0;
  color: #4b5563;
  font-family: inherit;
  line-height: 1.5;
  white-space: pre-wrap;
}

.revision-activity-row {
  display: grid;
  grid-template-columns: 26px minmax(0, 1fr);
  gap: 8px;
  align-items: flex-start;
  padding: 7px 8px;
  border: 1px solid #d7ead9;
  border-radius: 8px;
  background: #fff;
  color: #31533a;
  font-size: 13px;
  line-height: 1.45;
  cursor: grab;
}

.revision-activity-row:hover {
  background: #f7fcf7;
  border-color: #a8d4ae;
}

.revision-drag-handle {
  color: #2f7d3a;
  font-size: 13px;
  line-height: 1.3;
  text-align: center;
}

.patch-reason,
.top-level-change {
  margin: 10px 0 0;
  padding: 8px 10px;
  border-radius: 8px;
  background: #fffaf0;
  color: #6b4d12;
  font-size: 13px;
  line-height: 1.45;
}

.revision-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 14px;
}

.btn-primary,
.btn-secondary {
  border-radius: 8px;
  padding: 8px 14px;
  font-size: 13px;
  font-weight: 700;
  cursor: pointer;
}

.btn-primary {
  border: none;
  background: #4f46e5;
  color: white;
}

.btn-secondary {
  border: 1px solid #d1d5db;
  background: white;
  color: #374151;
}

@media (max-width: 760px) {
  .comparison-grid,
  .diff-columns {
    grid-template-columns: 1fr;
  }
}
</style>
