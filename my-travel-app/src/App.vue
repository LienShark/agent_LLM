<script setup>
import { ref, computed, nextTick, onMounted, onBeforeUnmount, watch } from 'vue'
import BookingLinks from './components/BookingLinks.vue'
import ChatInputBar from './components/ChatInputBar.vue'
import CollaborationPanel from './components/CollaborationPanel.vue'
import DraggableActivityList from './components/DraggableActivityList.vue'
import FlightWorkspacePanel from './components/FlightWorkspacePanel.vue'
import ParkingWorkspacePanel from './components/ParkingWorkspacePanel.vue'
import PoiPopover from './components/PoiPopover.vue'
import RevisionDaySuggestionCard from './components/RevisionDaySuggestionCard.vue'
import RevisionPanel from './components/RevisionPanel.vue'
import TripSettingsPanel from './components/TripSettingsPanel.vue'
import { useConversationHistory } from './composables/useConversationHistory'
import { useDayDiscussion } from './composables/useDayDiscussion'
import { useDragItinerary } from './composables/useDragItinerary'
import { useFlightSelection } from './composables/useFlightSelection'
import { useGlobalDiscussion } from './composables/useGlobalDiscussion'
import { useItineraryView } from './composables/useItineraryView'
import { useLodgingSelection } from './composables/useLodgingSelection'
import { useTripCollaboration } from './composables/useTripCollaboration'
import { useTripRevision } from './composables/useTripRevision'
import { useVoiceInput } from './composables/useVoiceInput'
import { DEMO_MODE, MOCK_FLIGHTS, MOCK_HOTELS, MOCK_ITINERARY } from './data/mockTravelData'
import {
  ensureDayActivities,
  extractTargetDayFromText,
  summarizeItineraryChanges,
  syncDayContentFromActivities,
} from './utils/itineraryHelpers'

// --- 狀態 ---
const progress = ref(0)
const messages = ref([])
const userInput = ref('')
const step = ref(0) // 0=輸入 1=載入 2=航班 3=飯店 4=行程 5=完成
const planResult = ref(null)
const confirmedFlight = ref(false)
const confirmedHotel = ref(false)
const selectedFlightIndex = ref(0)   // Demo 時選擇的航班
const selectedHotelIndex = ref(0)   // Demo 時選擇的飯店
const segmentHotelPick = ref({}) // segment_id -> option index
const dayDiscussions = ref({})
/** 每日討論輸入框文字（須早於 snapshotConversationState 使用到的 candidatePicks） */
const dayInput = ref({})
const candidatePicks = ref({})
const loading = ref(false)
const errorMessage = ref('')
const discussingDay = ref(null)    // 正在呼叫 AI 討論的那一天（顯示 loading）
/** 整體行程調整（/api/discuss_global）進行中 */
const discussingGlobal = ref(false)
/** 整體調整對話紀錄（左欄總覽用） */
const globalDiscussMessages = ref([])
const globalDiscussInput = ref('')
/** 勾選「整體重排時必須保留」的活動 key：「day-index」 */
const globalKeepPick = ref({})
/** 主對話的輕量陪跑 agent 上下文（避免跟 day/global 討論混在一起） */
const companionHistory = ref([])
/** 行程階段顯示在最下方的處理狀態訊息 */
const followupStatusMessages = ref([])
const userQuery = ref('')          // 使用者原始需求，討論時帶給後端
const selectedDay = ref(null)      // 右側點進某日時 = 該日；左側此時只顯示該日討論；null = 總體討論
const workspacePanels = ref({
  flight: false,
  itinerary: true,
  lodging: false,
  parking: false,
})
const parkingResolving = ref(false)

// AI修改：拖拉編輯行程的狀態與操作集中在 useDragItinerary，App.vue 只保留事件接線。
const {
  draggingItem,
  parkingLot,
  dirtyDays,
  dirtyDayList,
  lastDragMessage,
  markDirty,
  clearDirtyDay,
  startPlanActivityDrag,
  startRevisionActivityDrag,
  startCandidateDrag,
  startParkingDrag,
  dropOnDay,
  dropToParking,
  movePlanActivityToParking,
  addActivityToParking,
  removeParking,
  clearParkingLot,
} = useDragItinerary({
  planResult,
  ensureDayActivities,
  syncDayContentFromActivities,
})

// AI修改：行程顯示、景點 popover、替代景點套用集中在 useItineraryView。
const {
  poiPopover,
  normalizeItineraryActivities,
  getDayActivities,
  getAlternativeCandidates,
  getAlternativeCandidateCount,
  getActivityRouteLeg,
  getRoutePillForActivity,
  formatAlternativeMeta,
  formatRoutePill,
  onPopoverImageError,
  openActivityPopover,
  openAlternativePopover,
  closePoiPopover,
  applyPopoverAlternative,
  toggleActivityKept,
  getDayDisplayContent,
} = useItineraryView({
  planResult,
  markDirty,
})

// --- 行程選項（國內外／住宿／交通節奏等）---
const tripScope = ref('international') // domestic | international
/** 住宿由使用者明確選：要查飯店 / 不查飯店（僅景點等） */
const accommodationMode = ref('hotel') // 'hotel' | 'none'
const forceSkipFlight = ref(false) // 國外時仍可不查機票
const transportPref = ref('public') // public | drive | mixed
const pace = ref('normal') // relaxed | normal | packed

/** 國外行程預設以大眾運輸規劃（仍可手動改為自駕／混合） */
watch(tripScope, (v) => {
  if (v === 'international') {
    transportPref.value = 'public'
  }
})
const dietaryNotes = ref('')
const withKids = ref(false)
const withSeniors = ref(false)
const groupTripEnabled = ref(false)
const voiceStatus = ref('')
/** 與 AI 討論並修改某日後，是否自動依新內容重排後續每一天 */
const cascadeAfterEdit = ref(true)
const API_URL = import.meta.env.VITE_API_URL || ''

// AI修改：整體行程討論與 keep picks 集中在 useGlobalDiscussion。
const {
  itineraryRowsForGlobalPick,
  setGlobalKeepPick,
  sendGlobalDiscussion,
} = useGlobalDiscussion({
  planResult,
  globalKeepPick,
  globalDiscussInput,
  globalDiscussMessages,
  discussingGlobal,
  discussingDay,
  loading,
  API_URL,
  userQuery,
  tripScope,
  accommodationMode,
  transportPref,
  pace,
  dietaryNotes,
  withKids,
  withSeniors,
  getDayDisplayContent,
  normalizeItineraryActivities,
  demoMode: DEMO_MODE,
})

// AI修改：每日討論、候選排法與後續天數重排集中在 useDayDiscussion。
const {
  setDayInputLine,
  getLatestDiscussCandidates,
  isCandidatePicked,
  setCandidatePick,
  applyCandidateMerge,
  requestDayOptionCandidates,
  getLastAiReplyForDay,
  sendDayDiscussion,
} = useDayDiscussion({
  dayInput,
  dayDiscussions,
  candidatePicks,
  discussingDay,
  discussingGlobal,
  planResult,
  API_URL,
  userQuery,
  tripScope,
  accommodationMode,
  transportPref,
  pace,
  dietaryNotes,
  withKids,
  withSeniors,
  cascadeAfterEdit,
  voiceStatus,
  getDayDisplayContent,
  normalizeItineraryActivities,
  demoMode: DEMO_MODE,
})

// AI修改：語音辨識狀態與 Web Speech API 操作集中在 useVoiceInput。
const {
  voiceListening,
  voiceAutoPlanAfterStop,
  voiceRoute,
  voiceDayNum,
  stopSpeechRecognitionFromPlanning,
  toggleVoiceInput,
  toggleVoiceInputForDay,
} = useVoiceInput({
  voiceStatus,
  userInput,
  dayInput,
  step,
  selectedDay,
  loading,
  discussingDay,
  discussingGlobal,
  setDayInputLine,
  startPlanning: () => startPlanning(),
})

/** 行程設定區是否展開（可收合；記在 localStorage） */
const settingsOpen = ref(true)
const userQueryInputRef = ref(null)
/** 左欄可捲動區（對話＋步驟），用於新訊息時捲到底 */
const chatContentRef = ref(null)

// AI修改：本機對話紀錄、切換歷史規劃與開新對話集中在 useConversationHistory。
const {
  conversations,
  activeConversationId,
  activeConversationInList,
  conversationsSorted,
  ensureActiveConversation,
  schedulePersistConversation,
  loadConversationsFromStorage,
  onConversationSelect,
  startNewConversation,
} = useConversationHistory({
  messages,
  planResult,
  step,
  userQuery,
  userInput,
  confirmedFlight,
  confirmedHotel,
  selectedFlightIndex,
  selectedHotelIndex,
  segmentHotelPick,
  dayDiscussions,
  candidatePicks,
  selectedDay,
  discussingDay,
  progress,
  errorMessage,
  loading,
  globalDiscussMessages,
  globalDiscussInput,
  globalKeepPick,
  companionHistory,
  followupStatusMessages,
  parkingLot,
  dirtyDays,
  lastDragMessage,
  parkingResolving,
  groupTripEnabled,
  normalizeItineraryActivities,
  scrollChatToBottom,
  adjustUserInputHeight,
})

watch(selectedDay, () => {
  if (voiceListening.value && voiceRoute.value === 'day') {
    stopSpeechRecognitionFromPlanning()
  }
})

watch(
  planResult,
  () => {
    scheduleSharedPlanPush('同步正式行程')
  },
  { deep: true },
)

watch(
  planResult,
  (value) => {
    console.log('目前 planResult.value =', JSON.parse(JSON.stringify(value)))
  },
  { deep: true },
)

watch(groupTripEnabled, (enabled) => {
  if (!enabled) {
    stopRoomPolling()
    return
  }
  startCollabSyncPolling()
})

onMounted(() => {
  loadConversationsFromStorage()
  try {
    const v = localStorage.getItem('travel_settings_open')
    if (v === '0') settingsOpen.value = false
  } catch (_) {}
  nextTick(() => adjustUserInputHeight())
  hydrateCollaborationFromUrl()
})

