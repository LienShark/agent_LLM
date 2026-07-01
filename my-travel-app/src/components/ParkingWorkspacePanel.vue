<script setup>
import ParkingLotPanel from './ParkingLotPanel.vue'

defineProps({
  open: {
    type: Boolean,
    default: false,
  },
  status: {
    type: String,
    default: '',
  },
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

const emit = defineEmits([
  'toggle',
  'drag-start',
  'drop-to-parking',
  'remove',
  'clear',
  'manual-add',
  'recommend-day',
])
</script>

<template>
  <section class="workspace-panel">
    <button type="button" class="workspace-panel-head" @click="emit('toggle')">
      <span class="panel-caret">{{ open ? '▼' : '▶' }}</span>
      <span class="panel-title">暫存區</span>
      <span class="panel-status">{{ status }}</span>
    </button>
    <div v-show="open" class="workspace-panel-body">
      <ParkingLotPanel
        :items="items"
        :dragging="dragging"
        :resolving="resolving"
        @drag-start="(...args) => emit('drag-start', ...args)"
        @drop-to-parking="emit('drop-to-parking')"
        @remove="(...args) => emit('remove', ...args)"
        @clear="emit('clear')"
        @manual-add="(...args) => emit('manual-add', ...args)"
        @recommend-day="(...args) => emit('recommend-day', ...args)"
      />
    </div>
  </section>
</template>

<style scoped>
.workspace-panel {
  margin-bottom: 12px;
  border: 1px solid #e2e6f2;
  border-radius: 8px;
  background: #fff;
  overflow: hidden;
  box-shadow: 0 1px 4px rgba(28, 36, 76, 0.04);
}

.workspace-panel-head {
  width: 100%;
  min-height: 48px;
  display: grid;
  grid-template-columns: 24px minmax(0, 1fr) auto;
  align-items: center;
  gap: 8px;
  padding: 10px 14px;
  border: none;
  border-radius: 0;
  background: #f7f8fc;
  color: #1f2937;
  text-align: left;
  cursor: pointer;
}

.workspace-panel-head:hover {
  background: #eef2ff;
}

.panel-caret {
  color: #667eea;
  font-size: 12px;
}

.panel-title {
  min-width: 0;
  color: #242b3a;
  font-size: 15px;
  font-weight: 700;
}

.panel-status {
  max-width: 160px;
  padding: 4px 8px;
  border-radius: 999px;
  background: #e9edff;
  color: #4a56a8;
  font-size: 12px;
  font-weight: 600;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.workspace-panel-body {
  padding: 14px;
  border-top: 1px solid #edf0f7;
}
</style>
