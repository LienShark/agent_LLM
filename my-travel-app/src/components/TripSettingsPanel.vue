<script setup>
const settingsOpen = defineModel('settingsOpen', { type: Boolean, default: true })
const tripScope = defineModel('tripScope', { type: String, default: 'international' })
const accommodationMode = defineModel('accommodationMode', { type: String, default: 'hotel' })
const forceSkipFlight = defineModel('forceSkipFlight', { type: Boolean, default: false })
const transportPref = defineModel('transportPref', { type: String, default: 'public' })
const pace = defineModel('pace', { type: String, default: 'normal' })
const dietaryNotes = defineModel('dietaryNotes', { type: String, default: '' })
const withKids = defineModel('withKids', { type: Boolean, default: false })
const withSeniors = defineModel('withSeniors', { type: Boolean, default: false })
const groupTripEnabled = defineModel('groupTripEnabled', { type: Boolean, default: false })

defineProps({
  visible: {
    type: Boolean,
    default: true,
  },
})

const emit = defineEmits(['toggle'])
</script>

<template>
  <div v-if="visible" class="trip-options">
    <button type="button" class="settings-toggle" @click="emit('toggle')">
      {{ settingsOpen ? '▼' : '▶' }} 行程設定（國內外、住宿、同行者…）
    </button>

    <div v-show="settingsOpen" class="trip-options-inner">
      <div class="trip-options-title">行程設定</div>

      <div class="trip-options-row">
        <label class="radio-label">
          <input v-model="tripScope" type="radio" value="international" />
          國外旅遊
        </label>
        <label class="radio-label">
          <input v-model="tripScope" type="radio" value="domestic" />
          國內旅遊（不查機票）
        </label>
      </div>

      <div class="trip-options-row accommodation-row">
        <span class="mini-label">住宿</span>
        <label class="radio-label">
          <input v-model="accommodationMode" type="radio" value="hotel" />
          要過夜，查飯店
        </label>
        <label class="radio-label">
          <input v-model="accommodationMode" type="radio" value="none" />
          不查飯店（僅景點／自理住宿）
        </label>
      </div>

      <label v-if="tripScope === 'international'" class="check-label subtle">
        <input v-model="forceSkipFlight" type="checkbox" />
        國外行程但仍不查機票
      </label>

      <div class="trip-options-row selects">
        <label>
          交通偏好
          <select v-model="transportPref" class="trip-select">
            <option value="public">大眾運輸</option>
            <option value="drive">自駕</option>
            <option value="mixed">混合</option>
          </select>
        </label>
        <p v-if="tripScope === 'international'" class="transport-hint">
          選「國外旅遊」時會自動帶入大眾運輸；產生的行程會盡量在景點之間加上交通建議（實際班次請以 Google Maps／當地 App 為準）。
        </p>
        <label>
          節奏
          <select v-model="pace" class="trip-select">
            <option value="relaxed">輕鬆</option>
            <option value="normal">適中</option>
            <option value="packed">緊湊</option>
          </select>
        </label>
      </div>

      <div class="trip-options-row checks">
        <label class="check-label">
          <input v-model="withKids" type="checkbox" />
          同行兒童
        </label>
        <label class="check-label">
          <input v-model="withSeniors" type="checkbox" />
          同行長輩
        </label>
      </div>

      <label class="check-label group-trip-option">
        <input v-model="groupTripEnabled" type="checkbox" />
        多人共編行程（分享給朋友投票、共同暫存景點）
      </label>

      <input
        v-model="dietaryNotes"
        type="text"
        class="dietary-input"
        placeholder="飲食限制（選填），例：素食、不吃牛…"
      />
    </div>
  </div>
</template>

<style scoped>
.trip-options {
  padding: 8px 16px 12px;
  border-top: 1px solid #eee;
  background: #fafbff;
  font-size: 12px;
  color: #333;
}

.settings-toggle {
  display: flex;
  align-items: center;
  width: 100%;
  padding: 8px 10px;
  margin-bottom: 4px;
  border: 1px solid #dde2f5;
  border-radius: 10px;
  background: #fff;
  font-size: 12px;
  font-weight: 600;
  color: #4a56a8;
  cursor: pointer;
  text-align: left;
  box-sizing: border-box;
}

.settings-toggle:hover {
  background: #f4f6ff;
}

.trip-options-inner {
  padding-top: 4px;
}

.trip-options-title {
  font-weight: 600;
  color: #667eea;
  margin-bottom: 8px;
}

.trip-options-row {
  display: flex;
  flex-wrap: wrap;
  gap: 10px 16px;
  align-items: center;
  margin-bottom: 8px;
}

.trip-options-row.selects label {
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 11px;
  color: #555;
}

.accommodation-row {
  align-items: flex-start;
}

.mini-label {
  font-weight: 600;
  color: #555;
  min-width: 2.5em;
}

.radio-label,
.check-label {
  display: flex;
  align-items: center;
  gap: 6px;
  cursor: pointer;
}

.check-label.subtle {
  opacity: 0.85;
  font-size: 11px;
}

.group-trip-option {
  align-items: flex-start;
  margin: 4px 0 8px;
  padding: 8px 10px;
  border: 1px solid #dde2f5;
  border-radius: 8px;
  background: #fff;
  color: #344054;
  line-height: 1.4;
}

.transport-hint {
  width: 100%;
  margin: 4px 0 0;
  font-size: 10px;
  line-height: 1.4;
  color: #5c6bc0;
}

.trip-select {
  padding: 6px 8px;
  border-radius: 8px;
  border: 1px solid #ccc;
  font-size: 12px;
}

.dietary-input {
  width: 100%;
  box-sizing: border-box;
  padding: 8px 10px;
  border: 1px solid #ddd;
  border-radius: 8px;
  font-size: 12px;
  margin-top: 4px;
}
</style>