onBeforeUnmount(() => {
  stopRoomPolling()
  if (sharedPlanPushTimer) window.clearTimeout(sharedPlanPushTimer)
})

function toggleTripSettings() {
  settingsOpen.value = !settingsOpen.value
  try {
    localStorage.setItem('travel_settings_open', settingsOpen.value ? '1' : '0')
  } catch (_) {}
}

function toggleWorkspacePanel(key) {
  workspacePanels.value = {
    ...workspacePanels.value,
    [key]: !workspacePanels.value[key],
  }
}

function adjustUserInputHeight() {
  nextTick(() => {
    const el = userQueryInputRef.value
    if (!el) return
    el.style.height = 'auto'
    const line = 22
    const maxPx = line * 5
    el.style.height = `${Math.min(el.scrollHeight, maxPx)}px`
  })
}

// AI修改：多人分享房間與投票狀態集中在 useTripCollaboration，App.vue 只接 UI 事件與 revision workflow。
const {
  collabRoom,
  collabParticipant,
  collabLoading,
  collabError,
  collabPolling,
  collabShareUrl,
  hasCollabRoom,
  clearCollabError,
  loadRoomFromUrl,
  createRoom: createCollabRoom,
  joinRoom: joinCollabRoom,
  votePoi: voteCollabPoi,
  addCandidate: addCollabCandidate,
  addFeedback: addCollabFeedback,
  syncSharedPlan,
  syncSharedParkingLot,
  startRoomPolling,
  stopRoomPolling,
  buildGroupRevisionPrompt,
} = useTripCollaboration({ API_URL })

// AI修改：正式行程同步狀態。協作房間採簡單 polling，不讓手機/筆電各自留在本機 state。
const syncingPlanFromRoom = ref(false)
const pushingSharedPlan = ref(false)
const syncingParkingFromRoom = ref(false)
const pushingSharedParking = ref(false)
let sharedPlanPushTimer = null
let pendingSharedPlanNote = ''
let pendingSharedParkingNote = ''

// AI修改：revision-based 互動調整狀態。已有行程後，主輸入框會產生修訂提案而不是直接覆蓋正式行程。
const {
  proposedRevision,
  selectedRevisionDays,
  tripAdjusting,
  requestTripRevision,
  toggleRevisionDay,
  applyAllRevision,
  applySelectedRevisionDays,
  discardRevision,
} = useTripRevision({
  API_URL,
  normalizeItineraryActivities,
  getDayDisplayContent,
})

function getRevisionPatchForDay(day) {
  const n = Number(day)
  return (proposedRevision.value?.day_patches || []).find((patch) => Number(patch?.day) === n) || null
}

const selectedDayRevisionPatch = computed(() => {
  if (selectedDay.value === null) return null
  return getRevisionPatchForDay(selectedDay.value)
})

const showTopRevisionPanel = computed(() => proposedRevision.value && !selectedDayRevisionPatch.value)

function applyRoomPlan(room, { source = 'poll' } = {}) {
  if (!room?.current_plan?.itinerary?.length) return false
  syncingPlanFromRoom.value = true
  planResult.value = JSON.parse(JSON.stringify(room.current_plan))
  normalizeItineraryActivities(planResult.value)
  userQuery.value = room.query || userQuery.value
  step.value = Math.max(step.value || 0, 4)
  nextTick(() => {
    syncingPlanFromRoom.value = false
  })
  if (source === 'poll') {
    pushFollowupStatus(`已同步旅伴更新的正式行程（版本 ${room.plan_version || '—'}）。`)
  }
  return true
}

function applyRoomParkingLot(room, { source = 'poll' } = {}) {
  if (!Array.isArray(room?.shared_parking_lot)) return false
  syncingParkingFromRoom.value = true
  parkingLot.value = JSON.parse(JSON.stringify(room.shared_parking_lot))
  nextTick(() => {
    syncingParkingFromRoom.value = false
  })
  if (source === 'poll') {
    pushFollowupStatus(`已同步旅伴更新的暫存區（版本 ${room.parking_version || '—'}）。`)
  }
  return true
}

function startCollabSyncPolling() {
  if (!collabRoom.value?.room_id || !collabParticipant.value?.participant_id) return
  startRoomPolling({
    intervalMs: 3000,
    onRoomUpdated: (room, _oldRoom, meta = {}) => {
      const myId = collabParticipant.value?.participant_id
      if (meta.planChanged) {
        const updatedBy = room.plan_updated_by
        if (!updatedBy || updatedBy !== myId) applyRoomPlan(room, { source: 'poll' })
      }
      if (meta.parkingChanged) {
        const updatedBy = room.parking_updated_by
        if (!updatedBy || updatedBy !== myId) applyRoomParkingLot(room, { source: 'poll' })
      }
    },
  })
}

async function pushSharedPlanUpdate(changeNote = '同步正式行程') {
  if (!groupTripEnabled.value) return
  if (!collabRoom.value?.room_id || !collabParticipant.value?.participant_id) return
  if (!planResult.value?.itinerary?.length || syncingPlanFromRoom.value) return
  if (pushingSharedPlan.value) {
    pendingSharedPlanNote = changeNote
    return
  }
  pushingSharedPlan.value = true
  try {
    await syncSharedPlan({
      currentPlan: planResult.value,
      changeNote,
    })
  } catch (err) {
    pushFollowupStatus(`⚠️ 分享房間同步失敗：${err.message || err}`)
  } finally {
    pushingSharedPlan.value = false
    if (pendingSharedPlanNote) {
      const nextNote = pendingSharedPlanNote
      pendingSharedPlanNote = ''
      scheduleSharedPlanPush(nextNote)
    }
  }
}

function scheduleSharedPlanPush(changeNote = '同步正式行程') {
  if (!groupTripEnabled.value) return
  if (!collabRoom.value?.room_id || !collabParticipant.value?.participant_id) return
  if (syncingPlanFromRoom.value) return
  if (sharedPlanPushTimer) window.clearTimeout(sharedPlanPushTimer)
  sharedPlanPushTimer = window.setTimeout(() => {
    pushSharedPlanUpdate(changeNote)
  }, 900)
}

async function pushSharedParkingUpdate(changeNote = '同步暫存區') {
  if (!groupTripEnabled.value) return
  if (!collabRoom.value?.room_id || !collabParticipant.value?.participant_id) return
  if (syncingParkingFromRoom.value) return
  if (pushingSharedParking.value) {
    pendingSharedParkingNote = changeNote
    return
  }
  pushingSharedParking.value = true
  try {
    await syncSharedParkingLot({
      parkingLot: parkingLot.value,
      changeNote,
    })
  } catch (err) {
    pushFollowupStatus(`⚠️ 暫存區同步失敗：${err.message || err}`)
  } finally {
    pushingSharedParking.value = false
    if (pendingSharedParkingNote) {
      const nextNote = pendingSharedParkingNote
      pendingSharedParkingNote = ''
      pushSharedParkingUpdate(nextNote)
    }
  }
}

async function hydrateCollaborationFromUrl() {
  try {
    const room = await loadRoomFromUrl({ allowStored: groupTripEnabled.value })
    if (!room) return
    groupTripEnabled.value = true
    if (room.current_plan) {
      applyRoomPlan(room, { source: 'load' })
      pushFollowupStatus('已載入朋友分享的共同旅遊規劃房間。')
    }
    applyRoomParkingLot(room, { source: 'load' })
    if (!room.locked) startCollabSyncPolling()
  } catch (err) {
    pushFollowupStatus(`⚠️ 分享房間載入失敗：${err.message || err}`)
  }
}

async function handleCreateCollabRoom(payload = {}) {
  if (!planResult.value?.itinerary?.length || collabLoading.value) return
  try {
    clearCollabError()
    await createCollabRoom({
      currentPlan: planResult.value,
      parkingLot: parkingLot.value,
      query: userQuery.value || '',
      ownerName: payload.ownerName || '我',
      password: payload.password || '',
    })
    groupTripEnabled.value = true
    if (!collabParticipant.value) {
      await joinCollabRoom(payload.ownerName || '我', payload.password || '')
    }
    startCollabSyncPolling()
    pushFollowupStatus('已建立分享房間，可以複製連結給旅伴投票。')
  } catch (err) {
    pushFollowupStatus(`⚠️ 建立分享房間失敗：${err.message || err}`)
  }
}

async function handleJoinCollabRoom(payload) {
  const name = typeof payload === 'string' ? payload : payload?.name
  const password = typeof payload === 'string' ? '' : payload?.password
  try {
    const joined = await joinCollabRoom(name, password || '')
    groupTripEnabled.value = true
    if (joined?.room?.current_plan) {
      applyRoomPlan(joined.room, { source: 'join' })
    }
    applyRoomParkingLot(joined?.room, { source: 'join' })
    startCollabSyncPolling()
    pushFollowupStatus(`已加入共同規劃房間：${name}`)
  } catch (err) {
    pushFollowupStatus(`⚠️ 加入房間失敗：${err.message || err}`)
  }
}

async function handleCollabVote(poiId, voteValue) {
  try {
    await voteCollabPoi(poiId, voteValue)
  } catch (err) {
    pushFollowupStatus(`⚠️ 投票失敗：${err.message || err}`)
  }
}

async function handleCollabCandidate(payload) {
  try {
    const room = await addCollabCandidate({
      name: payload?.name || '',
      note: payload?.note || '',
      query: userQuery.value || '',
    })
    pushFollowupStatus(room.candidate_message || '已新增旅伴候選景點。')
  } catch (err) {
    pushFollowupStatus(`⚠️ 新增候選失敗：${err.message || err}`)
  }
}

async function handleCollabFeedback(note) {
  try {
    await addCollabFeedback(note)
    pushFollowupStatus('已記錄旅伴文字意見。')
  } catch (err) {
    pushFollowupStatus(`⚠️ 送出意見失敗：${err.message || err}`)
  }
}

