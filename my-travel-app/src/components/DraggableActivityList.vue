<script setup>
import { ref } from 'vue'

const props = defineProps({
  day: {
    type: Number,
    required: true,
  },
  title: {
    type: String,
    default: '',
  },
  activities: {
    type: Array,
    default: () => [],
  },
  detail: {
    type: Boolean,
    default: false,
  },
  dirty: {
    type: Boolean,
    default: false,
  },
  getRoutePill: {
    type: Function,
    default: () => '',
  },
  getAlternativeCount: {
    type: Function,
    default: () => 0,
  },
  getAlternatives: {
    type: Function,
    default: () => [],
  },
  formatAlternativeMeta: {
    type: Function,
    default: () => '',
  },
})

const emit = defineEmits([
  'drag-start',
  'drop-on-day',
  'drop-replace',
  'move-to-parking',
  'toggle-kept',
  'open-activity',
  'open-alternative',
  'candidate-drag-start',
  'request-revalidate',
  'request-ai-at-slot',
  'enter-day',
])

const expandedAlternatives = ref({})
const activeAiSlot = ref(null)
const aiSlotText = ref('')

function slotKey(index) {
  return `${props.day}-${index}`
}

function alternativesOpen(index) {
  return !!expandedAlternatives.value[slotKey(index)]
}

function toggleAlternatives(index) {
  const key = slotKey(index)
  expandedAlternatives.value = {
    ...expandedAlternatives.value,
    [key]: !expandedAlternatives.value[key],
  }
}

function openSlotAi(index) {
  activeAiSlot.value = index
  aiSlotText.value = ''
}

function cancelSlotAi() {
  activeAiSlot.value = null
  aiSlotText.value = ''
}

function submitSlotAi(index) {
  const text = String(aiSlotText.value || '').trim()
  if (!text) return
  emit('request-ai-at-slot', props.day, index, text)
  cancelSlotAi()
}

function onDropBefore(index) {
  emit('drop-on-day', props.day, index)
}

function onDropReplace(index) {
  emit('drop-replace', props.day, index)
}

function onDropEnd() {
  emit('drop-on-day', props.day, props.activities.length)
}

function prepareDrag(event, label = 'activity') {
  if (!event?.dataTransfer) return
  event.dataTransfer.effectAllowed = 'move'
  event.dataTransfer.setData('text/plain', label)
}

function onActivityDragStart(event, day, idx, activity) {
  prepareDrag(event, activity?.text || 'activity')
  emit('drag-start', day, idx, activity)
}

function onCandidateDragStart(event, day, idx, alt) {
  prepareDrag(event, alt?.title || 'candidate')
  emit('candidate-drag-start', day, idx, alt)
}
</script>

