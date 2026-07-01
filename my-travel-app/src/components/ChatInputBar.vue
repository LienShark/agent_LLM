<script setup>
import { nextTick, ref, watch } from 'vue'

const userInput = defineModel('userInput', { type: String, default: '' })
const voiceAutoPlanAfterStop = defineModel('voiceAutoPlanAfterStop', { type: Boolean, default: false   })

const props = defineProps({
  step: {
    type: Number,
    required: true,
  },
  loading: {
    type: Boolean,
    default: false,
  },
  discussingDay: {
    type: [Number, null],
    default: null,
  },
  discussingGlobal: {
    type: Boolean,
    default: false,
  },
  voiceListening: {
    type: Boolean,
    default: false,
  },
  voiceRoute: {
    type: String,
    default: 'main',
  },
  voiceStatus: {
    type: String,
    default: '',
  },
  placeholder: {
    type: String,
    default: '',
  },
})

const emit = defineEmits(['submit', 'toggle-voice'])
const inputRef = ref(null)

const disabled = () => props.loading || props.discussingDay !== null || props.discussingGlobal

function adjustHeight() {
  nextTick(() => {
    const el = inputRef.value
    if (!el) return
    el.style.height = 'auto'
    const maxPx = 22 * 5
    el.style.height = `${Math.min(el.scrollHeight, maxPx)}px`
  })
}

watch(userInput, adjustHeight)
</script>

<template>
  <div class="input-area">
    <div v-if="step === 0 || step >= 4" class="input-voice-row">
      <button
        type="button"
        class="btn-voice-wide"
        :class="{ 'btn-voice-wide-active': voiceListening && voiceRoute === 'main' }"
        :disabled="disabled()"
        :title="voiceListening ? '再按一次結束收音' : '語音輸入（Safari 可能不支援；建議 Chrome／Edge）'"
        @click="emit('toggle-voice')"
      >
        <span class="btn-voice-ico" aria-hidden="true">{{ voiceListening ? '⏹' : '🎤' }}</span>
        <span class="btn-voice-text">
          {{
            voiceListening
              ? '結束收音（將依下方選項送出或僅寫入文字）'
              : (step >= 4 ? '語音輸入：說出要調整哪一天或整體需求' : '語音輸入：說出要去哪、幾天、偏好')
          }}
        </span>
      </button>
    </div>

    <div class="input-text-row">
      <textarea
        ref="inputRef"
        v-model="userInput"
        :disabled="disabled()"
        class="user-query-textarea"
        rows="1"
        :placeholder="placeholder"
        @input="adjustHeight"
        @keydown.enter.exact.prevent="emit('submit')"
      />
      <button
        type="button"
        class="btn-send-circle"
        :disabled="disabled() || !userInput.trim()"
        @click="emit('submit')"
      >
        {{ loading ? '...' : '➤' }}
      </button>
    </div>

    <p v-if="voiceStatus" class="voice-hint voice-hint-input">{{ voiceStatus }}</p>
    <label v-if="step === 0" class="voice-auto-label">
      <input v-model="voiceAutoPlanAfterStop" type="checkbox" />
      語音結束後自動開始規劃（關閉則結束後請手動按 ➤）
    </label>
  </div>
</template>

<style scoped>
.input-area {
  padding: 12px 16px;
  border-top: 1px solid #eee;
  display: flex;
  flex-direction: column;
  gap: 10px;
  flex-shrink: 0;
  box-sizing: border-box;
}

.input-voice-row {
  width: 100%;
}

.btn-voice-wide {
  width: 100%;
  box-sizing: border-box;
  min-height: 48px;
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 10px;
  padding: 10px 14px;
  border: none;
  border-radius: 12px;
  cursor: pointer;
  font-size: 14px;
  font-weight: 600;
  color: #fff;
  background: linear-gradient(135deg, #5c6bc0 0%, #7e57c2 100%);
  box-shadow: 0 2px 8px rgba(94, 53, 177, 0.35);
}

.btn-voice-wide:disabled {
  opacity: 0.55;
  cursor: not-allowed;
  box-shadow: none;
}

.btn-voice-wide-active {
  background: linear-gradient(135deg, #c62828 0%, #b71c1c 100%) !important;
  animation: pulse-voice-bar 1.2s ease-in-out infinite;
}

@keyframes pulse-voice-bar {
  50% {
    box-shadow: 0 0 0 4px rgba(198, 40, 40, 0.35);
  }
}

.btn-voice-ico {
  font-size: 20px;
  line-height: 1;
  flex-shrink: 0;
}

.btn-voice-text {
  text-align: center;
  line-height: 1.35;
}

.input-text-row {
  display: flex;
  gap: 10px;
  align-items: flex-end;
  width: 100%;
}

.user-query-textarea {
  flex: 1;
  min-width: 0;
  padding: 10px 14px;
  border: 1px solid #ddd;
  border-radius: 20px;
  font-size: 13px;
  font-family: inherit;
  line-height: 1.45;
  box-sizing: border-box;
  resize: none;
  overflow-y: auto;
  min-height: 44px;
  max-height: 110px;
}

.btn-send-circle {
  width: 44px;
  height: 44px;
  border-radius: 50%;
  background: #667eea;
  color: white;
  border: none;
  cursor: pointer;
  flex-shrink: 0;
}

.btn-send-circle:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}

.voice-hint {
  margin: 6px 0 0;
  font-size: 11px;
  color: #666;
}

.voice-hint-input {
  width: 100%;
  margin: 0;
  box-sizing: border-box;
  padding: 6px 8px;
  background: #f0f4ff;
  border-radius: 6px;
  border-left: 3px solid #667eea;
}

.voice-auto-label {
  display: flex;
  align-items: center;
  gap: 8px;
  margin: 0;
  font-size: 11px;
  color: #555;
  cursor: pointer;
  user-select: none;
}
</style>