async function handleGroupRevisionRequest() {
  if (!planResult.value?.itinerary?.length) return
  const prompt = buildGroupRevisionPrompt()
  if (!prompt) return
  selectedDay.value = null
  userInput.value = prompt
  await nextTick()
  adjustUserInputHeight()
  await submitMainInput()
}

async function handleManualParkingAdd(payload) {
  const name = String(payload?.name || '').trim()
  if (!name || parkingResolving.value) return
  parkingResolving.value = true
  try {
    const res = await fetch(`${API_URL}/api/manual_attraction`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        name,
        note: payload?.note || '',
        query: userQuery.value || '',
        category: 'attraction',
      }),
    })
    const data = await res.json()
    if (!res.ok) throw new Error(data?.detail || '景點查詢失敗')
    const activity = data.activity || { text: `• ${name}`, title: name, manual: true, needs_verification: true }
    addActivityToParking(activity, {
      message: data.found
        ? `已查到「${activity.title || name}」並加入暫存區`
        : `已將「${activity.title || name}」以手動景點加入暫存區`,
    })
    pushFollowupStatus(`📍 ${data.message || '已加入暫存區。'}`)
  } catch (err) {
    addActivityToParking(
      {
        text: `• ${name}`,
        title: name,
        manual: true,
        source: 'manual',
        note: payload?.note || '',
        needs_verification: true,
      },
      { message: `已先將「${name}」加入暫存區（尚未查到地圖資料）` },
    )
    pushFollowupStatus(`⚠️ 手動景點查詢失敗，已先加入暫存區：${err.message || err}`)
  } finally {
    parkingResolving.value = false
  }
}

async function handleRecommendParkingDay(_index, item) {
  const activity = item?.activity || item || {}
  const title = activity.title || String(activity.text || '').replace(/^•\s*/, '') || '這個景點'
  const meta = [
    activity.address && `地址：${activity.address}`,
    activity.rating && `評分：${activity.rating}`,
    activity.category && `類型：${activity.category}`,
    activity.note && `備註：${activity.note}`,
  ].filter(Boolean).join('；')
  userInput.value = [
    `請根據目前完整正式行程，建議「${title}」最適合放在哪一天、哪個位置。`,
    meta ? `景點資料：${meta}` : '',
    '請先產生修訂提案，不要直接覆蓋正式行程；如果需要替換或調整時間，請說明理由。',
  ].filter(Boolean).join('\n')
  selectedDay.value = null
  await nextTick()
  adjustUserInputHeight()
  await submitMainInput()
}

watch(
  [parkingLot, dirtyDays, lastDragMessage],
  () => {
    schedulePersistConversation()
    pushSharedParkingUpdate('同步暫存區')
  },
  { deep: true },
)

const itineraryStepNumber = computed(() => {
  const p = planResult.value
  if (!p) return 3
  let n = 1
  if (!p.skip_flight) n += 1
  if (!p.skip_hotel) n += 1
  return n
})

const hotelStepNumber = computed(() => {
  const p = planResult.value
  if (!p) return 2
  return p.skip_flight ? 1 : 2
})

function scrollChatToBottom() {
  nextTick(() => {
    const el = chatContentRef.value
    if (el) el.scrollTop = el.scrollHeight
  })
}

// --- 輔助 ---
const addAIMessage = (text) => {
  messages.value.push({ role: 'ai', text })
  scrollChatToBottom()
}

const {
  flightOptionsList,
  selectedFlight,
  returnFlightOptionsList,
  selectedReturnFlight,
  formatFlightTitle,
  formatFlightDetail,
  formatFlightPriceBreakdown,
  formatReturnFlightPriceNote,
  formatFlightBaggageNote,
  flightDisplay,
  returnFlightDisplay,
  shouldUseSmartFlightSearch,
  flightSourceLabel,
  flightProviderSummary,
  fetchSmartCheapestFlights,
  mergeSmartFlightSearchResult,
  flightPanelStatus,
} = useFlightSelection({
  planResult,
  step,
  selectedFlightIndex,
  tripScope,
  forceSkipFlight,
  confirmedFlight,
  API_URL,
  demoMode: DEMO_MODE,
  mockFlights: MOCK_FLIGHTS,
})

const {
  hotelOptionsList,
  hotelSegmentsList,
  isMultiHotelMode,
  lodgingDraftPending,
  lodgingReady,
  lodgingPanelStatus,
  itineraryPanelStatus,
  parkingPanelStatus,
  mainInputPlaceholder,
  segmentOptions,
  selectedSegmentOptionIndex,
  selectedHotelForSegment,
  setSegmentHotelPick,
  initSegmentHotelPickMap,
  selectedHotel,
  hotelDisplay,
  estimateTripNights,
  summaryTotalCost,
} = useLodgingSelection({
  planResult,
  step,
  selectedHotelIndex,
  segmentHotelPick,
  selectedFlight,
  selectedDay,
  parkingLot,
  pushingSharedParking,
  confirmedHotel,
  demoMode: DEMO_MODE,
  mockHotels: MOCK_HOTELS,
})

/*
前端按下開始規劃時的主任務
第一階段：清理戰場與狀態重置 (第 780~798 行)
第二階段：展示模式攔截 (第 800~846 行)
第三階段：呼叫後端核心 API (第 848~869 行)
第四階段：進階的「智慧機票比價」 (第 871~896 行)
第五階段：決定使用者的「下一步」 (第 898~920 行)
第六階段：全局錯誤處理與收尾 (第 921~926 行)
*/
const startPlanning = async () => {
  stopSpeechRecognitionFromPlanning()
  voiceStatus.value = ''
  if (!userInput.value.trim()) return
  ensureActiveConversation()
  const query = userInput.value.trim()
  messages.value.push({ role: 'user', text: query })
  scrollChatToBottom()
  userInput.value = ''
  selectedDay.value = null
  globalDiscussMessages.value = []
  globalDiscussInput.value = ''
  globalKeepPick.value = {}
  companionHistory.value = []
  followupStatusMessages.value = []
  step.value = 1
  loading.value = true
  errorMessage.value = ''
  progress.value = 20
  confirmedFlight.value = false
  confirmedHotel.value = false
  selectedFlightIndex.value = 0
  selectedHotelIndex.value = 0
  const scopeLabel = tripScope.value === 'domestic' ? '國內' : '國外'
  const hotelLabel = accommodationMode.value === 'hotel' ? '要查飯店' : '不查飯店'
  addAIMessage(`收到！（${scopeLabel}／${hotelLabel}）正在搜尋景點${tripScope.value === 'international' && !forceSkipFlight.value ? '、航班' : ''}${accommodationMode.value === 'hotel' ? '與飯店' : ''}…`)

  if (DEMO_MODE) {
    userQuery.value = query
    await new Promise(r => setTimeout(r, 1500))
    progress.value = 100
    planResult.value = {
      status: 'success',
      progress: 100,
      date_range: '2026-03-15 至 2026-03-19',
      itinerary: MOCK_ITINERARY.map(d => ({ ...d })),
      flight: MOCK_FLIGHTS[0],
      hotel: MOCK_HOTELS[0],
      total_cost: 0
    }
    normalizeItineraryActivities(planResult.value)
    addAIMessage('我已經幫你找好幾個航班與飯店選項，請先選一個航班再確認。')
    step.value = 2
    loading.value = false
    return
  }

  try {
    const useSmartFlight = shouldUseSmartFlightSearch.value
    let usedSmartFlightResult = false
    const res = await fetch(`${API_URL}/api/plan`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        query,
        trip_scope: tripScope.value,
        need_hotel: accommodationMode.value === 'hotel',
        force_skip_flight: tripScope.value === 'international' && forceSkipFlight.value,
        transport_pref: transportPref.value,
        pace: pace.value,
        dietary_notes: dietaryNotes.value.trim(),
        travel_with_kids: withKids.value,
        travel_with_seniors: withSeniors.value,
      })
    })
    const data = await res.json()
    progress.value = 100

    if (data.status !== 'success') {
      errorMessage.value = data.message || '規劃失敗'
      addAIMessage(`❌ ${errorMessage.value}`)
      step.value = 0
      return
    }

    let mergedPlan = data
    if (useSmartFlight) {
      try {
        progress.value = 85
        addAIMessage('正在用已設定的機票來源比價來回票，會避開你提到的不方便日期。')
        const smartFlights = await fetchSmartCheapestFlights(query)
        mergedPlan = mergeSmartFlightSearchResult(data, smartFlights)
        usedSmartFlightResult = !!mergedPlan?.smart_flight_search
        const cheapest = smartFlights.cheapest
        const priceText = cheapest?.price != null ? `TWD ${Math.round(cheapest.price)}` : '價格待確認'
        const dateText = cheapest?.departure_date && cheapest?.return_date
          ? `${cheapest.departure_date} → ${cheapest.return_date}`
          : '日期待確認'
        const sourceText = cheapest?.source ? `，來源 ${flightSourceLabel(cheapest.source)}` : ''
        const providerSummary = flightProviderSummary(smartFlights.providers || [])
        const providerText = providerSummary.pricedCount
          ? `${providerSummary.pricedCount} 個來源回傳價格：${providerSummary.text}`
          : '沒有來源回傳可計價航班'
        const unavailableText = providerSummary.unavailableCount
          ? `，${providerSummary.unavailableCount} 個來源未啟用或未回價`
          : ''
        const optionCount = Array.isArray(smartFlights.options) ? smartFlights.options.length : 0
        const optionText = optionCount > 1 ? `已列出 ${optionCount} 個候選。` : ''
        addAIMessage(`已完成機票比價：${providerText}${unavailableText}。最低來回票 ${priceText}（${dateText}${sourceText}）。${optionText}`)
      } catch (flightErr) {
        addAIMessage(`⚠️ 機票比價暫時沒有可用結果：${flightErr.message || flightErr}。先保留行程草案，機票稍後可再查。`)
      }
    }

    planResult.value = mergedPlan
    userQuery.value = query
    normalizeItineraryActivities(planResult.value)

    if (planResult.value.skip_flight) confirmedFlight.value = true
    else confirmedFlight.value = false
    if (planResult.value.skip_hotel) confirmedHotel.value = true
    else confirmedHotel.value = false

    if (planResult.value.skip_flight && planResult.value.skip_hotel) {
      addAIMessage('已依選項略過機票與飯店，直接產生景點行程；可點選每日與 AI 討論。')
      step.value = 4
    } else if (planResult.value.skip_flight) {
      addAIMessage('已依你的需求先產生行程草案；請先討論定稿，之後再安排住宿。')
      step.value = 4
    } else {
      addAIMessage(
        usedSmartFlightResult
          ? '已用四源比價列出來回航班，請先選航班；行程定稿後再安排住宿。'
          : '我已先產生行程與航班草案；行程定稿後再安排住宿。'
      )
      step.value = 2
    }
  } catch (err) {
    errorMessage.value = err.message || '連線失敗'
    addAIMessage(`❌ ${errorMessage.value}\n請確認後端已啟動：${API_URL}`)
    step.value = 0
  } finally {
    loading.value = false
  }
}

