export function useDayDiscussion({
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
  demoMode = false,
}) {
  function setDayInputLine(day, line) {
    dayInput.value = { ...dayInput.value, [day]: line }
  }

  function getLatestDiscussCandidates(day) {
    const arr = dayDiscussions.value[day]
    if (!arr?.length) return []
    for (let i = arr.length - 1; i >= 0; i--) {
      const m = arr[i]
      if (m.role === 'ai' && Array.isArray(m.candidates) && m.candidates.length) return m.candidates
    }
    return []
  }

  function initCandidatePicksForDay(day, list) {
    const o = {}
    for (const c of list) {
      if (c?.id != null) o[c.id] = true
    }
    candidatePicks.value = { ...candidatePicks.value, [day]: o }
  }

  function isCandidatePicked(day, id) {
    return candidatePicks.value[day]?.[id] !== false
  }

  function setCandidatePick(day, id, on) {
    const prev = candidatePicks.value[day] || {}
    candidatePicks.value = { ...candidatePicks.value, [day]: { ...prev, [id]: on } }
  }

  async function applyCandidateMerge(day) {
    const list = getLatestDiscussCandidates(day)
    if (!list.length) return
    const chosen = list.filter((c) => isCandidatePicked(day, c.id))
    if (!chosen.length) {
      voiceStatus.value = '請至少保留一個勾選的排法'
      return
    }
    const pack = { day, chosen: chosen.map((c) => ({ id: c.id, title: c.title, lines: c.lines || [] })) }
    const apiText = `[使用者已勾選候選排法，請合併為單一最佳化的一日行程] 勾選的 id：${chosen.map((c) => c.id).join(',')}。\n候選 JSON：\n${JSON.stringify(pack, null, 2)}\n請：去重、順路與時段合理、每行仍以 • 開頭；只回傳 reply 與 updated_day（day=${day}），不要給 candidates。`
    await sendDayDiscussion(day, {
      apiText,
      displayText: '（依勾選合併並最佳化本日行程）',
    })
  }

  async function requestDayOptionCandidates(day) {
    await sendDayDiscussion(day, {
      apiText:
        '請為這一天列出 2～3 種不同風格的排法（例如較輕鬆、景點較密集、以美食或購物為主），讓我先勾選再定稿。請以 candidates 回傳，先不要直接改行程（不要給 updated_day）。',
      displayText: '（請 AI 列出多種排法供勾選）',
    })
  }

  function getLastAiReplyForDay(day) {
    const arr = dayDiscussions.value[day]
    if (!arr?.length) return ''
    for (let i = arr.length - 1; i >= 0; i--) {
      if (arr[i].role === 'ai') return arr[i].text
    }
    return ''
  }

  function applyItineraryPayload(data, day) {
    if (data.itinerary?.length) {
      const nextItin = data.itinerary.map(d => ({
        day: d.day,
        title: d.title,
        content: d.content,
        leg_distances: d.leg_distances ?? null,
      }))
      planResult.value = { ...planResult.value, itinerary: nextItin }
      normalizeItineraryActivities(planResult.value)
      return
    }

    if (data.updated_days?.length && planResult.value?.itinerary?.length) {
      const next = [...planResult.value.itinerary]
      for (const ud of data.updated_days) {
        const idx = next.findIndex((d) => d.day === ud.day)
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
      return
    }

    if (data.updated_day && planResult.value?.itinerary?.length) {
      const idx = planResult.value.itinerary.findIndex(d => d.day === data.updated_day.day)
      if (idx !== -1) {
        const next = [...planResult.value.itinerary]
        const newContent = data.updated_day.content ?? next[idx].content
        const lines = newContent.split(/\n/).map(s => s.trim()).filter(Boolean)
        next[idx] = {
          ...next[idx],
          title: data.updated_day.title || next[idx].title,
          content: newContent,
          activities: lines.map(t => ({ text: t, kept: true })),
        }
        planResult.value = { ...planResult.value, itinerary: next }
      }
    }
  }

  function hideStaleCandidates(day) {
    const arr = dayDiscussions.value[day]
    if (!arr?.length) return
    dayDiscussions.value[day] = arr.map((m) => {
      if (m.role === 'ai' && m.candidates) {
        const { candidates: _c, ...rest } = m
        return rest
      }
      return m
    })
  }

  async function regenerateFollowingDays(day, cascadeAnchor) {
    const days = planResult.value.itinerary.map(d => d.day)
    const maxDay = Math.max(...days)
    if (cascadeAnchor.day >= maxDay) return

    dayDiscussions.value[day].push({ role: 'ai', text: '正在依你剛改好的內容，重排後面幾天…' })
    try {
      const itin = planResult.value.itinerary.map(d => ({
        day: d.day,
        title: d.title,
        content: getDayDisplayContent(d),
      }))
      const p = planResult.value
      const regRes = await fetch(`${API_URL}/api/regenerate_following`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          user_query: userQuery.value || '',
          from_day: cascadeAnchor.day,
          itinerary: itin,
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
      const reg = await regRes.json()
      if (reg.status === 'success' && reg.updated_days?.length) {
        const next = [...planResult.value.itinerary]
        for (const ud of reg.updated_days) {
          const i = next.findIndex(x => x.day === ud.day)
          if (i === -1) continue
          const lns = (ud.content || '').split(/\n/).map(s => s.trim()).filter(Boolean)
          next[i] = {
            ...next[i],
            title: ud.title,
            content: ud.content,
            activities: lns.map(text => ({ text, kept: true })),
          }
        }
        planResult.value = { ...planResult.value, itinerary: next }
        dayDiscussions.value[day].push({
          role: 'ai',
          text: reg.message || '已重排後續天數（請在右側總覽查看）。',
        })
      } else if (reg.message) {
        dayDiscussions.value[day].push({ role: 'ai', text: `後續自動重排未完成：${reg.message}` })
      }
    } catch (re) {
      dayDiscussions.value[day].push({
        role: 'ai',
        text: `重排後續天數連線失敗：${re.message || re}`,
      })
    }
  }

  async function sendDayDiscussion(day, opts = {}) {
    const apiText = String(opts.apiText ?? dayInput.value[day] ?? '').trim()
    const displayText = String(opts.displayText ?? apiText).trim()
    if (!apiText) return
    if (discussingGlobal.value) return
    if (!dayDiscussions.value[day]) dayDiscussions.value[day] = []
    dayDiscussions.value[day].push({ role: 'user', text: displayText })
    dayInput.value[day] = ''
    discussingDay.value = day

    try {
      const dayData = planResult.value?.itinerary?.find(d => d.day === day)
      const contentToSend = dayData ? getDayDisplayContent(dayData) : ''
      const p = planResult.value
      const res = await fetch(`${API_URL}/api/discuss`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          day,
          day_title: dayData?.title ?? '',
          day_content: contentToSend,
          user_message: apiText,
          query: userQuery.value || undefined,
          full_itinerary: p?.itinerary?.length
            ? p.itinerary.map(d => ({
                day: d.day,
                title: d.title ?? '',
                content: getDayDisplayContent(d),
              }))
            : undefined,
          trip_scope: p?.trip_scope || tripScope.value,
          need_hotel: p?.skip_hotel != null ? !p.skip_hotel : accommodationMode.value === 'hotel',
          force_skip_flight:
            (p?.trip_scope || tripScope.value) === 'international' && !!p?.skip_flight,
          transport_pref: transportPref.value,
          pace: pace.value,
          dietary_notes: dietaryNotes.value,
          travel_with_kids: withKids.value,
          travel_with_seniors: withSeniors.value,
        }),
      })
      const data = await res.json()
      let aiReply = data.reply || '收到你的想法。'
      if (data.rebalance_note) aiReply += `\n\n📌 ${data.rebalance_note}`
      const aiEntry = { role: 'ai', text: aiReply }
      if (Array.isArray(data.candidates) && data.candidates.length) {
        aiEntry.candidates = data.candidates
        initCandidatePicksForDay(day, data.candidates)
      }
      dayDiscussions.value[day].push(aiEntry)

      applyItineraryPayload(data, day)

      if (
        (data.itinerary?.length ||
          data.updated_day ||
          (Array.isArray(data.updated_days) && data.updated_days.length)) &&
        !data.candidates?.length
      ) {
        hideStaleCandidates(day)
      }

      const cascadeAnchor =
        data.updated_day ||
        (Array.isArray(data.updated_days) && data.updated_days.length === 1 ? data.updated_days[0] : null)

      if (
        !data.itinerary?.length &&
        cascadeAfterEdit.value &&
        cascadeAnchor &&
        planResult.value?.itinerary?.length &&
        !demoMode
      ) {
        await regenerateFollowingDays(day, cascadeAnchor)
      }
    } catch (err) {
      dayDiscussions.value[day].push({ role: 'ai', text: `無法連線 AI（${err.message}），請確認後端已啟動。` })
    } finally {
      discussingDay.value = null
    }
  }

  return {
    setDayInputLine,
    getLatestDiscussCandidates,
    isCandidatePicked,
    setCandidatePick,
    applyCandidateMerge,
    requestDayOptionCandidates,
    getLastAiReplyForDay,
    sendDayDiscussion,
  }
}
