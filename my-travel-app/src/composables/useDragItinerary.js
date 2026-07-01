import { computed, ref } from 'vue'

// AI修改：完整拖拉編輯邏輯集中放在這裡，App.vue 只負責把 planResult 傳進來。
export function useDragItinerary({
  planResult,
  ensureDayActivities,
  syncDayContentFromActivities,
}) {
  const draggingItem = ref(null)
  const parkingLot = ref([])
  const dirtyDays = ref({})
  const lastDragMessage = ref('')

  const dirtyDayList = computed(() =>
    Object.keys(dirtyDays.value)
      .filter((day) => dirtyDays.value[day])
      .map((day) => Number(day))
      .sort((a, b) => a - b),
  )

  function markDirty(...days) {
    const next = { ...dirtyDays.value }
    for (const day of days) {
      const n = Number(day)
      if (Number.isFinite(n) && n > 0) next[n] = true
    }
    dirtyDays.value = next
  }

  function clearDirtyDay(day) {
    const next = { ...dirtyDays.value }
    delete next[Number(day)]
    dirtyDays.value = next
  }

  function getDayObj(day) {
    return planResult.value?.itinerary?.find((d) => Number(d.day) === Number(day)) || null
  }

  function normalizeActivity(activityOrText) {
    if (typeof activityOrText === 'string') {
      return { text: activityOrText.trim(), kept: true }
    }
    if (activityOrText && typeof activityOrText === 'object') {
      return {
        ...activityOrText,
        text: String(activityOrText.text || activityOrText.title || '').trim(),
        kept: activityOrText.kept !== false,
      }
    }
    return { text: '', kept: true }
  }

  function normalizeLineAsActivity(line, extra = {}) {
    const text = String(line || '').trim()
    return {
      ...extra,
      text: text.startsWith('•') ? text : `• ${text}`,
      kept: true,
    }
  }

  function writeActivities(dayObj, activities) {
    if (!dayObj) return
    dayObj.activities = activities.map(normalizeActivity).filter((a) => a.text)
    syncDayContentFromActivities(dayObj)
    planResult.value = { ...planResult.value }
  }

  function startPlanActivityDrag(day, index, activity) {
    draggingItem.value = {
      source: 'plan',
      day: Number(day),
      index,
      activity: normalizeActivity(activity),
    }
  }

  function startRevisionActivityDrag(day, index, line, meta = {}) {
    draggingItem.value = {
      source: 'revision',
      day: Number(day),
      index,
      activity: normalizeLineAsActivity(line, {
        source: 'revision',
        revisionReason: meta.reason || '',
      }),
    }
  }

  function startCandidateDrag(day, activityIndex, alt) {
    if (!alt?.title) return
    const dayObj = getDayObj(day)
    ensureDayActivities(dayObj)
    const currentText = String(dayObj?.activities?.[activityIndex]?.text || '')
    const timePrefix = currentText.match(/^([•\s]*)?(\d{1,2}:\d{2}\s*[-–—]\s*\d{1,2}:\d{2}\s*)/)?.[0] || ''
    draggingItem.value = {
      source: 'candidate',
      day: Number(day),
      index: activityIndex,
      activity: normalizeLineAsActivity(`${timePrefix}${alt.title}`, {
        source: 'candidate',
        candidate: alt,
      }),
    }
  }

  function startParkingDrag(index, item) {
    draggingItem.value = {
      source: 'parking',
      index,
      activity: normalizeActivity(item?.activity || item),
      fromDay: item?.fromDay || null,
    }
  }

  function finishDrag(message = '') {
    draggingItem.value = null
    if (message) lastDragMessage.value = message
  }

  function insertIntoDay(day, targetIndex, activity) {
    const dayObj = getDayObj(day)
    if (!dayObj) return false
    ensureDayActivities(dayObj)
    const activities = [...(dayObj.activities || [])]
    const safeIndex = Math.max(0, Math.min(Number(targetIndex), activities.length))
    activities.splice(safeIndex, 0, normalizeActivity(activity))
    writeActivities(dayObj, activities)
    markDirty(day)
    return true
  }

  function replaceInDay(day, targetIndex, activity) {
    const dayObj = getDayObj(day)
    if (!dayObj) return false
    ensureDayActivities(dayObj)
    const activities = [...(dayObj.activities || [])]
    if (targetIndex < 0 || targetIndex >= activities.length) return false
    activities[targetIndex] = normalizeActivity(activity)
    writeActivities(dayObj, activities)
    markDirty(day)
    return true
  }

  function removePlanActivity(day, index) {
    const dayObj = getDayObj(day)
    if (!dayObj) return null
    ensureDayActivities(dayObj)
    const activities = [...(dayObj.activities || [])]
    if (index < 0 || index >= activities.length) return null
    const [removed] = activities.splice(index, 1)
    writeActivities(dayObj, activities)
    markDirty(day)
    return removed || null
  }

  function removeParkingItem(index) {
    const items = [...parkingLot.value]
    if (index < 0 || index >= items.length) return null
    const [removed] = items.splice(index, 1)
    parkingLot.value = items
    return removed || null
  }

  function dropOnDay(day, targetIndex, options = {}) {
    const item = draggingItem.value
    if (!item) return false
    const targetDay = Number(day)
    const requestedMode = options.mode || 'insert'
    // AI修改：正式行程互拖時維持「移動排序」，避免不小心覆蓋掉另一個既有活動。
    const mode = item.source === 'plan' ? 'insert' : requestedMode

    if (item.source === 'plan') {
      const activity = item.activity
      let insertIndex = Number(targetIndex)
      if (Number(item.day) === targetDay && item.index < insertIndex && mode === 'insert') {
        insertIndex -= 1
      }
      const removed = removePlanActivity(item.day, item.index)
      if (!removed) return false
      const ok = mode === 'replace'
        ? replaceInDay(targetDay, targetIndex, activity)
        : insertIntoDay(targetDay, insertIndex, activity)
      if (ok) {
        markDirty(item.day, targetDay)
        finishDrag(Number(item.day) === targetDay ? `已重新排序 Day ${targetDay}` : `已將活動從 Day ${item.day} 移到 Day ${targetDay}`)
      }
      return ok
    }

    if (item.source === 'parking') {
      const removed = removeParkingItem(item.index)
      const activity = removed?.activity || item.activity
      const ok = mode === 'replace'
        ? replaceInDay(targetDay, targetIndex, activity)
        : insertIntoDay(targetDay, targetIndex, activity)
      if (ok) finishDrag(`已從暫存區放回 Day ${targetDay}`)
      return ok
    }

    const ok = mode === 'replace'
      ? replaceInDay(targetDay, targetIndex, item.activity)
      : insertIntoDay(targetDay, targetIndex, item.activity)
    if (ok) {
      const label = item.source === 'revision' ? 'AI 建議活動' : '候選活動'
      finishDrag(`已將${label}加入 Day ${targetDay}`)
    }
    return ok
  }

  function movePlanActivityToParking(day, index) {
    const removed = removePlanActivity(day, index)
    if (!removed) return false
    parkingLot.value = [
      ...parkingLot.value,
      {
        id: `park-${Date.now()}-${Math.random().toString(16).slice(2)}`,
        fromDay: Number(day),
        activity: normalizeActivity(removed),
      },
    ]
    finishDrag(`已將 Day ${day} 的活動移到暫存區`)
    return true
  }

  function addActivityToParking(activity, meta = {}) {
    const normalized = normalizeActivity(activity)
    if (!normalized.text) return false
    parkingLot.value = [
      ...parkingLot.value,
      {
        id: `park-${Date.now()}-${Math.random().toString(16).slice(2)}`,
        fromDay: meta.fromDay || null,
        activity: normalized,
      },
    ]
    finishDrag(meta.message || '已將手動景點加入暫存區')
    return true
  }

  function dropToParking() {
    const item = draggingItem.value
    if (!item) return false

    if (item.source === 'plan') {
      const ok = movePlanActivityToParking(item.day, item.index)
      if (ok) draggingItem.value = null
      return ok
    }

    if (item.source === 'parking') {
      finishDrag('')
      return false
    }

    parkingLot.value = [
      ...parkingLot.value,
      {
        id: `park-${Date.now()}-${Math.random().toString(16).slice(2)}`,
        fromDay: item.day || null,
        activity: normalizeActivity(item.activity),
      },
    ]
    finishDrag('已將活動加入暫存區')
    return true
  }

  function removeParking(index) {
    const removed = removeParkingItem(index)
    if (removed) lastDragMessage.value = '已從暫存區移除活動'
  }

  function clearParkingLot() {
    parkingLot.value = []
    lastDragMessage.value = '已清空暫存區'
  }

  return {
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
  }
}