const confirmFlight = () => {
  if (selectedFlight.value) {
    planResult.value = {
      ...planResult.value,
      flight: selectedFlight.value,
      outbound_flight: selectedFlight.value,
      return_flight: selectedReturnFlight.value || planResult.value?.return_flight || null,
    }
  }
  confirmedFlight.value = true
  if (lodgingDraftPending.value) {
    addAIMessage('✓ 航班已確認。先進入行程討論，等你定稿後再安排分段住宿。')
  } else if (isMultiHotelMode.value) {
    addAIMessage('✓ 航班已確認。已依行程切成多段住宿，請確認分段飯店安排。')
  } else {
    addAIMessage(planResult.value?.hotel_options?.length ? '✓ 航班已確認。已為你篩出三種飯店（最便宜／評價最好／CP值最高），請選一個再確認。' : '✓ 航班已確認，請從下方選一個飯店再按確認。')
  }
  step.value = lodgingDraftPending.value ? 4 : 3
}

const confirmHotel = () => {
  if (isMultiHotelMode.value) {
    const segs = hotelSegmentsList.value || []
    const nextSegs = segs.map((seg, idx) => {
      const picked = selectedHotelForSegment(seg, idx) || seg.hotel || {}
      const nights = Number(seg.nights || 0)
      const price = Number(picked?.price || 0)
      return {
        ...seg,
        hotel: picked,
        estimated_cost: Number.isFinite(price) ? price * nights : seg.estimated_cost,
      }
    })
    const hotelCost = nextSegs.reduce((acc, s) => acc + Number(s.estimated_cost || 0), 0)
    const f = selectedFlight.value || planResult.value?.flight
    const fp = Number(f?.price || 0)
    planResult.value = {
      ...planResult.value,
      hotel_segments: nextSegs,
      hotel: nextSegs[0]?.hotel || planResult.value?.hotel,
      total_cost: fp + hotelCost,
      cost_breakdown: fp > 0
        ? `航班 TWD ${fp} + 住宿 TWD ${Math.round(hotelCost)}`
        : `住宿 TWD ${Math.round(hotelCost)}`,
    }
    confirmedHotel.value = true
    addAIMessage('✓ 分段住宿已確認，以下是每日行程，可以逐日跟我討論調整。')
    step.value = 4
    return
  }
  if (planResult.value?.hotel_options?.length && selectedHotel.value) {
    planResult.value = { ...planResult.value, hotel: selectedHotel.value }
  }
  confirmedHotel.value = true
  const flight = selectedFlight.value || planResult.value?.flight
  const hotel = selectedHotel.value || planResult.value?.hotel
  if (hotel && hotel.price != null) {
    const nights = estimateTripNights()
    const flightPrice = Number(flight?.price || 0)
    const hotelCost = hotel.price * nights
    planResult.value = {
      ...planResult.value,
      flight,
      hotel,
      total_cost: flightPrice + hotelCost,
      cost_breakdown: flightPrice > 0
        ? `航班 TWD ${flightPrice} + 飯店 TWD ${hotel.price} x ${nights}晚`
        : `飯店 TWD ${hotel.price} x ${nights}晚`
    }
  }
  addAIMessage('✓ 飯店已確認，以下是每日行程，可以逐日跟我討論調整。')
  step.value = 4
}

const confirmAllAndFinish = () => {
  addAIMessage('🎉 行程已全部確認！祝你旅途愉快。')
  step.value = 5
  progress.value = 100
}

const planLodgingAfterFinalize = async () => {
  if (DEMO_MODE || !planResult.value?.itinerary?.length || loading.value || discussingDay.value != null || discussingGlobal.value) return
  loading.value = true
  try {
    const p = planResult.value
    const res = await fetch(`${API_URL}/api/plan_lodging`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        query: userQuery.value || '',
        itinerary: p.itinerary.map(d => ({ day: d.day, title: d.title ?? '', content: getDayDisplayContent(d) })),
        trip_scope: p.trip_scope || tripScope.value,
        need_hotel: p.skip_hotel != null ? !p.skip_hotel : accommodationMode.value === 'hotel',
        force_skip_flight: (p.trip_scope || tripScope.value) === 'international' && !!p.skip_flight,
        transport_pref: transportPref.value,
        pace: pace.value,
        dietary_notes: dietaryNotes.value,
        travel_with_kids: withKids.value,
        travel_with_seniors: withSeniors.value,
        flight: selectedFlight.value || p.flight || null,
      }),
    })
    const data = await res.json()
    if (data.status !== 'success') {
      addAIMessage(`❌ 住宿規劃失敗：${data.message || '未知錯誤'}`)
      return
    }
    planResult.value = {
      ...planResult.value,
      hotel: data.hotel ?? planResult.value.hotel,
      hotel_options: data.hotel_options ?? planResult.value.hotel_options,
      hotel_segments: data.hotel_segments ?? [],
      lodging_mode: data.lodging_mode ?? planResult.value.lodging_mode,
      lodging_summary: data.lodging_summary ?? planResult.value.lodging_summary,
      total_cost: data.total_cost ?? planResult.value.total_cost,
      cost_breakdown: data.cost_breakdown ?? planResult.value.cost_breakdown,
    }
    initSegmentHotelPickMap(data.hotel_segments || [])
    if (data.message) addAIMessage(`🏨 ${data.message}`)
  } catch (err) {
    addAIMessage(`❌ 住宿規劃連線失敗：${err.message || err}`)
  } finally {
    loading.value = false
  }
}

const downloadGuidelinePdf = async () => {
  if (!planResult.value?.itinerary?.length || loading.value) return
  loading.value = true
  try {
    const res = await fetch(`${API_URL}/api/export_guideline_pdf`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        query: userQuery.value || userInput.value || '',
        plan: planResult.value,
      }),
    })
    if (!res.ok) {
      const text = await res.text()
      throw new Error(text || 'PDF 產生失敗')
    }
    const blob = await res.blob()
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = 'travel-guideline.pdf'
    document.body.appendChild(a)
    a.click()
    a.remove()
    URL.revokeObjectURL(url)
    addAIMessage('📄 已產生旅遊指南 PDF。')
  } catch (err) {
    addAIMessage(`❌ PDF 產生失敗：${err.message || err}`)
  } finally {
    loading.value = false
  }
}

function snapshotItineraryState() {
  const out = {}
  const it = planResult.value?.itinerary || []
  for (const d of it) {
    out[Number(d.day)] = {
      title: String(d.title || ''),
      content: String(getDayDisplayContent(d) || ''),
    }
  }
  return out
}

function pushFollowupStatus(text) {
  const t = String(text || '').trim()
  if (!t) return
  followupStatusMessages.value = [...followupStatusMessages.value, t]
}

function handleRequestRevalidate(day) {
  selectedDay.value = Number(day)
  userInput.value = `請檢查 Day ${day} 手動調整後是否合理，必要時提出一份修訂提案，但先不要直接覆蓋正式行程。`
  pushFollowupStatus(`🧭 已把 Day ${day} 的檢查指令放到輸入框，按送出即可請 AI 檢查。`)
  nextTick(() => adjustUserInputHeight())
}

async function handleRequestAiAtSlot(day, index, text) {
  const dayNum = Number(day)
  const slotIndex = Number(index)
  const activities = getDayActivities(dayNum)
  const prev = activities[slotIndex - 1]?.text || '（此位置前面沒有活動）'
  const next = activities[slotIndex]?.text || '（此位置後面沒有活動）'
  selectedDay.value = dayNum
  userInput.value = [
    `請針對 Day ${dayNum} 的第 ${slotIndex + 1} 個插入位置提出修訂提案。`,
    `使用者想法：${text}`,
    `位置脈絡：前一個活動是「${prev}」，後一個活動是「${next}」。`,
    '請保留原本正式行程，先產生新的建議行程與修改理由，不要直接覆蓋。',
  ].join('\n')
  await nextTick()
  adjustUserInputHeight()
  await submitMainInput()
}

async function discussFromMainInput() {
  const text = String(userInput.value || '').trim()
  if (!text) return
  if (loading.value || discussingDay.value != null || discussingGlobal.value) return
  if (!planResult.value?.itinerary?.length) return //check day != 0

  userInput.value = ''
  messages.value.push({ role: 'user', text })
  companionHistory.value.push({ role: 'user', text })
  scrollChatToBottom() //slide chat window

  const before = snapshotItineraryState()
  const localAck = '🤝 收到，正在幫你處理你的調整…'
  pushFollowupStatus(localAck)
  companionHistory.value.push({ role: 'assistant', text: localAck })

  const maybeDay = extractTargetDayFromText(text)
  const validDays = new Set((planResult.value?.itinerary || []).map((d) => Number(d.day)))
  if (maybeDay && validDays.has(maybeDay)) {
    await sendDayDiscussion(maybeDay, { apiText: text, displayText: text })
    const after = snapshotItineraryState()
    const summary = summarizeItineraryChanges(before, after)
    const done = `✅ Day ${maybeDay} 已處理完成。${summary}`
    pushFollowupStatus(done)
    companionHistory.value.push({ role: 'assistant', text: done })
    return
  }

  globalDiscussInput.value = text
  await sendGlobalDiscussion()
  const after = snapshotItineraryState()
  const summary = summarizeItineraryChanges(before, after)
  const done = `✅ 整體行程已處理完成。${summary}`
  pushFollowupStatus(done)
  companionHistory.value.push({ role: 'assistant', text: done })
}