<template>
  <div class="drag-day-card" :class="{ detail, dirty }" @click="!detail && emit('enter-day', day)">
    <div class="drag-day-head">
      <div>
        <h3>Day {{ day }} - {{ title }}</h3>
        <p v-if="dirty" class="dirty-hint">此日已手動調整，建議請 AI 重新檢查時間與動線。</p>
      </div>
      <button
        v-if="dirty"
        type="button"
        class="btn-revalidate"
        @click.stop="emit('request-revalidate', day)"
      >
        請 AI 檢查
      </button>
    </div>

    <div class="activity-drag-list">
      <div
        v-for="(activity, idx) in activities"
        :key="`${day}-${idx}-${activity.text}`"
        class="activity-drag-item-wrap"
      >
        <div class="drop-zone" @dragover.prevent @drop.stop="onDropBefore(idx)">
          <div class="drop-zone-main">
            <span>拖到這裡插入</span>
            <button type="button" class="btn-slot-ai" @click.stop="openSlotAi(idx)">AI</button>
          </div>
          <div v-if="activeAiSlot === idx" class="slot-ai-box" @click.stop>
            <input
              v-model="aiSlotText"
              type="text"
              placeholder="描述這個位置想怎麼改"
              @keydown.enter.prevent="submitSlotAi(idx)"
            />
            <button type="button" class="btn-slot-send" @click="submitSlotAi(idx)">送出</button>
            <button type="button" class="btn-slot-cancel" @click="cancelSlotAi">取消</button>
          </div>
        </div>

        <div
          class="activity-drag-row"
          :class="{ removed: activity.kept === false, 'has-checkbox': detail }"
          draggable="true"
          @dragstart.stop="onActivityDragStart($event, day, idx, activity)"
          @dragover.prevent
          @drop.stop="onDropReplace(idx)"
        >
          <button
            type="button"
            class="drag-handle"
            title="拖拉排序或移到其他天"
            @click.stop
          >
            ☰
          </button>

          <label v-if="detail" class="keep-check" @click.stop>
            <input
              type="checkbox"
              :checked="activity.kept !== false"
              @change="emit('toggle-kept', day, idx)"
            />
          </label>

          <div class="activity-main">
            <div class="activity-text">{{ activity.text }}</div>
            <div class="activity-actions" @click.stop>
              <button type="button" class="btn-poi-info" @click="emit('open-activity', day, idx)">
                查看介紹
              </button>
              <button type="button" class="btn-parking" @click="emit('move-to-parking', day, idx)">
                移到暫存
              </button>
              <span v-if="getRoutePill(day, idx)" class="route-pill">{{ getRoutePill(day, idx) }}</span>
              <button
                v-if="getAlternativeCount(day, idx) > 0"
                type="button"
                class="alternative-count"
                @click.stop="toggleAlternatives(idx)"
              >
                替代方案 {{ getAlternativeCount(day, idx) }}
              </button>
            </div>

            <div v-if="getAlternativeCount(day, idx) > 0 && alternativesOpen(idx)" class="slot-alternatives" @click.stop>
              <span class="slot-alt-label">可拖入 / 可改選</span>
              <button
                v-for="alt in getAlternatives(day, idx, detail ? 4 : 3)"
                :key="`${idx}-${alt.candidate_id || alt.title}`"
                type="button"
                class="slot-alt-chip"
                :class="{ selected: alt.selected }"
                draggable="true"
                @dragstart.stop="onCandidateDragStart($event, day, idx, alt)"
                @click.stop="emit('open-alternative', day, idx, alt)"
              >
                <span class="slot-alt-title">{{ alt.title }}</span>
                <span v-if="formatAlternativeMeta(alt)" class="slot-alt-meta">{{ formatAlternativeMeta(alt) }}</span>
              </button>
            </div>
          </div>
        </div>
      </div>

      <div class="drop-zone drop-zone-end" @dragover.prevent @drop.stop="onDropEnd">
        <div class="drop-zone-main">
          <span>拖到這裡加入 Day {{ day }} 末端</span>
          <button type="button" class="btn-slot-ai" @click.stop="openSlotAi(activities.length)">AI</button>
        </div>
        <div v-if="activeAiSlot === activities.length" class="slot-ai-box" @click.stop>
          <input
            v-model="aiSlotText"
            type="text"
            placeholder="描述這個位置想怎麼改"
            @keydown.enter.prevent="submitSlotAi(activities.length)"
          />
          <button type="button" class="btn-slot-send" @click="submitSlotAi(activities.length)">送出</button>
          <button type="button" class="btn-slot-cancel" @click="cancelSlotAi">取消</button>
        </div>
      </div>
    </div>

    <slot />

    <div v-if="!detail" class="day-enter-hint">點擊進入編輯／與 AI 討論</div>
  </div>
</template>

<style scoped>
.drag-day-card {
  background: #fff;
  padding: 16px;
  margin-bottom: 12px;
  border-left: 4px solid #667eea;
  border-radius: 8px;
  box-shadow: 0 1px 4px rgba(0, 0, 0, 0.06);
}

.drag-day-card:not(.detail) {
  cursor: pointer;
}

.drag-day-card:not(.detail):hover {
  background: #f8f9ff;
}

.drag-day-card.dirty {
  border-left-color: #d97706;
  background: #fffaf0;
}

.drag-day-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 10px;
}

.drag-day-head h3 {
  margin: 0 0 8px;
  font-size: 14px;
  color: #333;
}

.dirty-hint {
  margin: 0 0 8px;
  color: #92400e;
  font-size: 12px;
  line-height: 1.4;
}

.btn-revalidate {
  flex-shrink: 0;
  padding: 6px 10px;
  border: 1px solid #f2c078;
  border-radius: 8px;
  background: #fff7e8;
  color: #92400e;
  font-size: 12px;
  font-weight: 700;
  cursor: pointer;
}

