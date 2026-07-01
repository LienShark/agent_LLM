import { computed, nextTick, ref, watch } from 'vue'

const LS_CONV = 'travel_agent_conversations_v1'
const LS_LAST_CONV = 'travel_agent_last_conversation_id'

function cloneJson(value) {
  return JSON.parse(JSON.stringify(value))
}

export function useConversationHistory({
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
}) {
  const conversations = ref([])
  const activeConversationId = ref(null)
  let persistTimer = null
  let persistSuppressed = false

  function deriveConversationTitle(sn) {
    const clip = (s, max) =>
      String(s)
        .replace(/\s+/g, ' ')
        .trim()
        .slice(0, max ?? 48)
    // 以「這次規劃的主題」為主：使用者原始需求 > 第一則使用者訊息（不依日期區間當標題）
    if (sn?.userQuery) {
      const t = clip(sn.userQuery, 48)
      if (t) return t
    }
    const u = sn?.messages?.find((m) => m.role === 'user')
    if (u?.text) return clip(u.text, 44)
    return '旅遊規劃'
  }

  function snapshotConversationState() {
    return {
      messages: cloneJson(messages.value),
      planResult: planResult.value ? cloneJson(planResult.value) : null,
      step: step.value,
      userQuery: userQuery.value,
      confirmedFlight: confirmedFlight.value,
      confirmedHotel: confirmedHotel.value,
      selectedFlightIndex: selectedFlightIndex.value,
      selectedHotelIndex: selectedHotelIndex.value,
      segmentHotelPick: cloneJson(segmentHotelPick.value),
      dayDiscussions: cloneJson(dayDiscussions.value),
      candidatePicks: cloneJson(candidatePicks.value),
      selectedDay: selectedDay.value,
      progress: progress.value,
      errorMessage: errorMessage.value,
      globalDiscussMessages: cloneJson(globalDiscussMessages.value),
      globalKeepPick: cloneJson(globalKeepPick.value),
      companionHistory: cloneJson(companionHistory.value),
      followupStatusMessages: cloneJson(followupStatusMessages.value),
      parkingLot: cloneJson(parkingLot.value),
      dirtyDays: cloneJson(dirtyDays.value),
      lastDragMessage: lastDragMessage.value,
      groupTripEnabled: groupTripEnabled.value,
    }
  }

  function applyConversationSnapshot(sn) {
    if (!sn) return
    persistSuppressed = true
    messages.value = Array.isArray(sn.messages) ? [...sn.messages] : []
    planResult.value = sn.planResult ? cloneJson(sn.planResult) : null
    if (planResult.value) normalizeItineraryActivities(planResult.value)
    step.value = typeof sn.step === 'number' ? sn.step : 0
    userQuery.value = sn.userQuery || ''
    confirmedFlight.value = !!sn.confirmedFlight
    confirmedHotel.value = !!sn.confirmedHotel
    selectedFlightIndex.value = typeof sn.selectedFlightIndex === 'number' ? sn.selectedFlightIndex : 0
    selectedHotelIndex.value = typeof sn.selectedHotelIndex === 'number' ? sn.selectedHotelIndex : 0
    segmentHotelPick.value =
      sn.segmentHotelPick && typeof sn.segmentHotelPick === 'object' ? { ...sn.segmentHotelPick } : {}
    dayDiscussions.value = sn.dayDiscussions && typeof sn.dayDiscussions === 'object' ? { ...sn.dayDiscussions } : {}
    candidatePicks.value =
      sn.candidatePicks && typeof sn.candidatePicks === 'object' ? { ...sn.candidatePicks } : {}
    selectedDay.value = sn.selectedDay != null ? sn.selectedDay : null
    progress.value = typeof sn.progress === 'number' ? sn.progress : 0
    errorMessage.value = sn.errorMessage || ''
    globalDiscussMessages.value = Array.isArray(sn.globalDiscussMessages) ? [...sn.globalDiscussMessages] : []
    globalKeepPick.value =
      sn.globalKeepPick && typeof sn.globalKeepPick === 'object' ? { ...sn.globalKeepPick } : {}
    companionHistory.value = Array.isArray(sn.companionHistory) ? [...sn.companionHistory] : []
    followupStatusMessages.value = Array.isArray(sn.followupStatusMessages) ? [...sn.followupStatusMessages] : []
    parkingLot.value = Array.isArray(sn.parkingLot) ? cloneJson(sn.parkingLot) : []
    dirtyDays.value = sn.dirtyDays && typeof sn.dirtyDays === 'object' ? { ...sn.dirtyDays } : {}
    lastDragMessage.value = sn.lastDragMessage || ''
    groupTripEnabled.value = !!sn.groupTripEnabled
    nextTick(() => {
      persistSuppressed = false
      scrollChatToBottom()
      adjustUserInputHeight()
    })
  }

  function rememberActiveConversationId(id) {
    if (!id) return
    try {
      localStorage.setItem(LS_LAST_CONV, id)
    } catch (_) {}
  }

  function ensureActiveConversation() {
    if (!activeConversationId.value) {
      activeConversationId.value = `c-${Date.now()}`
    }
    rememberActiveConversationId(activeConversationId.value)
    return activeConversationId.value
  }

  function persistConversationSync() {
    const id = activeConversationId.value
    if (!id) return
    const state = snapshotConversationState()
    const hasContent =
      (state.messages && state.messages.length > 0) ||
      !!state.planResult ||
      (state.step != null && state.step > 0)
    if (!hasContent) return
    const title = deriveConversationTitle(state)
    const entry = { id, title, updatedAt: Date.now(), state }
    const list = [...conversations.value]
    const idx = list.findIndex((c) => c.id === id)
    if (idx >= 0) list[idx] = entry
    else list.unshift(entry)
    const trimmed = list.slice(0, 30).sort((a, b) => (b.updatedAt || 0) - (a.updatedAt || 0))
    conversations.value = trimmed
    try {
      localStorage.setItem(LS_CONV, JSON.stringify(trimmed))
      localStorage.setItem(LS_LAST_CONV, id)
    } catch (_) {}
  }

  function schedulePersistConversation() {
    if (persistSuppressed) return
    clearTimeout(persistTimer)
    persistTimer = setTimeout(() => persistConversationSync(), 1400)
  }

  function loadConversationsFromStorage() {
    try {
      const raw = localStorage.getItem(LS_CONV)
      if (raw) conversations.value = JSON.parse(raw)
    } catch (_) {
      conversations.value = []
    }
    try {
      const last = localStorage.getItem(LS_LAST_CONV)
      if (last && conversations.value.some((c) => c.id === last)) {
        activeConversationId.value = last
        const c = conversations.value.find((x) => x.id === last)
        if (c?.state) applyConversationSnapshot(c.state)
      }
    } catch (_) {}
  }

  function switchConversation(id) {
    if (!id || id === activeConversationId.value) return
    persistConversationSync()
    const c = conversations.value.find((x) => x.id === id)
    if (!c?.state) return
    activeConversationId.value = id
    rememberActiveConversationId(id)
    applyConversationSnapshot(c.state)
  }

  function onConversationSelect(ev) {
    const id = ev?.target?.value
    if (id) switchConversation(id)
  }

  function resetPlanningUi() {
    messages.value = []
    planResult.value = null
    step.value = 0
    userQuery.value = ''
    userInput.value = ''
    confirmedFlight.value = false
    confirmedHotel.value = false
    selectedFlightIndex.value = 0
    selectedHotelIndex.value = 0
    segmentHotelPick.value = {}
    dayDiscussions.value = {}
    candidatePicks.value = {}
    selectedDay.value = null
    discussingDay.value = null
    progress.value = 0
    errorMessage.value = ''
    loading.value = false
    globalDiscussMessages.value = []
    globalDiscussInput.value = ''
    globalKeepPick.value = {}
    companionHistory.value = []
    followupStatusMessages.value = []
    parkingLot.value = []
    dirtyDays.value = {}
    lastDragMessage.value = ''
    parkingResolving.value = false
    groupTripEnabled.value = false
  }

  function startNewConversation() {
    persistConversationSync()
    resetPlanningUi()
    activeConversationId.value = `c-${Date.now()}`
    rememberActiveConversationId(activeConversationId.value)
  }

  const activeConversationInList = computed(() =>
    conversations.value.some((c) => c.id === activeConversationId.value),
  )

  const conversationsSorted = computed(() =>
    [...conversations.value].sort((a, b) => (b.updatedAt || 0) - (a.updatedAt || 0)),
  )

  watch(
    [
      messages,
      planResult,
      step,
      userQuery,
      confirmedFlight,
      confirmedHotel,
      selectedFlightIndex,
      selectedHotelIndex,
      segmentHotelPick,
      dayDiscussions,
      candidatePicks,
      selectedDay,
      progress,
      errorMessage,
      globalDiscussMessages,
      globalKeepPick,
      groupTripEnabled,
    ],
    () => {
      schedulePersistConversation()
    },
    { deep: true },
  )

  return {
    conversations,
    activeConversationId,
    activeConversationInList,
    conversationsSorted,
    ensureActiveConversation,
    schedulePersistConversation,
    loadConversationsFromStorage,
    onConversationSelect,
    startNewConversation,
  }
}
