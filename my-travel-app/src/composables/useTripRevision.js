import { ref } from 'vue'

// AI修改：集中管理「AI 修訂提案」狀態與套用邏輯，避免 App.vue 繼續膨脹。
export function useTripRevision({ API_URL, normalizeItineraryActivities, getDayDisplayContent }) {
  const proposedRevision = ref(null)
  const selectedRevisionDays = ref({})
  const tripAdjusting = ref(false)

  function initSelectedDays(revision) {
    const next = {}
    for (const patch of revision?.day_patches || []) {
      if (patch?.day != null) next[patch.day] = true
    }
    selectedRevisionDays.value = next
  }

  function toggleRevisionDay(day, checked) {
    selectedRevisionDays.value = {
      ...selectedRevisionDays.value,
      [day]: !!checked,
    }
  }

  async function requestTripRevision({
    message,
    query,
    plan,
    preferences,
    history,
    scope = 'global',
    day = null,
  }) {
    tripAdjusting.value = true
    proposedRevision.value = null

    try {
      const res = await fetch(`${API_URL}/api/trip_adjust`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          message,
          query,
          current_plan: {
            ...plan,
            itinerary: (plan?.itinerary || []).map((d) => ({
              day: d.day,
              title: d.title ?? '',
              content: getDayDisplayContent(d),
              leg_distances: d.leg_distances ?? null,
            })),
          },
          preferences,
          history,
          scope,
          day,
        }),
      })

      const data = await res.json()
      proposedRevision.value = data
      initSelectedDays(data)
      return data
    } finally {
      tripAdjusting.value = false
    }
  }

  function discardRevision() {
    proposedRevision.value = null
    selectedRevisionDays.value = {}
  }

  function applyAllRevision(planResultRef) {
    if (!proposedRevision.value) return false
    if (proposedRevision.value.proposed_plan) {
      planResultRef.value = {
        ...planResultRef.value,
        ...proposedRevision.value.proposed_plan,
      }
      normalizeItineraryActivities(planResultRef.value)
      discardRevision()
      return true
    }

    const allDays = {}
    for (const patch of proposedRevision.value.day_patches || []) {
      if (patch?.day != null) allDays[patch.day] = true
    }
    selectedRevisionDays.value = allDays
    return applySelectedRevisionDays(planResultRef)
  }

  function applySelectedRevisionDays(planResultRef) {
    const patches = proposedRevision.value?.day_patches || []
    if (!patches.length || !planResultRef.value?.itinerary?.length) return false

    const selected = new Set(
      patches
        .filter((p) => selectedRevisionDays.value[p.day])
        .map((p) => Number(p.day)),
    )
    if (!selected.size) return false

    const patchByDay = new Map(
      patches
        .filter((p) => selected.has(Number(p.day)))
        .map((p) => [Number(p.day), p.after || {}]),
    )

    const nextItinerary = planResultRef.value.itinerary.map((dayObj) => {
      const patch = patchByDay.get(Number(dayObj.day))
      if (!patch) return dayObj

      const content = patch.content ?? dayObj.content
      const lines = String(content)
        .split(/\n/)
        .map((s) => s.trim())
        .filter(Boolean)

      return {
        ...dayObj,
        title: patch.title || dayObj.title,
        content,
        activities: lines.map((text) => ({ text, kept: true })),
      }
    })

    planResultRef.value = {
      ...planResultRef.value,
      itinerary: nextItinerary,
    }

    normalizeItineraryActivities(planResultRef.value)
    discardRevision()
    return true
  }

  return {
    proposedRevision,
    selectedRevisionDays,
    tripAdjusting,
    requestTripRevision,
    toggleRevisionDay,
    applyAllRevision,
    applySelectedRevisionDays,
    discardRevision,
  }
}