.activity-drag-list {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.drop-zone {
  min-height: 18px;
  display: flex;
  flex-direction: column;
  align-items: stretch;
  justify-content: center;
  gap: 6px;
  border: 1px dashed transparent;
  border-radius: 8px;
  color: transparent;
  font-size: 11px;
  transition: all 0.15s ease;
}

.drop-zone:hover {
  min-height: 34px;
  border-color: #a5b4fc;
  background: #eef2ff;
  color: #4f46e5;
}

.drop-zone-main {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  min-height: 18px;
}

.btn-slot-ai {
  border: 1px solid currentColor;
  border-radius: 999px;
  background: #fff;
  color: inherit;
  padding: 2px 7px;
  font-size: 10px;
  font-weight: 800;
  cursor: pointer;
  opacity: 0;
}

.drop-zone:hover .btn-slot-ai,
.slot-ai-box .btn-slot-ai {
  opacity: 1;
}

.slot-ai-box {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto auto;
  gap: 6px;
  align-items: center;
  padding: 6px;
  border: 1px solid #d9def8;
  border-radius: 8px;
  background: #fff;
  color: #374151;
}

.slot-ai-box input {
  min-width: 0;
  border: 1px solid #d7dceb;
  border-radius: 7px;
  padding: 6px 8px;
  font-size: 12px;
}

.btn-slot-send,
.btn-slot-cancel {
  border-radius: 7px;
  padding: 6px 8px;
  font-size: 12px;
  cursor: pointer;
}

.btn-slot-send {
  border: none;
  background: #4f46e5;
  color: #fff;
}

.btn-slot-cancel {
  border: 1px solid #d1d5db;
  background: #fff;
  color: #4b5563;
}

.drop-zone-end {
  min-height: 34px;
  border-color: #d9def8;
  color: #667085;
  background: #fafbff;
}

.activity-drag-row {
  display: grid;
  grid-template-columns: 34px minmax(0, 1fr);
  gap: 8px;
  align-items: flex-start;
  padding: 8px 10px;
  border: 1px solid #eef0f6;
  border-radius: 10px;
  background: #fff;
}

.activity-drag-row.has-checkbox {
  grid-template-columns: 34px 22px minmax(0, 1fr);
}

.activity-drag-row:hover {
  background: #f8f9ff;
  border-color: #d9def8;
}

.activity-drag-row.removed {
  opacity: 0.5;
  text-decoration: line-through;
}

.drag-handle {
  width: 28px;
  height: 28px;
  border: 1px solid #d9def8;
  border-radius: 8px;
  background: #f8f9ff;
  color: #4f5fd8;
  cursor: grab;
  font-size: 14px;
  line-height: 1;
}

.keep-check {
  padding-top: 4px;
}

.activity-main {
  min-width: 0;
}

.activity-text {
  color: #444;
  font-size: 13px;
  line-height: 1.55;
  white-space: pre-wrap;
}

.activity-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  align-items: center;
  margin-top: 6px;
}

.btn-poi-info,
.btn-parking {
  border-radius: 999px;
  padding: 4px 10px;
  font-size: 11px;
  font-weight: 700;
  cursor: pointer;
}

.btn-poi-info {
  border: 1px solid #cfd8ff;
  background: #f8f9ff;
  color: #4f5fd8;
}

.btn-parking {
  border: 1px solid #f4d4a4;
  background: #fff8e8;
  color: #8a5b14;
}

.route-pill,
.alternative-count {
  border: 1px solid transparent;
  border-radius: 999px;
  padding: 4px 9px;
  font-size: 11px;
  line-height: 1.2;
}

.route-pill {
  color: #14506a;
  background: #edfaff;
  border: 1px solid #d4eef8;
}

.alternative-count {
  color: #8a5b14;
  background: #fff8e8;
  border: 1px solid #f5dfaa;
  cursor: pointer;
  font-weight: 700;
}

.alternative-count:hover {
  background: #fff1cf;
}

.slot-alternatives {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  align-items: center;
  margin-top: 8px;
}

.slot-alt-label {
  font-size: 11px;
  color: #667085;
}

.slot-alt-chip {
  border: 1px solid #d9def8;
  background: #f8f9ff;
  color: #4a56a8;
  border-radius: 8px;
  padding: 6px 8px;
  font-size: 11px;
  cursor: grab;
  display: inline-flex;
  flex-direction: column;
  align-items: flex-start;
  max-width: 260px;
  line-height: 1.35;
  text-align: left;
}

.slot-alt-chip:hover {
  background: #eef1ff;
}

.slot-alt-chip.selected {
  background: #667eea;
  color: white;
  border-color: #667eea;
}

.slot-alt-title {
  font-weight: 700;
}

.slot-alt-meta {
  font-size: 10px;
  opacity: 0.9;
}

.day-enter-hint {
  margin-top: 8px;
  color: #667eea;
  font-size: 11px;
}

@media (max-width: 720px) {
  .activity-drag-row {
    grid-template-columns: 32px 1fr;
  }

  .keep-check {
    grid-column: 2;
  }
}
</style>
