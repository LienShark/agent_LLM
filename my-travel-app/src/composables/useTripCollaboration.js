import { computed, ref } from 'vue'

const LS_ROOM = 'travel_agent_collab_room_id'
const LS_PARTICIPANT = 'travel_agent_collab_participant'
const LS_PASSWORD = 'travel_agent_collab_room_password'

function compactPlanTitle(plan, fallback = '共同旅遊規劃') {
  const date = plan?.date_range ? `${plan.date_range} ` : ''
  const count = plan?.itinerary?.length ? `${plan.itinerary.length} 天` : ''
  return `${date}${count}`.trim() || fallback
}

async function readJsonResponse(res) {
  const data = await res.json().catch(() => ({}))
  if (!res.ok) throw new Error(data?.detail || data?.message || '協作 API 呼叫失敗')
  return data
}

export function useTripCollaboration({ API_URL }) {
  const collabRoom = ref(null)
  const collabParticipant = ref(null)
  const collabRoomPassword = ref('')
  const collabLoading = ref(false)
  const collabError = ref('')
  const collabPolling = ref(false)
  let pollTimer = null

  const collabShareUrl = computed(() => {
    if (!collabRoom.value?.room_id || typeof window === 'undefined') return ''
    const base = import.meta.env.VITE_PUBLIC_SHARE_BASE_URL || window.location.href
    const url = new URL(base)
    url.searchParams.set('room', collabRoom.value.room_id)
    return url.toString()
  })

  const hasCollabRoom = computed(() => !!collabRoom.value?.room_id)
  const canCollaborate = computed(() => !!collabRoom.value?.room_id && !!collabParticipant.value?.participant_id)

  function persistCollabState() {
    if (typeof localStorage === 'undefined') return
    try {
      if (collabRoom.value?.room_id) localStorage.setItem(LS_ROOM, collabRoom.value.room_id)
      if (collabParticipant.value) {
        localStorage.setItem(LS_PARTICIPANT, JSON.stringify(collabParticipant.value))
      }
      if (collabRoomPassword.value) localStorage.setItem(LS_PASSWORD, collabRoomPassword.value)
    } catch (_) {}
  }

  function clearCollabError() {
    collabError.value = ''
  }

  function getRoomIdFromUrl() {
    if (typeof window === 'undefined') return ''
    return new URLSearchParams(window.location.search).get('room') || ''
  }

  function loadStoredAccess() {
    let participant = null
    let password = ''
    let roomId = ''
    if (typeof localStorage === 'undefined') return { participant, password, roomId }
    try {
      const raw = localStorage.getItem(LS_PARTICIPANT)
      participant = raw ? JSON.parse(raw) : null
    } catch (_) {}
    try {
      roomId = localStorage.getItem(LS_ROOM) || ''
    } catch (_) {}
    try {
      password = localStorage.getItem(LS_PASSWORD) || ''
    } catch (_) {}
    return { participant, password, roomId }
  }

  async function loadRoom(roomId, passwordOverride = '', options = {}) {
    const id = String(roomId || '').trim()
    if (!id) return null
    const silent = !!options.silent
    if (!silent) collabLoading.value = true
    collabError.value = ''
    try {
      const stored = loadStoredAccess()
      const accessPassword = passwordOverride || collabRoomPassword.value || stored.password || ''
      const participantId = collabParticipant.value?.participant_id || stored.participant?.participant_id
      const params = new URLSearchParams()
      if (accessPassword) params.set('password', accessPassword)
      if (participantId) params.set('participant_id', participantId)
      const qs = params.toString() ? `?${params.toString()}` : ''
      const res = await fetch(`${API_URL}/api/collab/rooms/${encodeURIComponent(id)}${qs}`)
      const data = await readJsonResponse(res)
      collabRoom.value = data
      if (accessPassword && !data.locked) collabRoomPassword.value = accessPassword
      if (stored.participant?.participant_id && data.participants?.[stored.participant.participant_id]) {
        collabParticipant.value = stored.participant
      }
      persistCollabState()
      return data
    } catch (err) {
      if (!silent) collabError.value = err.message || String(err)
      throw err
    } finally {
      if (!silent) collabLoading.value = false
    }
  }

  async function loadRoomFromUrl(options = {}) {
    const stored = loadStoredAccess()
    const urlRoomId = getRoomIdFromUrl()
    const roomId = urlRoomId || (options.allowStored ? stored.roomId : '')
    if (!roomId) return null
    return loadRoom(roomId)
  }

  async function createRoom({ currentPlan, parkingLot = [], query, ownerName, password }) {
    if (!currentPlan?.itinerary?.length) throw new Error('目前沒有可分享的行程')
    collabLoading.value = true
    collabError.value = ''
    try {
      const res = await fetch(`${API_URL}/api/collab/rooms`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          title: compactPlanTitle(currentPlan),
          query: query || '',
          current_plan: currentPlan,
          shared_parking_lot: Array.isArray(parkingLot) ? parkingLot : [],
          owner_name: ownerName || '房主',
          password: password || '',
        }),
      })
      const data = await readJsonResponse(res)
      collabRoom.value = data
      collabRoomPassword.value = password || ''
      persistCollabState()
      return data
    } catch (err) {
      collabError.value = err.message || String(err)
      throw err
    } finally {
      collabLoading.value = false
    }
  }

  async function joinRoom(displayName, password = '') {
    if (!collabRoom.value?.room_id) throw new Error('請先建立或開啟分享房間')
    collabLoading.value = true
    collabError.value = ''
    try {
      const res = await fetch(`${API_URL}/api/collab/rooms/${collabRoom.value.room_id}/participants`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ display_name: displayName || '旅伴', password }),
      })
      const data = await readJsonResponse(res)
      collabRoom.value = data.room
      collabParticipant.value = data.participant
      collabRoomPassword.value = password || collabRoomPassword.value
      persistCollabState()
      return data
    } catch (err) {
      collabError.value = err.message || String(err)
      throw err
    } finally {
      collabLoading.value = false
    }
  }

  async function votePoi(poiId, voteValue, note = '') {
    if (!canCollaborate.value) throw new Error('請先加入房間再投票')
    const res = await fetch(`${API_URL}/api/collab/rooms/${collabRoom.value.room_id}/votes`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        participant_id: collabParticipant.value.participant_id,
        poi_id: poiId,
        vote_value: voteValue,
        note,
      }),
    })
    collabRoom.value = await readJsonResponse(res)
    persistCollabState()
    return collabRoom.value
  }

  async function addCandidate({ name, note, query }) {
    if (!canCollaborate.value) throw new Error('請先加入房間再新增候選')
    const res = await fetch(`${API_URL}/api/collab/rooms/${collabRoom.value.room_id}/candidates`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        participant_id: collabParticipant.value.participant_id,
        name,
        note: note || '',
        query: query || collabRoom.value.query || '',
        category: 'attraction',
      }),
    })
    collabRoom.value = await readJsonResponse(res)
    persistCollabState()
    return collabRoom.value
  }

  async function addFeedback(note) {
    if (!canCollaborate.value) throw new Error('請先加入房間再留言')
    const res = await fetch(`${API_URL}/api/collab/rooms/${collabRoom.value.room_id}/feedback`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        participant_id: collabParticipant.value.participant_id,
        note,
      }),
    })
    collabRoom.value = await readJsonResponse(res)
    persistCollabState()
    return collabRoom.value
  }

  async function refreshRoom(options = {}) {
    if (!collabRoom.value?.room_id) return null
    return loadRoom(collabRoom.value.room_id, '', options)
  }

  async function syncSharedPlan({ currentPlan, changeNote = '更新正式行程' }) {
    if (!canCollaborate.value) throw new Error('請先加入房間再同步行程')
    if (!currentPlan?.itinerary?.length) throw new Error('目前沒有可同步的正式行程')
    const res = await fetch(`${API_URL}/api/collab/rooms/${collabRoom.value.room_id}/plan`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        participant_id: collabParticipant.value.participant_id,
        current_plan: currentPlan,
        change_note: changeNote,
        base_plan_version: collabRoom.value.plan_version || null,
      }),
    })
    collabRoom.value = await readJsonResponse(res)
    persistCollabState()
    return collabRoom.value
  }

  async function syncSharedParkingLot({ parkingLot = [], changeNote = '更新暫存區' }) {
    if (!canCollaborate.value) throw new Error('請先加入房間再同步暫存區')
    const res = await fetch(`${API_URL}/api/collab/rooms/${collabRoom.value.room_id}/parking_lot`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        participant_id: collabParticipant.value.participant_id,
        shared_parking_lot: Array.isArray(parkingLot) ? parkingLot : [],
        change_note: changeNote,
        base_parking_version: collabRoom.value.parking_version || null,
      }),
    })
    collabRoom.value = await readJsonResponse(res)
    persistCollabState()
    return collabRoom.value
  }

  function stopRoomPolling() {
    if (pollTimer) window.clearInterval(pollTimer)
    pollTimer = null
    collabPolling.value = false
  }

  function startRoomPolling({ intervalMs = 3000, onRoomUpdated } = {}) {
    stopRoomPolling()
    if (!collabRoom.value?.room_id) return
    collabPolling.value = true
    pollTimer = window.setInterval(async () => {
      const oldRoom = collabRoom.value
      try {
        const nextRoom = await refreshRoom({ silent: true })
        if (!nextRoom || nextRoom.locked) return
        const oldVersion = Number(oldRoom?.plan_version || 0)
        const newVersion = Number(nextRoom?.plan_version || 0)
        const oldParkingVersion = Number(oldRoom?.parking_version || 0)
        const newParkingVersion = Number(nextRoom?.parking_version || 0)
        const planChanged = newVersion > oldVersion
        const parkingChanged = newParkingVersion > oldParkingVersion
        if ((planChanged || parkingChanged) && typeof onRoomUpdated === 'function') {
          onRoomUpdated(nextRoom, oldRoom, { planChanged, parkingChanged })
        }
      } catch (_) {
        // Polling should stay quiet; explicit actions still surface collabError.
      }
    }, intervalMs)
  }

  function participantName(participantId) {
    return collabRoom.value?.participants?.[participantId]?.display_name || '旅伴'
  }

  function buildGroupRevisionPrompt() {
    const room = collabRoom.value
    if (!room) return ''
    const summary = room.summary || {}
    const itemById = new Map((room.items || []).map((item) => [item.poi_id, item]))
    const topWanted = (summary.top_wanted || [])
      .map((x) => {
        const item = itemById.get(x.poi_id) || {}
        const day = item.day ? `Day ${item.day}` : '尚未排入'
        return `- ${x.title}（${day}，想去 ${x.counts?.want || 0}，不想去 ${x.counts?.avoid || 0}，score ${x.score}）`
      })
      .join('\n')
    const avoided = (summary.most_avoided || [])
      .map((x) => `- ${x.title}（不想去 ${x.counts?.avoid || 0}，想去 ${x.counts?.want || 0}）`)
      .join('\n')
    const candidates = (room.items || [])
      .filter((item) => item.source === 'candidate')
      .map((item) => {
        const meta = item.metadata || {}
        const by = item.added_by ? participantName(item.added_by) : '旅伴'
        return `- ${item.title}（${by} 新增${meta.address ? `，地址：${meta.address}` : ''}${meta.rating ? `，評分：${meta.rating}` : ''}${meta.note ? `，備註：${meta.note}` : ''}）`
      })
      .join('\n')
    const feedback = (room.feedback || [])
      .map((f) => `- ${participantName(f.participant_id)}：${f.note}`)
      .join('\n')

    return [
      '請根據多人共同編輯與投票結果，重新產生一份 group-aware 修訂提案。',
      `原始需求：${room.query || '未提供'}`,
      `參與人數：${summary.participant_count || 0}`,
      '',
      '高票想去景點：',
      topWanted || '- 目前沒有明確高票景點',
      '',
      '多人反對或需要降權的景點：',
      avoided || '- 目前沒有明確反對景點',
      '',
      '旅伴新增候選景點：',
      candidates || '- 目前沒有新增候選',
      '',
      '旅伴文字意見：',
      feedback || '- 目前沒有文字意見',
      '',
      '請遵守：',
      '1. 不要直接覆蓋正式行程，請回傳 proposed revision。',
      '2. 高票景點優先保留或插入；多人反對景點請降權、替換或解釋折衷。',
      '3. 新增候選若地理位置接近某天路線，請建議插入到該天合適位置。',
      '4. 若造成時間重疊，請同步調整同一天時間安排。',
      '5. 請在 change_summary 說明如何回應群體偏好。',
    ].join('\n')
  }

  return {
    collabRoom,
    collabParticipant,
    collabRoomPassword,
    collabLoading,
    collabError,
    collabPolling,
    collabShareUrl,
    hasCollabRoom,
    canCollaborate,
    clearCollabError,
    loadRoom,
    loadRoomFromUrl,
    createRoom,
    joinRoom,
    votePoi,
    addCandidate,
    addFeedback,
    refreshRoom,
    syncSharedPlan,
    syncSharedParkingLot,
    startRoomPolling,
    stopRoomPolling,
    buildGroupRevisionPrompt,
  }
}
