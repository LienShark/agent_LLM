<script setup>
import { ref, computed, nextTick } from 'vue'

// --- 狀態 ---
const progress = ref(0)
const messages = ref([])
const userInput = ref('')
const step = ref(0) // 0=輸入 1=載入 2=航班 3=飯店 4=行程 5=完成
const planResult = ref(null)   // API 完整回傳
const confirmedFlight = ref(false)
const confirmedHotel = ref(false)
const dayDiscussions = ref({}) // { 1: [{ role, text }], 2: [], ... }
const loading = ref(false)
const errorMessage = ref('')

const API_URL = import.meta.env.VITE_API_URL || 'http://localhost:8000'

// --- 輔助 ---
const addAIMessage = (text) => {
  messages.value.push({ role: 'ai', text })
}

const flightDisplay = computed(() => {
  if (!planResult.value?.flight) return null
  const f = planResult.value.flight
  return {
    title: f.flight_number || f.flightNumber || '航班',
    detail: [f.departure_time, f.arrival_time, `TWD ${f.price ?? ''}`].filter(Boolean).join(' · ')
  }
})

const hotelDisplay = computed(() => {
  if (!planResult.value?.hotel) return null
  const h = planResult.value.hotel
  return {
    name: h.name || h.hotel_name || '飯店',
    detail: [h.rating && `⭐ ${h.rating}`, h.price && `TWD ${h.price}/晚`].filter(Boolean).join(' · ')
  }
})

// --- 開始規劃（呼叫後端，等同 main.py 一次跑完）---
const startPlanning = async () => {
  if (!userInput.value.trim()) return
  const query = userInput.value.trim()
  messages.value.push({ role: 'user', text: query })
  userInput.value = ''
  step.value = 1
  loading.value = true
  errorMessage.value = ''
  progress.value = 20
  addAIMessage(`收到！關於「${query}」，正在搜尋航班、飯店與景點...`)

  try {
    const res = await fetch(`${API_URL}/api/plan`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ query })
    })
    const data = await res.json()
    progress.value = 100

    if (data.status !== 'success') {
      errorMessage.value = data.message || '規劃失敗'
      addAIMessage(`❌ ${errorMessage.value}`)
      step.value = 0
      return
    }

    planResult.value = data
    addAIMessage('我已經幫你找好最划算的航班與飯店，請依步驟確認。')
    step.value = 2 // 顯示航班
  } catch (err) {
    errorMessage.value = err.message || '連線失敗'
    addAIMessage(`❌ ${errorMessage.value}\n請確認後端已啟動：${API_URL}`)
    step.value = 0
  } finally {
    loading.value = false
  }
}

// --- 逐步確認 ---
const confirmFlight = () => {
  confirmedFlight.value = true
  addAIMessage('✓ 航班已確認，請確認飯店。')
  step.value = 3
}

const confirmHotel = () => {
  confirmedHotel.value = true
  addAIMessage('✓ 飯店已確認，以下是每日行程，可逐日與我討論。')
  step.value = 4
}

const confirmAllAndFinish = () => {
  addAIMessage('🎉 行程已全部確認！祝你旅途愉快。')
  step.value = 5
}

// --- 每日討論（前端先接好，之後可接後端）---
const dayInput = ref({})
const sendDayDiscussion = (day) => {
  const text = (dayInput.value[day] || '').trim()
  if (!text) return
  if (!dayDiscussions.value[day]) dayDiscussions.value[day] = []
  dayDiscussions.value[day].push({ role: 'user', text })
  dayInput.value[day] = ''
  // 模擬 AI 回覆（之後可改為呼叫後端）
  dayDiscussions.value[day].push({
    role: 'ai',
    text: '收到你的想法，之後可串接後端依此調整行程。'
  })
  nextTick(() => { /* 可 scroll to bottom */ })
}
</script>