// AI修改：新的主對話入口。已有正式行程後，不直接改 planResult，而是產生 proposedRevision 給使用者確認。
async function handleTripConversation() {
  const text = String(userInput.value || '').trim()
  if (!text) return
  if (loading.value || tripAdjusting.value || discussingDay.value != null || discussingGlobal.value) return
  if (!planResult.value?.itinerary?.length) return

  userInput.value = ''
  messages.value.push({ role: 'user', text })
  companionHistory.value.push({ role: 'user', text })
  scrollChatToBottom()

  const scope = selectedDay.value !== null ? 'day' : 'global'
  const day = selectedDay.value !== null ? selectedDay.value : null
  const localAck = scope === 'day'
    ? `🤝 收到，我會針對 Day ${day} 產生一份修訂提案，先不覆蓋原行程。`
    : '🤝 收到，我會根據目前正式行程產生一份修訂提案，先不覆蓋原行程。'
  pushFollowupStatus(localAck)
  companionHistory.value.push({ role: 'assistant', text: localAck })

  try {
    const data = await requestTripRevision({
      message: text,
      query: userQuery.value || '',
      plan: {
        ...planResult.value,
        flight: selectedFlight.value || planResult.value.flight || null,
        hotel: selectedHotel.value || planResult.value.hotel || null,
        total_cost: summaryTotalCost.value ?? planResult.value.total_cost ?? null,
      },
      preferences: {
        trip_scope: planResult.value.trip_scope || tripScope.value,
        need_hotel: planResult.value.skip_hotel != null ? !planResult.value.skip_hotel : accommodationMode.value === 'hotel',
        transport_pref: transportPref.value,
        pace: pace.value,
        dietary_notes: dietaryNotes.value,
        travel_with_kids: withKids.value,
        travel_with_seniors: withSeniors.value,
      },
      history: messages.value.slice(-10),
      scope,
      day,
    })

    const reply = data?.reply || '我已產生一份修訂提案，請在右側確認是否套用。'
    messages.value.push({ role: 'ai', text: reply })
    companionHistory.value.push({ role: 'assistant', text: reply })
    pushFollowupStatus(data?.requires_confirmation === false ? 'ℹ️ 這次回覆不需要套用變更。' : '📝 已產生修訂提案，請在右側選擇套用或保留原方案。')
  } catch (err) {
    const msg = `❌ 產生修訂提案失敗：${err.message || err}`
    messages.value.push({ role: 'ai', text: msg })
    pushFollowupStatus(msg)
  } finally {
    scrollChatToBottom()
  }
}

function handleApplyAllRevision() {
  const ok = applyAllRevision(planResult)
  if (!ok) return
  dirtyDays.value = {}
  messages.value.push({ role: 'ai', text: '已套用 AI 建議版本，右側正式行程已更新。' })
  pushFollowupStatus('✅ 已套用 AI 建議版本。')
}

function handleApplySelectedRevisionDays() {
  const selectedDays = Object.keys(selectedRevisionDays.value)
    .filter((day) => selectedRevisionDays.value[day])
    .map((day) => Number(day))
  const ok = applySelectedRevisionDays(planResult)
  if (!ok) return
  selectedDays.forEach(clearDirtyDay)
  messages.value.push({ role: 'ai', text: '已套用你勾選的天數，其他天保留原本安排。' })
  pushFollowupStatus('✅ 已套用勾選天數，未勾選部分保留原方案。')
}

function handleDiscardRevision() {
  discardRevision()
  messages.value.push({ role: 'ai', text: '已保留原本行程，這次修訂沒有套用。' })
  pushFollowupStatus('↩️ 已取消修訂提案，正式行程未變更。')
}

const submitMainInput = async () => {
  if (planResult.value?.itinerary?.length) {
    await handleTripConversation()
    return
  }
  await startPlanning()
}

</script>

