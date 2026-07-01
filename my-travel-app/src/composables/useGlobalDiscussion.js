import { computed } from 'vue'

export function useGlobalDiscussion({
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
  demoMode = false,
}) {
  const itineraryRowsForGlobalPick = computed(() => {
    const it = planResult.value?.itinerary
    if (!it?.length) return []
    const out = []
    for (const d of it) {
      let acts = d.activities
      if (!Array.isArray(acts) || !acts.length) {
        const lines = String(d.content || '')
          .split(/\n/)
          .map((s) => s.trim())
          .filter(Boolean)
        acts = lines.map((text) => ({ text, kept: true }))
      }
      acts.forEach((a, idx) => {
        const t = String(a.text || '').trim()
        if (!t) return
        if (t.startsWith('（') && (t.includes('大眾運輸') || t.includes('自駕'))) return
        out.push({ key: `${d.day}-${idx}`, day: d.day, text: t })
      })
    }
    return out
  })

  function setGlobalKeepPick(key, checked) {
    globalKeepPick.value = { ...globalKeepPick.value, [key]: !!checked }
  }

  async function sendGlobalDiscussion() {
    const text = String(globalDiscussInput.value || '').trim()
    if (!text || discussingGlobal.value || discussingDay.value != null || loading.value) return
    if (!planResult.value?.itinerary?.length) return
    if (demoMode) {
      globalDiscussMessages.value.push({ role: 'user', text })
      globalDiscussMessages.value.push({
        role: 'ai',
        text: 'Demo 模式未連後端，請關閉 DEMO_MODE 後使用「整體調整」。',
      })
      globalDiscussInput.value = ''
      return
    }

    const rows = itineraryRowsForGlobalPick.value
    const keepTitles = rows.filter((r) => globalKeepPick.value[r.key]).map((r) => r.text)

    globalDiscussMessages.value.push({ role: 'user', text })
    globalDiscussInput.value = ''
    discussingGlobal.value = true

    try {
      const p = planResult.value
      const res = await fetch(`${API_URL}/api/discuss_global`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          user_message: text,
          keep_titles: keepTitles,
          full_itinerary: p.itinerary.map((d) => ({
            day: d.day,
            title: d.title ?? '',
            content: getDayDisplayContent(d),
          })),
          query: userQuery.value || undefined,
          trip_scope: p.trip_scope || tripScope.value,
          need_hotel: p.skip_hotel != null ? !p.skip_hotel : accommodationMode.value === 'hotel',
          force_skip_flight: (p.trip_scope || tripScope.value) === 'international' && !!p.skip_flight,
          transport_pref: transportPref.value,
          pace: pace.value,
          dietary_notes: dietaryNotes.value,
          travel_with_kids: withKids.value,
          travel_with_seniors: withSeniors.value,
        }),
      })
      const data = await res.json()
      let aiReply = data.reply || '已處理你的整體調整需求。'
      if (data.rebalance_note) aiReply += `\n\n📌 ${data.rebalance_note}`
      globalDiscussMessages.value.push({ role: 'ai', text: aiReply })

      if (data.itinerary?.length) {
        const nextItin = data.itinerary.map((d) => ({
          day: d.day,
          title: d.title,
          content: d.content,
          leg_distances: d.leg_distances ?? null,
        }))
        planResult.value = { ...planResult.value, itinerary: nextItin }
        normalizeItineraryActivities(planResult.value)
        globalKeepPick.value = {}
      } else if (data.updated_days?.length && planResult.value?.itinerary?.length) {
        const next = [...planResult.value.itinerary]
        for (const ud of data.updated_days) {
          const idx = next.findIndex((x) => x.day === ud.day)
          if (idx === -1) continue
          const newContent = ud.content ?? next[idx].content
          const lines = newContent.split(/\n/).map((s) => s.trim()).filter(Boolean)
          next[idx] = {
            ...next[idx],
            title: ud.title || next[idx].title,
            content: newContent,
            activities: lines.map((t) => ({ text: t, kept: true })),
          }
        }
        planResult.value = { ...planResult.value, itinerary: next }
        normalizeItineraryActivities(planResult.value)
        globalKeepPick.value = {}
      }
    } catch (err) {
      globalDiscussMessages.value.push({
        role: 'ai',
        text: `整體調整連線失敗：${err.message || err}。請確認後端已啟動。`,
      })
    } finally {
      discussingGlobal.value = false
    }
  }

  return {
    itineraryRowsForGlobalPick,
    setGlobalKeepPick,
    sendGlobalDiscussion,
  }
}
