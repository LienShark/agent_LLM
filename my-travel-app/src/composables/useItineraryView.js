import { ref } from 'vue'
import {
  compactText,
  ensureDayActivities,
  formatAlternativeMeta,
  formatRouteLeg,
  formatRoutePill,
  looksLikeTemplateDescription,
  resolveActivityImageUrl,
  syncDayContentFromActivities,
} from '../utils/itineraryHelpers'

export function useItineraryView({ planResult, markDirty }) {
  const poiPopover = ref(null)

  function normalizeItineraryActivities(plan) {
    if (!plan?.itinerary?.length) return
    plan.itinerary.forEach(ensureDayActivities)
  }

  function getDayActivities(dayNum) {
    const dayObj = planResult.value?.itinerary?.find(d => d.day === dayNum)
    if (!dayObj) return []
    ensureDayActivities(dayObj)
    return dayObj.activities || []
  }

  function getTimetableForDay(dayNum) {
    const n = Number(dayNum)
    const fromResponse = planResult.value?.timetables?.find(t => Number(t.day) === n)
    if (fromResponse) return fromResponse
    const dayObj = planResult.value?.itinerary?.find(d => Number(d.day) === n)
    return dayObj?.timetable || null
  }

  function getTimetableActivity(dayNum, activityIndex) {
    const tt = getTimetableForDay(dayNum)
    const rows = Array.isArray(tt?.activities) ? tt.activities : []
    return rows[activityIndex] || null
  }

  function getActivityAlternatives(dayNum, activityIndex) {
    const act = getTimetableActivity(dayNum, activityIndex)
    const rows = Array.isArray(act?.alternatives) ? act.alternatives : []
    return rows.filter(a => a?.title)
  }

  function getAlternativeCandidates(dayNum, activityIndex, limit = 3) {
    const rows = getActivityAlternatives(dayNum, activityIndex)
    if (!rows.length) return []
    const notSelected = rows.filter(a => !a.selected)
    const candidates = notSelected.length ? notSelected : rows.slice(1)
    return candidates.slice(0, limit)
  }

  function getAlternativeCandidateCount(dayNum, activityIndex) {
    const rows = getActivityAlternatives(dayNum, activityIndex)
    if (!rows.length) return 0
    const notSelected = rows.filter(a => !a.selected)
    return notSelected.length ? notSelected.length : Math.max(0, rows.length - 1)
  }

  function getActivityReason(dayNum, activityIndex) {
    const act = getTimetableActivity(dayNum, activityIndex)
    if (!act) return ''
    const r = act.rationale
    if (r) {
      return [r.intro, r.why_recommended, r.review_reason].filter(Boolean).join('；')
    }
    const parts = []
    if (act.reason) parts.push(act.reason)
    if (act.user_intent && !parts.some(p => String(p).includes(act.user_intent))) {
      parts.push(`對應需求：${act.user_intent}`)
    }
    if (act.review_summary) parts.push(act.review_summary)
    return parts.filter(Boolean).join('；')
  }

  function getActivityRationale(dayNum, activityIndex) {
    const act = getTimetableActivity(dayNum, activityIndex)
    return act?.rationale || null
  }

  function getActivityRouteLeg(dayNum, activityIndex) {
    const act = getTimetableActivity(dayNum, activityIndex)
    return act?.next_route_leg || null
  }

  function getRoutePillForActivity(dayNum, activityIndex) {
    return formatRoutePill(getActivityRouteLeg(dayNum, activityIndex))
  }

  function onPopoverImageError() {
    if (poiPopover.value) poiPopover.value.imageUrl = ''
  }

  function openActivityPopover(dayNum, activityIndex) {
    const dayObj = planResult.value?.itinerary?.find(d => Number(d.day) === Number(dayNum))
    const activityText = getDayActivities(dayNum)[activityIndex]?.text || ''
    const act = getTimetableActivity(dayNum, activityIndex) || {}
    const rationale = act.rationale || {}
    const routeLeg = act.next_route_leg || null
    const title = act.title || compactText(activityText.replace(/^\d{1,2}:\d{2}\s*[-–—]\s*\d{1,2}:\d{2}\s*/, ''), 80) || '行程'
    const reviewText = act.review_summary || rationale.review_reason || ''
    const vibe = Array.isArray(rationale.vibe) ? rationale.vibe.filter(Boolean).slice(0, 3) : []
    const meta = [
      act.start && act.end ? `${act.start}-${act.end}` : '',
      reviewText,
      act.address || '',
    ].filter(Boolean)

    poiPopover.value = {
      kind: 'activity',
      kicker: dayObj ? `Day ${dayObj.day} · ${dayObj.title || '行程'}` : '行程介紹',
      title,
      subtitle: compactText(activityText, 120),
      highlight: compactText(rationale.highlight || '', 40),
      vibe,
      imageUrl: resolveActivityImageUrl(act, rationale),
      intro: compactText(
        rationale.intro
          || (!looksLikeTemplateDescription(act.description, title) ? act.description : '')
          || getActivityReason(dayNum, activityIndex)
          || '這個時段已排入行程，可以查看安排理由與替代選項。',
        320,
      ),
      why: compactText(rationale.why_recommended || '', 360),
      transport: compactText(rationale.transport_reason || formatRouteLeg(routeLeg), 280),
      review: compactText(rationale.review_reason || reviewText, 260),
      alternativesSummary: compactText(rationale.alternatives_summary || '', 260),
      pros: Array.isArray(rationale.pros) ? rationale.pros.filter(Boolean).slice(0, 3) : [],
      cons: Array.isArray(rationale.cons) ? rationale.cons.filter(Boolean).slice(0, 3) : [],
      meta,
      routeLeg,
      alternatives: getAlternativeCandidates(dayNum, activityIndex, 3),
      dayNum,
      activityIndex,
    }
  }

  function openAlternativePopover(dayNum, activityIndex, alt) {
    const dayObj = planResult.value?.itinerary?.find(d => Number(d.day) === Number(dayNum))
    const currentAct = getTimetableActivity(dayNum, activityIndex) || {}
    const meta = [
      alt?.review_summary || (alt?.rating ? `Google 評分 ${alt.rating}` : ''),
      alt?.address || '',
    ].filter(Boolean)
    poiPopover.value = {
      kind: 'alternative',
      kicker: dayObj ? `Day ${dayObj.day} · 可替換 ${currentAct.title || '此時段'}` : '替代方案',
      title: alt?.title || '替代方案',
      subtitle: '這個候選可以取代目前排入的地點。',
      highlight: '',
      vibe: [],
      imageUrl: String(alt?.thumbnail || '').startsWith('http') ? alt.thumbnail : '',
      intro: compactText(
        (alt?.description && !looksLikeTemplateDescription(alt.description, alt?.title))
          ? alt.description
          : `${alt?.title || '這個地點'} 是同類型候選，可作為不喜歡原安排時的替代選項。`,
        260,
      ),
      why: compactText(alt?.why_recommended || '', 260),
      transport: '',
      review: compactText(alt?.review_summary || '', 220),
      alternativesSummary: '',
      pros: Array.isArray(alt?.pros) ? alt.pros.filter(Boolean).slice(0, 3) : [],
      cons: Array.isArray(alt?.cons) ? alt.cons.filter(Boolean).slice(0, 3) : [],
      meta,
      routeLeg: null,
      alternatives: [],
      dayNum,
      activityIndex,
      alt,
      canSelect: Boolean(alt?.title),
    }
  }

  function closePoiPopover() {
    poiPopover.value = null
  }

  function applyPopoverAlternative() {
    const p = poiPopover.value
    if (!p?.canSelect || !p.alt) return
    selectActivityAlternative(p.dayNum, p.activityIndex, p.alt)
    closePoiPopover()
  }

  function selectActivityAlternative(dayNum, activityIndex, alt) {
    if (!alt?.title) return
    const dayObj = planResult.value?.itinerary?.find(d => Number(d.day) === Number(dayNum))
    if (!dayObj) return
    ensureDayActivities(dayObj)
    const tt = getTimetableForDay(dayNum)
    const ttAct = getTimetableActivity(dayNum, activityIndex)
    const start = ttAct?.start || ''
    const end = ttAct?.end || ''
    const prefix = start && end ? `${start}-${end} ` : ''
    const nextText = `${prefix}${alt.title}`
    const activities = [...dayObj.activities]
    if (!activities[activityIndex]) return
    activities[activityIndex] = { ...activities[activityIndex], text: nextText, kept: true }
    dayObj.activities = activities
    syncDayContentFromActivities(dayObj)

    if (ttAct) {
      ttAct.title = alt.title
      ttAct.candidate_id = alt.candidate_id || ttAct.candidate_id
      ttAct.alternatives = (ttAct.alternatives || []).map(a => ({
        ...a,
        selected: a.candidate_id === alt.candidate_id || a.title === alt.title,
      }))
    }
    if (tt && !planResult.value?.timetables?.some(t => t === tt)) {
      dayObj.timetable = tt
    }
    planResult.value = { ...planResult.value }
    markDirty(dayNum)
  }

  function toggleActivityKept(dayNum, index) {
    const dayObj = planResult.value?.itinerary?.find(d => d.day === dayNum)
    if (!dayObj) return
    ensureDayActivities(dayObj)
    const activities = [...dayObj.activities]
    if (index < 0 || index >= activities.length) return
    activities[index] = { ...activities[index], kept: !activities[index].kept }
    dayObj.activities = activities
    syncDayContentFromActivities(dayObj)
    planResult.value = { ...planResult.value }
    markDirty(dayNum)
  }

  function getDayDisplayContent(dayObj) {
    if (!dayObj) return ''
    ensureDayActivities(dayObj)
    const activities = dayObj.activities || []
    return activities.filter(a => a.kept).map(a => a.text).join('\n')
  }

  return {
    poiPopover,
    normalizeItineraryActivities,
    getDayActivities,
    getTimetableForDay,
    getTimetableActivity,
    getActivityAlternatives,
    getAlternativeCandidates,
    getAlternativeCandidateCount,
    getActivityReason,
    getActivityRationale,
    getActivityRouteLeg,
    getRoutePillForActivity,
    formatAlternativeMeta,
    formatRoutePill,
    onPopoverImageError,
    openActivityPopover,
    openAlternativePopover,
    closePoiPopover,
    applyPopoverAlternative,
    selectActivityAlternative,
    toggleActivityKept,
    getDayDisplayContent,
  }
}
