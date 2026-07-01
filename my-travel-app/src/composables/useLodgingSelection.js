import { computed } from 'vue'

export function useLodgingSelection({
  planResult,
  step,
  selectedHotelIndex,
  segmentHotelPick,
  selectedFlight,
  selectedDay,
  parkingLot,
  pushingSharedParking,
  confirmedHotel,
  demoMode = false,
  mockHotels = [],
}) {
  // 目前可選的飯店列表：API 的 hotel_options（三選一）或 Demo 的 MOCK_HOTELS
  const hotelOptionsList = computed(() => {
    if (planResult.value?.skip_hotel) return []
    if (demoMode && step.value >= 3) return mockHotels.map((h, i) => ({ label: h.label || `選項${i + 1}`, hotel: h }))
    const opts = planResult.value?.hotel_options
    if (opts?.length) return opts
    const h = planResult.value?.hotel
    if (h && h.name) return [{ label: '飯店', hotel: h }]
    return []
  })

  const hotelSegmentsList = computed(() => {
    const segs = planResult.value?.hotel_segments
    return Array.isArray(segs) ? segs : []
  })

  const isMultiHotelMode = computed(() => hotelSegmentsList.value.length > 1)
  const lodgingMode = computed(() => planResult.value?.lodging_mode || null)
  const lodgingDraftPending = computed(() => !planResult.value?.skip_hotel && lodgingMode.value === 'draft')
  const lodgingReady = computed(() => {
    if (planResult.value?.skip_hotel) return false
    if (hotelSegmentsList.value.length) return true
    if (hotelOptionsList.value.length || hotelDisplay.value) return true
    return lodgingMode.value === 'single_hotel' || lodgingMode.value === 'multi_hotel'
  })
  const lodgingPanelStatus = computed(() => {
    if (!planResult.value) return '尚未產生'
    if (planResult.value.skip_hotel) return '已略過'
    if (lodgingDraftPending.value) return '待行程定稿'
    if (confirmedHotel.value) return '已確認'
    if (hotelSegmentsList.value.length) return `${hotelSegmentsList.value.length} 段待確認`
    if (lodgingReady.value) return '待確認'
    return '尚未安排'
  })
  const itineraryPanelStatus = computed(() => {
    const count = planResult.value?.itinerary?.length || 0
    if (!count) return '尚未產生'
    if (selectedDay.value !== null) return `正在編輯 Day ${selectedDay.value}`
    return `${count} 天行程`
  })
  const parkingPanelStatus = computed(() => {
    const count = parkingLot.value.length
    if (pushingSharedParking.value) return '同步中'
    return count ? `${count} 個暫存` : '空'
  })
  const mainInputPlaceholder = computed(() =>
    step.value >= 4
      ? '繼續討論這趟行程（可直接說：改 Day4 晚餐、把 Day2 改輕鬆一點…）'
      : '或在此打字：例 2026 年 3 月東京五天、花蓮親子三天…',
  )

  function segmentKey(seg, idx) {
    return String(seg?.segment_id || `s${idx + 1}`)
  }

  function segmentOptions(seg) {
    return Array.isArray(seg?.hotel_options) ? seg.hotel_options : []
  }

  function selectedSegmentOptionIndex(seg, idx) {
    const key = segmentKey(seg, idx)
    const value = segmentHotelPick.value[key]
    if (typeof value === 'number' && value >= 0) return value
    return 0
  }

  function selectedHotelForSegment(seg, idx) {
    const opts = segmentOptions(seg)
    const i = Math.min(selectedSegmentOptionIndex(seg, idx), Math.max(0, opts.length - 1))
    return opts[i]?.hotel || seg?.hotel || null
  }

  function setSegmentHotelPick(seg, idx, optionIndex) {
    const key = segmentKey(seg, idx)
    segmentHotelPick.value = { ...segmentHotelPick.value, [key]: optionIndex }
  }

  function initSegmentHotelPickMap(segments) {
    const next = {}
    if (Array.isArray(segments)) {
      segments.forEach((seg, idx) => {
        next[segmentKey(seg, idx)] = 0
      })
    }
    segmentHotelPick.value = next
  }

  const selectedHotel = computed(() => {
    const list = hotelOptionsList.value
    if (!list.length) return null
    const idx = Math.min(selectedHotelIndex.value, list.length - 1)
    return list[idx]?.hotel ?? list[0]?.hotel
  })

  const hotelDisplay = computed(() => {
    const h = selectedHotel.value
    if (!h) return null
    return {
      name: h.name || h.hotel_name || '飯店',
      detail: [h.rating != null && h.rating !== '-' && `⭐ ${h.rating}`, h.reviews != null && `${h.reviews} 則評論`, h.price != null && `TWD ${h.price}/晚`].filter(Boolean).join(' · ')
    }
  })

  function estimateTripNights() {
    const segs = hotelSegmentsList.value
    if (Array.isArray(segs) && segs.length) {
      const nights = segs.reduce((acc, segment) => acc + Number(segment?.nights || 0), 0)
      if (nights > 0) return nights
    }
    const days = planResult.value?.itinerary?.length || 0
    return Math.max(1, days > 1 ? days - 1 : 1)
  }

  // 右側顯示的總價（選航班/飯店時依選擇即時計算）
  const summaryTotalCost = computed(() => {
    if (!planResult.value) return null
    if (lodgingDraftPending.value) return planResult.value.total_cost ?? 0
    if (hotelSegmentsList.value.length) return planResult.value.total_cost ?? 0
    if (isMultiHotelMode.value) return planResult.value.total_cost ?? 0
    if (planResult.value.skip_flight && planResult.value.skip_hotel) return planResult.value.total_cost ?? 0
    const flight = selectedFlight.value
    const hotel = selectedHotel.value || planResult.value.hotel
    const nights = estimateTripNights()
    if (planResult.value.skip_flight && hotel && hotel.price != null && !planResult.value.skip_hotel) {
      return (flight?.price ?? 0) + hotel.price * nights
    }
    if (step.value >= 2 && flight && hotel && (flight.price != null) && (hotel.price != null) && !planResult.value.skip_hotel) {
      return flight.price + hotel.price * nights
    }
    return planResult.value.total_cost
  })

  return {
    hotelOptionsList,
    hotelSegmentsList,
    isMultiHotelMode,
    lodgingMode,
    lodgingDraftPending,
    lodgingReady,
    lodgingPanelStatus,
    itineraryPanelStatus,
    parkingPanelStatus,
    mainInputPlaceholder,
    segmentKey,
    segmentOptions,
    selectedSegmentOptionIndex,
    selectedHotelForSegment,
    setSegmentHotelPick,
    initSegmentHotelPickMap,
    selectedHotel,
    hotelDisplay,
    estimateTripNights,
    summaryTotalCost,
  }
}
