<script setup>
defineProps({
  patch: {
    type: Object,
    required: true,
  },
  selected: {
    type: Boolean,
    default: false,
  },
  compact: {
    type: Boolean,
    default: false,
  },
})

const emit = defineEmits(['toggle-day', 'revision-activity-drag-start'])

function activityLines(content) {
  return String(content || '')
    .split(/\n/)
    .map((s) => s.trim())
    .filter(Boolean)
}

function onRevisionDragStart(event, patch, idx, line) {
  if (event?.dataTransfer) {
    event.dataTransfer.effectAllowed = 'copyMove'
    event.dataTransfer.setData('text/plain', line)
  }
  emit('revision-activity-drag-start', patch.day, idx, line, patch)
}
</script>

<template>
  <div class="suggestion-day-card" :class="{ compact }">
    <div class="suggestion-day-head">
      <div>
        <div class="suggestion-kicker">新的建議行程</div>
        <h4>Day {{ patch.day }} - {{ patch.after?.title || patch.before?.title || 'AI 建議版' }}</h4>
        <p>原本 Day {{ patch.day }} 仍保留，可把這裡的活動拖進正式版本。</p>
      </div>
      <label class="patch-check">
        <input
          type="checkbox"
          :checked="selected"
          @change="emit('toggle-day', patch.day, $event.target.checked)"
        />
        整天套用
      </label>
    </div>

    <div v-if="activityLines(patch.after?.content).length" class="revision-activity-list">
      <div
        v-for="(line, idx) in activityLines(patch.after?.content)"
        :key="`${patch.day}-${idx}-${line}`"
        class="revision-activity-row"
        draggable="true"
        @dragstart.stop="onRevisionDragStart($event, patch, idx, line)"
      >
        <span class="revision-drag-handle">☰</span>
        <span>{{ line }}</span>
      </div>
    </div>
    <pre v-else class="suggestion-empty">{{ patch.after?.content }}</pre>

    <details class="before-details">
      <summary>查看原本 Day {{ patch.day }}</summary>
      <strong>{{ patch.before?.title || `Day ${patch.day}` }}</strong>
      <pre>{{ patch.before?.content }}</pre>
    </details>

    <p v-if="patch.reason" class="patch-reason">{{ patch.reason }}</p>
  </div>
</template>

<style scoped>
.suggestion-day-card {
  padding: 12px;
  border: 1px solid #d9def7;
  border-left: 4px solid #2f7d3a;
  border-radius: 10px;
  background: #fbfffb;
}

.suggestion-day-card.compact {
  height: 100%;
  box-sizing: border-box;
}

.suggestion-day-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 10px;
}

.suggestion-kicker {
  margin-bottom: 6px;
  color: #6b7280;
  font-size: 12px;
  font-weight: 700;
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
  color: #374151;
  font-size: 12px;
  font-weight: 700;
  white-space: nowrap;
}

.revision-activity-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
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

.patch-reason {
  margin: 10px 0 0;
  padding: 8px 10px;
  border-radius: 8px;
  background: #fffaf0;
  color: #6b4d12;
  font-size: 13px;
  line-height: 1.45;
}

@media (max-width: 960px) {
  .suggestion-day-head {
    flex-direction: column;
  }
}
</style>
