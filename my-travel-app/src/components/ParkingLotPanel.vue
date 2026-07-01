<script setup>
import { ref } from 'vue'

defineProps({
  items: {
    type: Array,
    default: () => [],
  },
  dragging: {
    type: Boolean,
    default: false,
  },
  resolving: {
    type: Boolean,
    default: false,
  },
})

const emit = defineEmits(['drag-start', 'drop-to-parking', 'remove', 'clear', 'manual-add', 'recommend-day'])

const manualName = ref('')
const manualNote = ref('')

function submitManualAdd() {
  const name = String(manualName.value || '').trim()
  if (!name) return
  emit('manual-add', {
    name,
    note: String(manualNote.value || '').trim(),
  })
  manualName.value = ''
  manualNote.value = ''
}

function onParkingDragStart(event, idx, item) {
  if (event?.dataTransfer) {
    event.dataTransfer.effectAllowed = 'move'
    event.dataTransfer.setData('text/plain', item?.activity?.text || item?.text || 'parking-item')
  }
  emit('drag-start', idx, item)
}
</script>

<template>
  <section class="parking-panel" :class="{ dragging }" @dragover.prevent @drop.stop="emit('drop-to-parking')">
    <div class="parking-head">
      <div>
        <h3>暫存區</h3>
        <p>把活動拖到這裡先保留，之後可再拖回任一天。</p>
      </div>
      <button v-if="items.length" type="button" class="btn-clear" @click="emit('clear')">清空</button>
    </div>

    <div v-if="!items.length" class="parking-empty">
      拖拉活動到這裡，不會立刻刪除。
    </div>

    <form class="manual-poi-form" @submit.prevent="submitManualAdd">
      <div class="manual-poi-title">手動新增景點</div>
      <div class="manual-poi-row">
        <input
          v-model="manualName"
          type="text"
          :disabled="resolving"
          placeholder="輸入小眾景點、店名或地址"
        />
        <button type="submit" :disabled="resolving || !manualName.trim()">
          {{ resolving ? '查詢中' : '加入' }}
        </button>
      </div>
      <input
        v-model="manualNote"
        type="text"
        :disabled="resolving"
        class="manual-note"
        placeholder="可選：備註，例如朋友推薦、想買某品牌"
      />
    </form>

    <div v-if="items.length" class="parking-list">
      <div
        v-for="(item, idx) in items"
        :key="item.id || idx"
        class="parking-item"
        draggable="true"
        @dragstart.stop="onParkingDragStart($event, idx, item)"
      >
        <button type="button" class="drag-handle" title="拖回行程">☰</button>
        <div class="parking-main">
          <div class="parking-text">{{ item.activity?.text || item.text }}</div>
          <div v-if="item.fromDay" class="parking-meta">原本來自 Day {{ item.fromDay }}</div>
          <div v-if="item.activity?.address" class="parking-meta">{{ item.activity.address }}</div>
          <div v-if="item.activity?.rating" class="parking-meta">Google 評分 {{ item.activity.rating }}</div>
          <div v-if="item.activity?.needs_verification" class="parking-meta warning">尚未查到地圖資料</div>
        </div>
        <div class="parking-actions">
          <button type="button" class="btn-recommend" @click="emit('recommend-day', idx, item)">問 AI 放哪天</button>
          <button type="button" class="btn-remove" @click="emit('remove', idx)">移除</button>
        </div>
      </div>
    </div>
  </section>
</template>

<style scoped>
.parking-panel {
  margin-bottom: 14px;
  padding: 14px;
  border: 1px dashed #d9b56f;
  border-radius: 10px;
  background: #fffaf0;
}

.parking-panel.dragging {
  border-color: #d97706;
  background: #fff4d8;
}

.parking-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 10px;
}

.parking-head h3 {
  margin: 0;
  color: #6b4d12;
  font-size: 15px;
}

.parking-head p {
  margin: 4px 0 0;
  color: #8a5b14;
  font-size: 12px;
  line-height: 1.4;
}

.parking-empty {
  padding: 10px;
  border-radius: 8px;
  background: #fff;
  color: #8a5b14;
  font-size: 13px;
}

.manual-poi-form {
  margin: 10px 0;
  padding: 10px;
  border: 1px solid #f0d6a8;
  border-radius: 8px;
  background: #fff;
}

.manual-poi-title {
  margin-bottom: 7px;
  color: #6b4d12;
  font-size: 12px;
  font-weight: 800;
}

.manual-poi-row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  gap: 8px;
}

.manual-poi-row input,
.manual-note {
  min-width: 0;
  border: 1px solid #ead3a7;
  border-radius: 8px;
  padding: 8px 9px;
  font-size: 12px;
}

.manual-poi-row button {
  border: none;
  border-radius: 8px;
  background: #d97706;
  color: #fff;
  padding: 8px 12px;
  font-size: 12px;
  font-weight: 800;
  cursor: pointer;
}

.manual-poi-row button:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

.manual-note {
  width: 100%;
  margin-top: 7px;
  box-sizing: border-box;
}

.parking-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.parking-item {
  display: grid;
  grid-template-columns: 30px 1fr auto;
  gap: 8px;
  align-items: flex-start;
  padding: 8px;
  border: 1px solid #f0d6a8;
  border-radius: 8px;
  background: #fff;
}

.drag-handle {
  width: 26px;
  height: 26px;
  border: 1px solid #f0d6a8;
  border-radius: 8px;
  background: #fff8e8;
  color: #8a5b14;
  cursor: grab;
}

.parking-text {
  color: #3f3424;
  font-size: 13px;
  line-height: 1.45;
}

.parking-meta {
  margin-top: 3px;
  color: #9a6b1c;
  font-size: 11px;
}

.parking-meta.warning {
  color: #b45309;
}

.parking-actions {
  display: flex;
  flex-direction: column;
  gap: 6px;
  align-items: stretch;
}

.btn-clear,
.btn-remove,
.btn-recommend {
  border: 1px solid #e7c98f;
  border-radius: 8px;
  background: #fff;
  color: #8a5b14;
  cursor: pointer;
  font-size: 12px;
}

.btn-clear {
  padding: 6px 10px;
}

.btn-remove {
  padding: 4px 8px;
}

.btn-recommend {
  padding: 4px 8px;
  font-weight: 700;
}
</style>