<template>
  <div class="app-layout">
    <div class="chat-section">
      <div class="header">
        <h1>🤖 AI 旅遊助理</h1>
        <p class="sub">逐步確認 · 與 main.py 相同規劃邏輯</p>
        <div class="progress-bar">
          <div class="progress-fill" :style="{ width: progress + '%' }"></div>
        </div>
      </div>

      <div class="content">
        <div class="chat-container">
          <div
            v-for="(msg, index) in messages"
            :key="index"
            :class="['chat-message', msg.role === 'user' ? 'user-row' : '']"
          >
            <div v-if="msg.role === 'ai'" class="avatar">🤖</div>
            <div :class="['message-bubble', msg.role]">{{ msg.text }}</div>
          </div>

          <!-- Step 2: 航班確認 -->
          <div v-if="step >= 2 && flightDisplay" class="step-block">
            <div class="step-label">步驟 1 · 選擇航班</div>
            <div class="card flight-card">
              <div class="card-title">✈️ {{ flightDisplay.title }}</div>
              <div class="card-detail">{{ flightDisplay.detail }}</div>
              <button v-if="!confirmedFlight" class="btn-confirm" @click="confirmFlight">確認航班</button>
              <span v-else class="confirmed-tag">✓ 已確認</span>
            </div>
          </div>

          <!-- Step 3: 飯店確認 -->
          <div v-if="step >= 3 && hotelDisplay" class="step-block">
            <div class="step-label">步驟 2 · 選擇飯店</div>
            <div class="card hotel-card">
              <div class="card-title">🏨 {{ hotelDisplay.name }}</div>
              <div class="card-detail">{{ hotelDisplay.detail }}</div>
              <button v-if="!confirmedHotel" class="btn-confirm" @click="confirmHotel">確認飯店</button>
              <span v-else class="confirmed-tag">✓ 已確認</span>
            </div>
          </div>

          <!-- Step 4: 每日行程 + 討論 -->
          <div v-if="step >= 4 && planResult?.itinerary?.length" class="step-block">
            <div class="step-label">步驟 3 · 每日行程（可與 AI 討論）</div>
            <div v-for="day in planResult.itinerary" :key="day.day" class="day-block">
              <div class="day-title">Day {{ day.day }} - {{ day.title }}</div>
              <pre class="day-content">{{ day.content }}</pre>
              <div class="day-discuss">
                <div v-for="(d, i) in (dayDiscussions[day.day] || [])" :key="i" :class="['discuss-msg', d.role]">
                  {{ d.text }}
                </div>
                <div class="discuss-input-row">
                  <input
                    v-model="dayInput[day.day]"
                    placeholder="與 AI 討論此日行程..."
                    @keyup.enter="sendDayDiscussion(day.day)"
                  />
                  <button class="btn-send" @click="sendDayDiscussion(day.day)">送出</button>
                </div>
              </div>
            </div>
            <button class="btn-confirm btn-finish" @click="confirmAllAndFinish">完成規劃</button>
          </div>
        </div>
      </div>

      <!-- 輸入區：僅在 step 0 或 1 時可輸入 -->
      <div class="input-area">
        <input
          v-model="userInput"
          :disabled="loading"
          placeholder="輸入旅遊需求（例：2026年三月東京五天四夜，動漫和美食）"
          @keyup.enter="startPlanning"
        />
        <button :disabled="loading" @click="startPlanning">
          {{ loading ? '...' : '➤' }}
        </button>
      </div>
    </div>

    <!-- 右側：摘要與總價 -->
    <div class="itinerary-section">
      <h2>📅 行程摘要</h2>
      <div v-if="loading" class="loading-state">正在規劃中...</div>
      <template v-else-if="planResult">
        <div v-if="planResult.date_range" class="summary-row">🗓️ {{ planResult.date_range }}</div>
        <div v-if="planResult.total_cost" class="summary-row total">
          💰 預估總費用 TWD {{ planResult.total_cost?.toLocaleString() }}
        </div>
        <div v-if="planResult.cost_breakdown" class="summary-row small">{{ planResult.cost_breakdown }}</div>
        <div v-if="planResult.itinerary?.length" class="day-list">
          <div v-for="d in planResult.itinerary" :key="d.day" class="day-card">
            <h3>Day {{ d.day }} - {{ d.title }}</h3>
            <pre>{{ d.content }}</pre>
          </div>
        </div>
      </template>
      <div v-else class="empty-state">輸入左側需求並送出，將在此顯示規劃結果。</div>
    </div>
  </div>
</template>

<style scoped>
.app-layout {
  display: flex;
  width: 100vw;
  height: 100vh;
  background: #f5f7fa;
}