<template>
  <div class="app-layout">
    <div class="chat-section">
      <div class="header">
        <h1>🤖 AI 旅遊助理</h1>
        <p class="sub">國內／國外 · 可略過機票 · 語音輸入 · 動線距離參考 · 討論串真實 AI <span v-if="DEMO_MODE" class="demo-badge">Demo</span></p>
        <div class="progress-bar">
          <div class="progress-fill" :style="{ width: progress + '%' }"></div>
        </div>
        <div class="conv-bar">
          <div class="conv-bar-row">
            <label class="conv-label" for="travel-conv-select">對話紀錄</label>
            <select
              id="travel-conv-select"
              class="conv-select"
              :value="activeConversationId || ''"
              @change="onConversationSelect"
            >
              <option value="" disabled>{{ conversations.length ? '切換先前規劃…' : '尚無已存紀錄' }}</option>
              <option
                v-if="activeConversationId && !activeConversationInList"
                :value="activeConversationId"
              >（目前對話 · 將在變更後自動存檔）</option>
              <option v-for="c in conversationsSorted" :key="c.id" :value="c.id">{{ c.title }}</option>
            </select>
            <button type="button" class="btn-new-conv" @click="startNewConversation">＋新對話</button>
          </div>
          <p class="conv-hint">紀錄存在本機瀏覽器（與 ChatGPT 分頁類似），換電腦或清除網站資料後會消失。</p>
        </div>
      </div>

      <div ref="chatContentRef" class="content">
        <div class="chat-container">
          <div
            v-for="(msg, index) in messages"
            :key="index"
            :class="['chat-message', msg.role === 'user' ? 'user-row' : '']"
          >
            <div v-if="msg.role === 'ai'" class="avatar">🤖</div>
            <div :class="['message-bubble', msg.role]">{{ msg.text }}</div>
          </div>

          <!-- Step 2: 航班選擇（三選一：最便宜／時間最好／航程最短，或單筆） -->
          <div v-if="step >= 2 && !planResult?.skip_flight && (flightOptionsList.length || flightDisplay)" class="step-block">
            <div class="step-label">步驟 1 · 選擇航班</div>
            <template v-if="flightOptionsList.length > 0">
              <div
                v-for="(opt, idx) in flightOptionsList"
                :key="idx"
                :class="['card', 'option-card', { selected: !confirmedFlight && selectedFlightIndex === idx }]"
                @click="() => { if (!confirmedFlight) selectedFlightIndex = idx }"
              >
                <div class="card-title">✈️ {{ formatFlightTitle(opt.flight) }} <span v-if="opt.label" class="opt-label">{{ opt.label }}</span></div>
                <div class="card-detail">{{ formatFlightDetail(opt.flight) || '航班時間待確認' }}</div>
                <div v-if="formatFlightPriceBreakdown(opt.flight)" class="card-note">{{ formatFlightPriceBreakdown(opt.flight) }}</div>
                <div v-if="formatFlightBaggageNote(opt.flight)" class="card-note">{{ formatFlightBaggageNote(opt.flight) }}</div>
                <BookingLinks :urls="opt.flight?.booking_urls" />
              </div>
              <div class="return-flight-block">
                <div class="return-flight-title">返程航班</div>
                <template v-if="returnFlightOptionsList.length">
                  <div
                    v-for="(opt, idx) in returnFlightOptionsList"
                    :key="'return-flight-'+idx"
                    class="card option-card return-flight-card"
                  >
                    <div class="card-title">↩ {{ formatFlightTitle(opt.flight, '返程航班') }} <span v-if="opt.label" class="opt-label">{{ opt.label }}</span></div>
                    <div class="card-detail">{{ formatFlightDetail(opt.flight) || '返程時間待確認' }}</div>
                    <div v-if="formatReturnFlightPriceNote(opt.flight)" class="card-note">{{ formatReturnFlightPriceNote(opt.flight) }}</div>
                    <div v-if="formatFlightBaggageNote(opt.flight)" class="card-note">{{ formatFlightBaggageNote(opt.flight) }}</div>
                    <BookingLinks :urls="opt.flight?.booking_urls" />
                  </div>
                </template>
                <div v-else class="return-flight-empty">尚未取得可列出的返程航班，請以訂票連結再次確認。</div>
              </div>
              <button v-if="!confirmedFlight" class="btn-confirm" @click="confirmFlight">確認航班</button>
              <span v-else class="confirmed-tag">✓ 已確認 {{ formatFlightTitle(selectedFlight) }}<span v-if="selectedReturnFlight"> / {{ formatFlightTitle(selectedReturnFlight, '返程航班') }}</span></span>
            </template>
            <template v-else-if="flightDisplay">
              <div class="card">
                <div class="card-title">✈️ {{ flightDisplay.title }}</div>
                <div class="card-detail">{{ flightDisplay.detail }}</div>
                <div v-if="formatFlightPriceBreakdown(selectedFlight)" class="card-note">{{ formatFlightPriceBreakdown(selectedFlight) }}</div>
                <div v-if="formatFlightBaggageNote(selectedFlight)" class="card-note">{{ formatFlightBaggageNote(selectedFlight) }}</div>
                <BookingLinks :urls="selectedFlight?.booking_urls" />
                <div v-if="returnFlightDisplay" class="return-flight-block single">
                  <div class="return-flight-title">返程航班</div>
                  <div class="card-detail">↩ {{ returnFlightDisplay.title }} · {{ returnFlightDisplay.detail }}</div>
                  <div v-if="formatReturnFlightPriceNote(selectedReturnFlight)" class="card-note">{{ formatReturnFlightPriceNote(selectedReturnFlight) }}</div>
                  <div v-if="formatFlightBaggageNote(selectedReturnFlight)" class="card-note">{{ formatFlightBaggageNote(selectedReturnFlight) }}</div>
                </div>
                <button v-if="!confirmedFlight" class="btn-confirm" @click="confirmFlight">確認航班</button>
                <span v-else class="confirmed-tag">✓ 已確認</span>
              </div>
            </template>
          </div>

          <!-- Step 3: 飯店選擇（三選一：最便宜／評價最好／CP值最高，或單筆） -->
          <div v-if="step === 3 && !planResult?.skip_hotel && lodgingReady && (hotelOptionsList.length || hotelDisplay || hotelSegmentsList.length)" class="step-block">
            <div class="step-label">步驟 {{ hotelStepNumber }} · 選擇飯店</div>
            <template v-if="hotelSegmentsList.length > 1">
              <div class="hotel-segment-note">
                已依行程節奏分成 {{ hotelSegmentsList.length }} 段住宿（先用推薦飯店），後續可再做細調。
              </div>
              <div
                v-for="(seg, sidx) in hotelSegmentsList"
                :key="seg.segment_id || sidx"
                class="card hotel-segment-card"
              >
                <div class="card-title">
                  🧭 住宿段 {{ sidx + 1 }} · Day {{ seg.start_day }} - Day {{ seg.end_day }}
                </div>
                <div class="card-detail">
                  {{ seg.hotel?.name || '住宿' }} · {{ seg.nights || 0 }} 晚 ·
                  TWD {{ seg.hotel?.price ?? '—' }}/晚
                </div>
                <div v-if="seg.estimated_cost != null" class="card-detail">
                  估算段落費用：TWD {{ Number(seg.estimated_cost || 0).toLocaleString() }}
                </div>
                <BookingLinks :urls="seg.hotel?.booking_urls" />
              </div>
              <button v-if="!confirmedHotel" class="btn-confirm" @click="confirmHotel">確認分段住宿</button>
              <span v-else class="confirmed-tag">✓ 已確認分段住宿</span>
            </template>
            <template v-else-if="hotelOptionsList.length > 0">
              <div
                v-for="(opt, idx) in hotelOptionsList"
                :key="idx"
                :class="['card', 'option-card', { selected: !confirmedHotel && selectedHotelIndex === idx }]"
                @click="() => { if (!confirmedHotel) selectedHotelIndex = idx }"
              >
                <div class="card-title">🏨 {{ opt.hotel?.name || opt.hotel?.hotel_name }} <span v-if="opt.label" class="opt-label">{{ opt.label }}</span></div>
                <div class="card-detail">{{ opt.hotel?.rating != null && opt.hotel?.rating !== '-' ? `⭐ ${opt.hotel.rating}` : '' }} {{ opt.hotel?.reviews != null ? ` · ${opt.hotel.reviews} 則評論` : '' }} · TWD {{ opt.hotel?.price ?? '—' }}/晚</div>
                <BookingLinks :urls="opt.hotel?.booking_urls" />
              </div>
              <button v-if="!confirmedHotel" class="btn-confirm" @click="confirmHotel">確認飯店</button>
              <span v-else class="confirmed-tag">✓ 已確認 {{ selectedHotel?.name || selectedHotel?.hotel_name }}</span>
            </template>
            <template v-else-if="hotelDisplay">
              <div class="card">
                <div class="card-title">🏨 {{ hotelDisplay.name }}</div>
                <div class="card-detail">{{ hotelDisplay.detail }}</div>
                <BookingLinks :urls="selectedHotel?.booking_urls" />
                <button v-if="!confirmedHotel" class="btn-confirm" @click="confirmHotel">確認飯店</button>
                <span v-else class="confirmed-tag">✓ 已確認</span>
              </div>
            </template>
          </div>

          <!-- 已進入某日：左側只顯示該日討論 + 返回 -->
          <div v-if="step >= 4 && selectedDay !== null" class="step-block day-chat-view">
            <div class="step-label">Day {{ selectedDay }} 討論 · 右側可勾選保留/刪除行程</div>
            <button type="button" class="btn-back-inline" @click="selectedDay = null">← 返回總覽與整體調整</button>
            <div class="day-discuss">
              <div
                v-for="(d, i) in (dayDiscussions[selectedDay] || [])"
                :key="i"
                :class="['discuss-msg', d.role]"
                :style="d.role === 'ai' ? { color: '#1a1a1a', backgroundColor: '#e8eaf0', padding: '8px 10px', borderRadius: '8px', marginBottom: '6px' } : {}"
              >
                {{ d.text }}
              </div>
              <div v-if="discussingDay === selectedDay" class="discuss-msg ai typing">AI 思考中...</div>
              <div v-if="getLatestDiscussCandidates(selectedDay)?.length" class="candidate-panel">
                <div class="candidate-head">勾選要保留的排法（取消勾選＝不要），再合併為單一日程</div>
                <label
                  v-for="c in getLatestDiscussCandidates(selectedDay)"
                  :key="c.id"
                  class="candidate-label"
                >
                  <input
                    type="checkbox"
                    :checked="isCandidatePicked(selectedDay, c.id)"
                    :disabled="discussingDay !== null || discussingGlobal"
                    @change="setCandidatePick(selectedDay, c.id, $event.target.checked)"
                  />
                  <span class="candidate-block">
                    <span class="candidate-title">{{ c.title }}</span>
                    <ul class="candidate-lines">
                      <li v-for="(ln, li) in (c.lines || [])" :key="li">{{ ln }}</li>
                    </ul>
                  </span>
                </label>
                <div class="candidate-actions">
                  <button
                    type="button"
                    class="btn-candidate-merge"
                    :disabled="discussingDay !== null || discussingGlobal"
                    @click="applyCandidateMerge(selectedDay)"
                  >依勾選合併並更新行程</button>
                  <button
                    type="button"
                    class="btn-candidate-suggest"
                    :disabled="discussingDay !== null || discussingGlobal"
                    @click="requestDayOptionCandidates(selectedDay)"
                  >請 AI 列出多種排法</button>
                </div>
              </div>
              <label v-if="!DEMO_MODE" class="cascade-opt">
                <input v-model="cascadeAfterEdit" type="checkbox" />
                若修改了此日行程，自動重排<strong>後面幾天</strong>（避開重複、銜接動線）
              </label>
              <p v-if="voiceStatus && step >= 4 && selectedDay !== null" class="voice-hint-discuss">{{ voiceStatus }}</p>
              <div class="discuss-input-row">
                <button
                  type="button"
                  class="btn-day-voice"
                  :class="{ 'btn-day-voice-on': voiceListening && voiceRoute === 'day' && voiceDayNum === selectedDay }"
                  :disabled="discussingDay !== null || discussingGlobal"
                  title="語音輸入（再按一次結束）"
                  @click="toggleVoiceInputForDay(selectedDay)"
                >🎤</button>
                <input
                  v-model="dayInput[selectedDay]"
                  :disabled="discussingDay !== null || discussingGlobal"
                  placeholder="與 AI 討論此日行程…"
                  @keyup.enter="sendDayDiscussion(selectedDay)"
                />
                <button class="btn-send" :disabled="discussingDay !== null || discussingGlobal" @click="sendDayDiscussion(selectedDay)">送出</button>
              </div>
            </div>
          </div>

          <!-- Step 4 總覽：每日行程列表，點「進入」到該日討論 -->
          <div v-else-if="step >= 4 && planResult?.itinerary?.length" class="step-block">
            <div class="step-label">步驟 {{ itineraryStepNumber }} · 每日行程（點選某日進入編輯／與 AI 討論）</div>

            <div v-for="day in planResult.itinerary" :key="day.day" class="day-block day-block-entry">
              <div class="day-title">Day {{ day.day }} - {{ day.title }}</div>
              <div class="overview-activity-list compact-left">
                <div
                  v-for="(a, idx) in getDayActivities(day.day)"
                  :key="`left-${day.day}-${idx}`"
                  class="overview-activity-row"
                >
                  <div class="overview-activity-text">{{ a.text }}</div>
                  <div class="activity-quick-actions">
                    <button
                      type="button"
                      class="btn-poi-info"
                      @click.stop="openActivityPopover(day.day, idx)"
                    >查看介紹</button>
                    <span v-if="formatRoutePill(getActivityRouteLeg(day.day, idx))" class="route-pill">
                      {{ formatRoutePill(getActivityRouteLeg(day.day, idx)) }}
                    </span>
                    <span v-if="getAlternativeCandidateCount(day.day, idx) > 0" class="alternative-count">
                      {{ getAlternativeCandidateCount(day.day, idx) }} 個替代
                    </span>
                  </div>
                  <div v-if="getAlternativeCandidateCount(day.day, idx) > 0" class="slot-alternatives compact">
                    <span class="slot-alt-label">可改選</span>
                    <button
                      v-for="alt in getAlternativeCandidates(day.day, idx, 3)"
                      :key="`left-${day.day}-${idx}-${alt.candidate_id || alt.title}`"
                      type="button"
                      class="slot-alt-chip"
                      :class="{ selected: alt.selected }"
                      @click.stop="openAlternativePopover(day.day, idx, alt)"
                    >
                      <span class="slot-alt-title">{{ alt.title }}</span>
                      <span v-if="formatAlternativeMeta(alt)" class="slot-alt-meta">{{ formatAlternativeMeta(alt) }}</span>
                    </button>
                  </div>
                </div>
              </div>
              <button type="button" class="btn-enter-day" @click="selectedDay = day.day">進入 Day {{ day.day }} 討論</button>
            </div>
            <div v-if="lodgingDraftPending && !DEMO_MODE" class="lodging-action-bar">
              <button
                type="button"
                class="btn-confirm"
                :disabled="loading || discussingDay !== null || discussingGlobal"
                @click="planLodgingAfterFinalize"
              >
                行程已定稿，開始安排住宿
              </button>
            </div>
            <div
              v-if="!planResult?.skip_hotel && lodgingReady && (hotelOptionsList.length || hotelDisplay || hotelSegmentsList.length)"
              class="lodging-bottom-panel"
            >
              <div class="lodging-bottom-title">住宿安排</div>
              <template v-if="hotelSegmentsList.length > 1">
                <div class="hotel-segment-note">
                  已依行程節奏分成 {{ hotelSegmentsList.length }} 段住宿（先用推薦飯店），後續可再做細調。
                </div>
                <div
                  v-for="(seg, sidx) in hotelSegmentsList"
                  :key="'bottom-'+(seg.segment_id || sidx)"
                  class="card hotel-segment-card"
                >
                  <div class="card-title">
                    🧭 住宿段 {{ sidx + 1 }} · Day {{ seg.start_day }} - Day {{ seg.end_day }}
                  </div>
                  <div
                    v-for="(opt, oi) in segmentOptions(seg)"
                    :key="'seg-opt-'+sidx+'-'+oi"
                    :class="['segment-option-row', { selected: selectedSegmentOptionIndex(seg, sidx) === oi }]"
                    @click="() => { if (!confirmedHotel) setSegmentHotelPick(seg, sidx, oi) }"
                  >
                    <div class="segment-option-title">{{ oi + 1 }}. {{ opt.label }}</div>
                    <div class="segment-option-detail">
                      {{ opt.hotel?.name || '住宿' }} · TWD {{ opt.hotel?.price ?? '—' }}/晚
                      <span v-if="opt.hotel?.rating != null && opt.hotel?.rating !== '-'"> · ⭐ {{ opt.hotel.rating }}</span>
                    </div>
                  </div>
                  <div class="card-detail">
                    已選：{{ selectedHotelForSegment(seg, sidx)?.name || '住宿' }} · {{ seg.nights || 0 }} 晚
                  </div>
                </div>
                <button v-if="!confirmedHotel" class="btn-confirm" @click="confirmHotel">確認分段住宿</button>
                <span v-else class="confirmed-tag">✓ 已確認分段住宿</span>
              </template>
              <template v-else-if="hotelOptionsList.length > 0">
                <div
                  v-for="(opt, idx) in hotelOptionsList"
                  :key="'bottom-opt-'+idx"
                  :class="['card', 'option-card', { selected: !confirmedHotel && selectedHotelIndex === idx }]"
                  @click="() => { if (!confirmedHotel) selectedHotelIndex = idx }"
                >
                  <div class="card-title">🏨 {{ opt.hotel?.name || opt.hotel?.hotel_name }} <span v-if="opt.label" class="opt-label">{{ opt.label }}</span></div>
                  <div class="card-detail">{{ opt.hotel?.rating != null && opt.hotel?.rating !== '-' ? `⭐ ${opt.hotel.rating}` : '' }} {{ opt.hotel?.reviews != null ? ` · ${opt.hotel.reviews} 則評論` : '' }} · TWD {{ opt.hotel?.price ?? '—' }}/晚</div>
                </div>
                <button v-if="!confirmedHotel" class="btn-confirm" @click="confirmHotel">確認飯店</button>
                <span v-else class="confirmed-tag">✓ 已確認 {{ selectedHotel?.name || selectedHotel?.hotel_name }}</span>
              </template>
              <template v-else-if="hotelDisplay">
                <div class="card">
                  <div class="card-title">🏨 {{ hotelDisplay.name }}</div>
                  <div class="card-detail">{{ hotelDisplay.detail }}</div>
                  <button v-if="!confirmedHotel" class="btn-confirm" @click="confirmHotel">確認飯店</button>
                  <span v-else class="confirmed-tag">✓ 已確認</span>
                </div>
              </template>
            </div>
            <div class="finish-actions">
              <button class="btn-confirm btn-finish" @click="confirmAllAndFinish">完成規劃</button>
              <button
                v-if="planResult?.itinerary?.length"
                type="button"
                class="btn-secondary"
                :disabled="loading"
                @click="downloadGuidelinePdf"
              >
                產生旅遊指南 PDF
              </button>
            </div>
            <div v-if="followupStatusMessages.length" class="followup-status-panel">
              <div class="followup-status-title">處理狀態</div>
              <div
                v-for="(m, i) in followupStatusMessages"
                :key="'fsm'+i"
                class="followup-status-item"
              >
                {{ m }}
              </div>
            </div>
          </div>
        </div>
      </div>

      <TripSettingsPanel
        v-model:settings-open="settingsOpen"
        v-model:trip-scope="tripScope"
        v-model:accommodation-mode="accommodationMode"
        v-model:force-skip-flight="forceSkipFlight"
        v-model:transport-pref="transportPref"
        v-model:pace="pace"
        v-model:dietary-notes="dietaryNotes"
        v-model:with-kids="withKids"
        v-model:with-seniors="withSeniors"
        v-model:group-trip-enabled="groupTripEnabled"
        :visible="step === 0"
        @toggle="toggleTripSettings"
      />

      <ChatInputBar
        v-model:user-input="userInput"
        v-model:voice-auto-plan-after-stop="voiceAutoPlanAfterStop"
        :step="step"
        :loading="loading"
        :discussing-day="discussingDay"
        :discussing-global="discussingGlobal || tripAdjusting"
        :voice-listening="voiceListening"
        :voice-route="voiceRoute"
        :voice-status="voiceStatus"
        :placeholder="mainInputPlaceholder"
        @toggle-voice="toggleVoiceInput"
        @submit="submitMainInput"
      />
    </div>

    <!-- 右側：三區塊工作台 -->
    <div class="itinerary-section">
      <h2>旅遊工作台</h2>
      <div v-if="step >= 5 && planResult" class="plan-complete-banner">
        ✓ 規劃已完成。左側對話區已送出確認訊息；若要重新規劃請重新整理頁面。
      </div>
      <div v-if="loading" class="loading-state">正在規劃中...</div>
      <template v-else-if="planResult">
        <div class="workspace-overview">
          <div v-if="planResult.date_range" class="summary-row">日期：{{ planResult.date_range }}</div>
          <div v-if="summaryTotalCost != null" class="summary-row total">
            預估總費用 TWD {{ summaryTotalCost.toLocaleString() }}
          </div>
          <div v-if="planResult.cost_breakdown" class="summary-row small">{{ planResult.cost_breakdown }}</div>
          <div v-if="planResult.lodging_summary" class="summary-row small">{{ planResult.lodging_summary }}</div>
        </div>

        <!-- AI修改：多人共編分享房間。旅伴投票/新增候選後，再由 AI 產生群體修訂提案。 -->
        <CollaborationPanel
          v-if="groupTripEnabled && planResult.itinerary?.length"
          :room="collabRoom"
          :participant="collabParticipant"
          :share-url="collabShareUrl"
          :loading="collabLoading"
          :polling="collabPolling"
          :syncing-plan="pushingSharedPlan || pushingSharedParking"
          :error="collabError"
          :can-create="!!planResult.itinerary?.length"
          @create-room="handleCreateCollabRoom"
          @join-room="handleJoinCollabRoom"
          @vote="handleCollabVote"
          @add-candidate="handleCollabCandidate"
          @add-feedback="handleCollabFeedback"
          @request-group-revision="handleGroupRevisionRequest"
        />

        <!-- AI修改：顯示尚未套用的 AI 修訂提案，使用者確認後才更新正式行程 -->
        <RevisionPanel
          v-if="showTopRevisionPanel"
          :revision="proposedRevision"
          :selected-days="selectedRevisionDays"
          @apply-all="handleApplyAllRevision"
          @apply-selected="handleApplySelectedRevisionDays"
          @discard="handleDiscardRevision"
          @toggle-day="toggleRevisionDay"
          @revision-activity-drag-start="startRevisionActivityDrag"
        />

        <!-- AI修改：手動拖拉暫存區。可把正式行程、AI 建議或候選地點先放在這裡。 -->
        <ParkingWorkspacePanel
          v-if="planResult.itinerary?.length"
          :open="workspacePanels.parking"
          :status="parkingPanelStatus"
          :items="parkingLot"
          :dragging="!!draggingItem"
          :resolving="parkingResolving"
          @toggle="toggleWorkspacePanel('parking')"
          @drag-start="startParkingDrag"
          @drop-to-parking="dropToParking"
          @remove="removeParking"
          @clear="clearParkingLot"
          @manual-add="handleManualParkingAdd"
          @recommend-day="handleRecommendParkingDay"
        />
        <div v-if="lastDragMessage || dirtyDayList.length" class="drag-status">
          <span v-if="lastDragMessage">{{ lastDragMessage }}</span>
          <span v-if="dirtyDayList.length">已手動調整 Day {{ dirtyDayList.join('、') }}，可請 AI 檢查時間與動線。</span>
        </div>

        <FlightWorkspacePanel
          v-model:selected-flight-index="selectedFlightIndex"
          :open="workspacePanels.flight"
          :status="flightPanelStatus"
          :skip-flight="!!planResult.skip_flight"
          :flight-options="flightOptionsList"
          :flight-display="flightDisplay"
          :return-flight-options="returnFlightOptionsList"
          :return-flight-display="returnFlightDisplay"
          :selected-flight="selectedFlight"
          :selected-return-flight="selectedReturnFlight"
          :confirmed-flight="confirmedFlight"
          @toggle="toggleWorkspacePanel('flight')"
          @confirm="confirmFlight"
        />

        <section class="workspace-panel">
          <button type="button" class="workspace-panel-head" @click="toggleWorkspacePanel('itinerary')">
            <span class="panel-caret">{{ workspacePanels.itinerary ? '▼' : '▶' }}</span>
            <span class="panel-title">行程</span>
            <span class="panel-status">{{ itineraryPanelStatus }}</span>
          </button>
          <div v-show="workspacePanels.itinerary" class="workspace-panel-body">
            <div v-if="planResult.itinerary?.length" class="day-list">
              <!-- 已點進某日：只顯示該日，每條行程可勾選保留/刪除 -->
              <template v-if="selectedDay !== null">
                <div class="day-detail-toolbar">
                  <button type="button" class="btn-back" @click="selectedDay = null">← 返回行程總覽</button>
                </div>
                <div
                  v-for="d in planResult.itinerary.filter(x => x.day === selectedDay)"
                  :key="d.day"
                  class="day-compare-row"
                  :class="{ 'has-suggestion': !!selectedDayRevisionPatch }"
                >
                  <div class="day-compare-col">
                    <p class="day-hint">左側是目前正式行程；可拖拉排序、插入 AI 建議，或在指定位置請 AI 重新提案。</p>
                    <DraggableActivityList
                      :day="Number(d.day)"
                      :title="d.title"
                      :activities="getDayActivities(d.day)"
                      detail
                      :dirty="!!dirtyDays[d.day]"
                      :get-route-pill="getRoutePillForActivity"
                      :get-alternative-count="getAlternativeCandidateCount"
                      :get-alternatives="getAlternativeCandidates"
                      :format-alternative-meta="formatAlternativeMeta"
                      @drag-start="startPlanActivityDrag"
                      @drop-on-day="dropOnDay"
                      @drop-replace="(day, idx) => dropOnDay(day, idx, { mode: 'replace' })"
                      @move-to-parking="movePlanActivityToParking"
                      @toggle-kept="toggleActivityKept"
                      @open-activity="openActivityPopover"
                      @open-alternative="openAlternativePopover"
                      @candidate-drag-start="startCandidateDrag"
                      @request-revalidate="handleRequestRevalidate"
                      @request-ai-at-slot="handleRequestAiAtSlot"
                    />
                    <div v-if="getLastAiReplyForDay(d.day)" class="day-ai-suggestion">
                      AI 建議：{{ getLastAiReplyForDay(d.day) }}
                    </div>
                  </div>

                  <div v-if="selectedDayRevisionPatch" class="day-compare-col suggestion-col">
                    <p class="day-hint">右側是 AI 新建議。可以整天套用，也可以只把需要的活動拖到左側正式行程。</p>
                    <RevisionDaySuggestionCard
                      :patch="selectedDayRevisionPatch"
                      compact
                      :selected="!!selectedRevisionDays[selectedDayRevisionPatch.day]"
                      @toggle-day="toggleRevisionDay"
                      @revision-activity-drag-start="startRevisionActivityDrag"
                    />
                    <div class="inline-revision-actions">
                      <button type="button" class="btn-confirm" @click="handleApplySelectedRevisionDays">套用勾選天數</button>
                      <button type="button" class="btn-secondary" @click="handleApplyAllRevision">全部套用</button>
                      <button type="button" class="btn-secondary" @click="handleDiscardRevision">保留原方案</button>
                    </div>
                  </div>
                </div>
              </template>
              <!-- 總覽：每日一張卡片，點擊進入該日 -->
              <template v-else>
                <DraggableActivityList
                  v-for="d in planResult.itinerary"
                  :key="d.day"
                  :day="Number(d.day)"
                  :title="d.title"
                  :activities="getDayActivities(d.day)"
                  :dirty="!!dirtyDays[d.day]"
                  :get-route-pill="getRoutePillForActivity"
                  :get-alternative-count="getAlternativeCandidateCount"
                  :get-alternatives="getAlternativeCandidates"
                  :format-alternative-meta="formatAlternativeMeta"
                  @drag-start="startPlanActivityDrag"
                  @drop-on-day="dropOnDay"
                  @drop-replace="(day, idx) => dropOnDay(day, idx, { mode: 'replace' })"
                  @move-to-parking="movePlanActivityToParking"
                  @open-activity="openActivityPopover"
                  @open-alternative="openAlternativePopover"
                  @candidate-drag-start="startCandidateDrag"
                  @request-revalidate="handleRequestRevalidate"
                  @request-ai-at-slot="handleRequestAiAtSlot"
                  @enter-day="selectedDay = $event"
                >
                  <div v-if="getLastAiReplyForDay(d.day)" class="day-ai-suggestion">
                    AI 建議：{{ getLastAiReplyForDay(d.day) }}
                  </div>
                </DraggableActivityList>
              </template>
            </div>
            <div v-else class="panel-empty">尚未產生每日行程。</div>
          </div>
        </section>

        <section class="workspace-panel">
          <button type="button" class="workspace-panel-head" @click="toggleWorkspacePanel('lodging')">
            <span class="panel-caret">{{ workspacePanels.lodging ? '▼' : '▶' }}</span>
            <span class="panel-title">住宿</span>
            <span class="panel-status">{{ lodgingPanelStatus }}</span>
          </button>
          <div v-show="workspacePanels.lodging" class="workspace-panel-body">
            <div v-if="planResult.skip_hotel" class="panel-empty">這次規劃已選擇自理住宿。</div>
            <div v-else-if="lodgingDraftPending" class="panel-empty panel-empty-action">
              <span>目前先保留行程草案；等行程定稿後再安排住宿。</span>
              <button
                v-if="!DEMO_MODE"
                type="button"
                class="btn-confirm panel-action"
                :disabled="loading || discussingDay !== null || discussingGlobal"
                @click="planLodgingAfterFinalize"
              >
                行程已定稿，開始安排住宿
              </button>
            </div>
            <template v-else-if="hotelSegmentsList.length > 1">
              <div class="hotel-segment-note">目前分成 {{ hotelSegmentsList.length }} 段住宿。下一階段會在這裡加入新增、刪除與手動填入。</div>
              <div
                v-for="(seg, sidx) in hotelSegmentsList"
                :key="'side-seg-'+(seg.segment_id || sidx)"
                class="panel-option lodging-segment-option"
              >
                <div class="panel-option-title">住宿段 {{ sidx + 1 }} · Day {{ seg.start_day }} - Day {{ seg.end_day }}</div>
                <div class="panel-option-detail">
                  {{ selectedHotelForSegment(seg, sidx)?.name || seg.hotel?.name || '住宿' }}
                  <span> · {{ seg.nights || 0 }} 晚</span>
                  <span> · TWD {{ selectedHotelForSegment(seg, sidx)?.price ?? seg.hotel?.price ?? '—' }}/晚</span>
                </div>
                <div
                  v-for="(opt, oi) in segmentOptions(seg)"
                  :key="'side-seg-opt-'+sidx+'-'+oi"
                  :class="['segment-option-row', { selected: selectedSegmentOptionIndex(seg, sidx) === oi }]"
                  @click="() => { if (!confirmedHotel) setSegmentHotelPick(seg, sidx, oi) }"
                >
                  <div class="segment-option-title">{{ opt.label || `選項 ${oi + 1}` }}</div>
                  <div class="segment-option-detail">
                    {{ opt.hotel?.name || '住宿' }} · TWD {{ opt.hotel?.price ?? '—' }}/晚
                    <span v-if="opt.hotel?.rating != null && opt.hotel?.rating !== '-'"> · ⭐ {{ opt.hotel.rating }}</span>
                  </div>
                </div>
              </div>
              <button v-if="!confirmedHotel" class="btn-confirm panel-action" @click="confirmHotel">確認分段住宿</button>
              <span v-else class="confirmed-tag">✓ 已確認分段住宿</span>
            </template>
            <template v-else-if="hotelOptionsList.length">
              <div
                v-for="(opt, idx) in hotelOptionsList"
                :key="'side-hotel-'+idx"
                :class="['panel-option', { selected: selectedHotelIndex === idx }]"
                @click="() => { if (!confirmedHotel) selectedHotelIndex = idx }"
              >
                <div class="panel-option-title">
                  {{ opt.hotel?.name || opt.hotel?.hotel_name || '飯店' }}
                  <span v-if="opt.label" class="opt-label">{{ opt.label }}</span>
                </div>
                <div class="panel-option-detail">
                  <span v-if="opt.hotel?.rating != null && opt.hotel?.rating !== '-'">⭐ {{ opt.hotel.rating }} · </span>
                  <span v-if="opt.hotel?.reviews != null">{{ opt.hotel.reviews }} 則評論 · </span>
                  <span>TWD {{ opt.hotel?.price ?? '—' }}/晚</span>
                </div>
                <BookingLinks :urls="opt.hotel?.booking_urls" />
              </div>
              <button v-if="!confirmedHotel" class="btn-confirm panel-action" @click="confirmHotel">確認住宿</button>
              <span v-else class="confirmed-tag">✓ 已確認 {{ selectedHotel?.name || selectedHotel?.hotel_name || '住宿' }}</span>
            </template>
            <template v-else-if="hotelDisplay">
              <div class="panel-option selected">
                <div class="panel-option-title">{{ hotelDisplay.name }}</div>
                <div class="panel-option-detail">{{ hotelDisplay.detail }}</div>
              </div>
              <button v-if="!confirmedHotel" class="btn-confirm panel-action" @click="confirmHotel">確認住宿</button>
              <span v-else class="confirmed-tag">✓ 已確認</span>
            </template>
            <div v-else class="panel-empty">尚未取得住宿選項。</div>
          </div>
        </section>
      </template>
      <template v-else-if="groupTripEnabled && collabRoom">
        <CollaborationPanel
          :room="collabRoom"
          :participant="collabParticipant"
          :share-url="collabShareUrl"
          :loading="collabLoading"
          :polling="collabPolling"
          :syncing-plan="pushingSharedPlan || pushingSharedParking"
          :error="collabError"
          :can-create="false"
          @create-room="handleCreateCollabRoom"
          @join-room="handleJoinCollabRoom"
          @vote="handleCollabVote"
          @add-candidate="handleCollabCandidate"
          @add-feedback="handleCollabFeedback"
          @request-group-revision="handleGroupRevisionRequest"
        />
      </template>
      <div v-else class="empty-state">輸入左側需求並送出，將在此顯示規劃結果。</div>
    </div>

    <PoiPopover
      v-if="poiPopover"
      :popover="poiPopover"
      @close="closePoiPopover"
      @image-error="onPopoverImageError"
      @open-alternative="openAlternativePopover"
      @apply-alternative="applyPopoverAlternative"
    />
  </div>
</template>

<style scoped src="./styles/app.css"></style>
