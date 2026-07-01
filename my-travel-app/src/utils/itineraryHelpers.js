export function ensureDayActivities(dayObj) {
  if (!dayObj) return
  if (Array.isArray(dayObj.activities) && dayObj.activities.length) return
  const content = dayObj.content || ''
  const lines = content.split(/\n/).map((s) => s.trim()).filter(Boolean)
  dayObj.activities = lines.map((text) => ({ text, kept: true }))
}

export function syncDayContentFromActivities(dayObj) {
  if (!dayObj?.activities) return
  dayObj.content = dayObj.activities.filter((a) => a.kept).map((a) => a.text).join('\n')
}

export function formatRouteLeg(leg) {
  if (!leg) return ''
  if (!leg.ok) return leg.warning || '此段距離暫無法估算。'
  const modeLabel = {
    public: '大眾運輸估算',
    drive: '自駕估算',
    mixed: '混合交通估算',
  }[leg.mode] || '交通估算'
  return `到下一站「${leg.to}」：約 ${leg.distance_km} km，預估 ${leg.duration_min} 分鐘（${modeLabel}）`
}

export function formatAlternativeMeta(alt) {
  if (!alt) return ''
  const parts = []
  if (alt.review_summary) parts.push(alt.review_summary)
  else if (alt.rating) parts.push(`評分 ${alt.rating}`)
  if (alt.address) parts.push(alt.address)
  return parts.join(' · ')
}

export function getAlternativeDescription(alt) {
  return alt?.description || ''
}

export function compactText(value, maxLen = 220) {
  const text = String(value || '').replace(/\s+/g, ' ').trim()
  if (!text) return ''
  return text.length > maxLen ? `${text.slice(0, maxLen - 1)}…` : text
}

export function formatRoutePill(leg) {
  if (!leg) return ''
  if (!leg.ok) return leg.warning ? '距離待確認' : ''
  return `下一站 ${leg.distance_km} km / ${leg.duration_min} 分`
}

export function looksLikeTemplateDescription(text, title = '') {
  const value = String(text || '').trim()
  if (!value) return true
  const markers = [
    '可作為用餐候選',
    '值得在這個時段停下來好好逛',
    '是這次行程的候選地點',
    '適合穿插在戶外景觀',
    '是這次可考慮的滑雪',
    '目前資料顯示 Google 評分',
  ]
  if (markers.some((marker) => value.includes(marker))) return true
  if (title && value.startsWith(title) && value.includes('目前資料顯示')) return true
  return false
}

export function resolveActivityImageUrl(act, rationale) {
  const r = rationale || {}
  const candidates = [act?.thumbnail, r.image_url, act?.image_url]
  for (const url of candidates) {
    const text = String(url || '').trim()
    if (text.startsWith('http')) return text
  }
  return ''
}

export function extractTargetDayFromText(text) {
  const s = String(text || '')
  const patterns = [
    /(?:第\s*([1-9]\d*)\s*天)/i,
    /(?:day|Day|DAY)\s*([1-9]\d*)/i,
    /\bD\s*([1-9]\d*)\b/i,
  ]
  for (const p of patterns) {
    const m = s.match(p)
    if (m && m[1]) return Number(m[1])
  }
  return null
}

export function summarizeItineraryChanges(before, after) {
  const days = new Set([...Object.keys(before || {}), ...Object.keys(after || {})].map((x) => Number(x)))
  const changed = []
  for (const d of days) {
    const b = before?.[d] || { title: '', content: '' }
    const a = after?.[d] || { title: '', content: '' }
    if (b.title !== a.title || b.content !== a.content) changed.push(d)
  }
  if (!changed.length) return '這次沒有偵測到行程內容變更。'
  const arr = changed.sort((a, b) => a - b)
  return `已更新 Day ${arr.join('、Day ')}。`
}