.chat-section {
  flex: 0 0 420px;
  border-right: 1px solid #ddd;
  display: flex;
  flex-direction: column;
  background: white;
}

.header {
  background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
  color: white;
  padding: 16px 20px;
}
.header .sub {
  font-size: 12px;
  opacity: 0.9;
  margin-top: 4px;
}
.progress-bar {
  background: rgba(255,255,255,0.2);
  height: 4px;
  margin-top: 10px;
  border-radius: 2px;
}
.progress-fill {
  background: white;
  height: 100%;
  transition: width 0.5s ease;
}

.content {
  flex: 1;
  overflow-y: auto;
  padding: 16px;
}

.chat-container { display: flex; flex-direction: column; gap: 12px; }
.chat-message { display: flex; gap: 10px; }
.user-row { justify-content: flex-end; }
.avatar {
  width: 32px; height: 32px; border-radius: 50%;
  background: #764ba2; display: flex; align-items: center; justify-content: center; font-size: 14px; color: white; flex-shrink: 0;
}
.message-bubble {
  padding: 12px; border-radius: 12px; font-size: 14px; max-width: 85%;
}
.message-bubble.ai { background: #f0f0f0; color: #333; }
.message-bubble.user { background: #667eea; color: white; }

.step-block { margin-top: 16px; }
.step-label { font-size: 12px; font-weight: 600; color: #667eea; margin-bottom: 8px; }
.card {
  background: #f8f9fa; border-radius: 12px; padding: 14px; border-left: 4px solid #667eea;
}
.card-title { font-weight: 600; margin-bottom: 6px; }
.card-detail { font-size: 13px; color: #666; margin-bottom: 10px; }
.btn-confirm {
  background: #667eea; color: white; border: none; padding: 8px 16px; border-radius: 8px; cursor: pointer; font-size: 13px;
}
.confirmed-tag { color: #2e7d32; font-weight: 600; font-size: 13px; }

.day-block { margin-bottom: 16px; background: #fafafa; padding: 12px; border-radius: 10px; }
.day-title { font-weight: 600; color: #333; margin-bottom: 8px; }
.day-content { font-size: 12px; color: #555; white-space: pre-wrap; margin: 0 0 10px 0; }
.day-discuss { margin-top: 10px; padding-top: 10px; border-top: 1px solid #eee; }
.discuss-msg { font-size: 12px; padding: 6px 0; }
.discuss-msg.user { color: #667eea; }
.discuss-input-row { display: flex; gap: 8px; margin-top: 8px; }
.discuss-input-row input { flex: 1; padding: 8px; border: 1px solid #ddd; border-radius: 8px; font-size: 12px; }
.btn-send { padding: 8px 12px; background: #667eea; color: white; border: none; border-radius: 8px; cursor: pointer; font-size: 12px; }
.btn-finish { margin-top: 12px; width: 100%; }

.input-area {
  padding: 12px 16px; border-top: 1px solid #eee; display: flex; gap: 10px; flex-shrink: 0;
}
.input-area input {
  flex: 1; padding: 10px 14px; border: 1px solid #ddd; border-radius: 20px; font-size: 13px;
}
.input-area button {
  width: 40px; height: 40px; border-radius: 50%; background: #667eea; color: white; border: none; cursor: pointer;
}
.input-area button:disabled { opacity: 0.6; cursor: not-allowed; }

.itinerary-section {
  flex: 1; padding: 24px; overflow-y: auto; background: #fdfdfd;
}
.itinerary-section h2 { margin-bottom: 16px; font-size: 18px; color: #333; }
.summary-row { margin-bottom: 8px; font-size: 14px; color: #555; }
.summary-row.total { font-size: 18px; font-weight: 700; color: #2e7d32; }
.summary-row.small { font-size: 12px; color: #999; }
.day-list { margin-top: 16px; }
.day-card {
  background: white; padding: 16px; margin-bottom: 12px; border-left: 4px solid #667eea; border-radius: 8px; box-shadow: 0 1px 4px rgba(0,0,0,0.06);
}
.day-card h3 { font-size: 14px; margin-bottom: 8px; color: #333; }
.day-card pre { font-size: 12px; color: #666; white-space: pre-wrap; margin: 0; }
.loading-state { color: #667eea; }
.empty-state { color: #999; margin-top: 24px; }
</style>
