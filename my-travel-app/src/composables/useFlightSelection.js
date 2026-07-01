import { computed } from 'vue'

export function useFlightSelection({
  planResult,
  step,
  selectedFlightIndex,
  tripScope,
  forceSkipFlight,
  confirmedFlight,
  API_URL,
  demoMode = false,
  mockFlights = [],
}) {
  // 目前可選的航班列表：API 回傳的 flight_options（三選一）或 Demo 的 MOCK_FLIGHTS
  const flightOptionsList = computed(() => {
    if (planResult.value?.skip_flight) return []
    if (demoMode && step.value >= 2) return mockFlights.map((f, i) => ({ label: f.label || `選項${i + 1}`, flight: f }))
    const opts = planResult.value?.flight_options
    if (opts?.length) return opts
    const f = planResult.value?.flight
    if (f && (f.price != null || f.flight_number)) return [{ label: '航班', flight: f }]
    return []
  })

  const normaliseFlightOption = (row, fallbackLabel) => {
    if (!row) return null
    if (row.flight || row.return_flight || row.return_leg) {
      return {
        label: row.label || fallbackLabel,
        reason: row.reason || '',
        flight: row.flight || row.return_flight || row.return_leg,
      }
    }
    return { label: fallbackLabel, flight: row }
  }

  // 目前選中的單一航班（供右側摘要與總價）
  const selectedFlight = computed(() => {
    const list = flightOptionsList.value
    if (!list.length) return null
    const idx = Math.min(selectedFlightIndex.value, list.length - 1)
    return list[idx]?.flight ?? list[0]?.flight
  })

  const returnFlightOptionsList = computed(() => {
    if (planResult.value?.skip_flight) return []
    const opts = planResult.value?.return_flight_options
    if (Array.isArray(opts) && opts.length) {
      return opts.map((row, i) => normaliseFlightOption(row, row?.label || `返程 ${i + 1}`)).filter(Boolean)
    }
    const nested = selectedFlight.value?.return_options
    if (Array.isArray(nested) && nested.length) {
      return nested.map((row, i) => normaliseFlightOption(row, i === 0 ? '建議返程' : `返程 ${i + 1}`)).filter(Boolean)
    }
    const direct = planResult.value?.return_flight || planResult.value?.selected_transport?.return || selectedFlight.value?.return_flight || selectedFlight.value?.return_leg
    if (direct && (direct.price != null || direct.flight_number || direct.flightNumber || direct.departure_time)) {
      return [{ label: '建議返程', flight: direct }]
    }
    return []
  })

  const selectedReturnFlight = computed(() => returnFlightOptionsList.value[0]?.flight ?? null)

  const formatFlightTitle = (flight, fallback = '航班') => {
    return flight?.flight_number || flight?.flightNumber || fallback
  }

  const formatFlightDuration = (flight) => {
    const raw = flight?.duration ?? flight?.duration_minutes
    if (raw == null || raw === '') return ''
    if (typeof raw === 'number') {
      const h = Math.floor(raw / 60)
      const m = raw % 60
      if (h > 0 && m > 0) return `${h}小時${m}分`
      if (h > 0) return `${h}小時`
      return `${m}分`
    }
    return String(raw)
  }

  const formatFlightStops = (flight) => {
    const stops = Number(flight?.stops ?? 0)
    if (!Number.isFinite(stops) || stops <= 0) return '直飛'
    return `轉機 ${stops} 次`
  }

  const formatFlightDetail = (flight, { showPrice = true } = {}) => {
    if (!flight) return ''
    const currency = flight.currency || 'TWD'
    const priceLabel = flight.price_note ? `${flight.price_note} ${currency}` : currency
    const duration = formatFlightDuration(flight)
    return [
      flight.departure_time && flight.arrival_time && `${flight.departure_time} → ${flight.arrival_time}`,
      duration && `飛行 ${duration}`,
      formatFlightStops(flight),
      showPrice && flight.price != null && `${priceLabel} ${flight.price}`,
    ].filter(Boolean).join(' · ')
  }

  const formatMoney = (value, currency = 'TWD') => {
    if (value == null || value === '') return ''
    const n = Number(value)
    if (!Number.isFinite(n)) return `${currency} ${value}`
    return `${currency} ${Math.round(n).toLocaleString('zh-TW')}`
  }

  const formatFlightPriceBreakdown = (flight) => {
    if (!flight) return ''
    const currency = flight.currency || 'TWD'
    const total = flight.price != null
      ? `來回總價 ${formatMoney(flight.price, currency)}（已包含去程與返程）`
      : ''
    const parts = [
      flight.outbound_reference_price != null && `去程單程參考價 ${formatMoney(flight.outbound_reference_price, currency)}`,
      flight.return_reference_price != null && `返程單程參考價 ${formatMoney(flight.return_reference_price, currency)}`,
    ].filter(Boolean)
    if (total || parts.length) {
      const note = parts.length
        ? '單程參考價只是查價提示，不會再加到總費用；實際來回票可能是套票價。'
        : (flight.price_breakdown_note || '')
      return [`票價拆解：${[total, ...parts].filter(Boolean).join(' · ')}`, note].filter(Boolean).join('。')
    }
    return flight.price_breakdown_note || ''
  }

  const formatReturnFlightPriceNote = (flight) => {
    if (!flight) return ''
    const currency = flight.currency || 'TWD'
    const total = flight.roundtrip_total_price != null
      ? `已包含在來回總價 ${formatMoney(flight.roundtrip_total_price, currency)}`
      : '已包含在上方來回總價'
    const ref = flight.return_reference_price != null
      ? `返程單程參考價 ${formatMoney(flight.return_reference_price, currency)}`
      : ''
    return [total, ref, '不用再加總'].filter(Boolean).join('；')
  }

  const formatFlightBaggageNote = (flight) => {
    const signal = String(flight?.checked_baggage_signal || '').toLowerCase()
    if (!signal) return ''
    if (signal === 'likely_included') return '托運行李：來源文字顯示可能已包含'
    if (signal === 'paid_or_not_included') return '托運行李：來源文字顯示可能需加購或不含'
    if (signal === 'unknown') return '托運行李：來源未提供明確資訊，請以訂票頁為準'
    return ''
  }

  const flightDisplay = computed(() => {
    const f = selectedFlight.value
    if (!f) return null
    return {
      title: formatFlightTitle(f),
      detail: formatFlightDetail(f),
    }
  })

  const returnFlightDisplay = computed(() => {
    const f = selectedReturnFlight.value
    if (!f) return null
    return {
      title: formatFlightTitle(f, '返程航班'),
      detail: formatFlightDetail(f),
    }
  })

  const shouldUseSmartFlightSearch = computed(() => {
    return tripScope.value === 'international' && !forceSkipFlight.value
  })

  const queryWantsCheckedBaggage = (query) => {
    const text = String(query || '')
    if (/不(?:需要|用|要).*托運|不用.*行李|不要.*行李/.test(text)) return false
    return /托運|托运行李|行李托運|checked\s*baggage|check[- ]?in\s*baggage/i.test(text)
  }

  const smartLegToFlight = (leg, fallback = '航班') => {
    if (!leg) return null
    return {
      airline: leg.airline || null,
      flight_number: leg.flight_number || fallback,
      departure_airport: leg.departure_airport || null,
      arrival_airport: leg.arrival_airport || null,
      departure_time: leg.departure_time || null,
      arrival_time: leg.arrival_time || null,
      duration_minutes: leg.duration_minutes ?? null,
      stops: leg.stops ?? 0,
      segments: Array.isArray(leg.segments) ? leg.segments : [],
    }
  }

  const flightSourceLabel = (source) => {
    const s = String(source || '').toLowerCase()
    if (s.includes('serpapi') || s.includes('google_flights')) return 'SerpApi / Google Flights'
    if (s.includes('amadeus')) return 'Amadeus'
    if (s.includes('duffel')) return 'Duffel'
    if (s.includes('skyscanner')) return 'Skyscanner'
    if (s.includes('kiwi') || s.includes('tequila')) return 'Kiwi / Tequila'
    return source || '機票來源'
  }

  const flightProviderSummary = (providers = []) => {
    const list = Array.isArray(providers) ? providers : []
    const priced = list.filter((p) => p?.status === 'success' && p?.cheapest?.price != null)
    const unavailable = list.filter((p) => p?.status === 'unavailable')
    const labels = priced.map((p) => flightSourceLabel(p.provider))
    return {
      pricedCount: priced.length,
      unavailableCount: unavailable.length,
      pricedLabels: labels,
      text: labels.length ? labels.join('、') : '尚無可用來源',
    }
  }

  const smartOptionToFlightOption = (option, index) => {
    const outbound = smartLegToFlight(option?.outbound, '去程航班')
    if (!outbound) return null
    const returnFlight = smartLegToFlight(option?.return_leg, '返程航班')
    if (!returnFlight) return null
    const bookingUrls = option?.booking_urls || (option?.google_flights_url ? { google_flights: option.google_flights_url } : undefined)
    const price = option?.price ?? option?.initial_roundtrip_price ?? null
    const sourceLabel = flightSourceLabel(option?.source)
    if (returnFlight && price != null) {
      returnFlight.price = null
      returnFlight.currency = option?.currency || 'TWD'
      returnFlight.roundtrip_total_price = price
      returnFlight.return_reference_price = option?.return_reference_price ?? null
      returnFlight.price_breakdown_note = option?.price_breakdown_note || ''
      returnFlight.booking_urls = bookingUrls
      returnFlight.checked_baggage_signal = option?.checked_baggage_signal || 'unknown'
      returnFlight.checked_baggage_note = option?.checked_baggage_note || ''
    }
    const flight = {
      ...outbound,
      price,
      currency: option?.currency || 'TWD',
      price_note: '來回總價',
      outbound_reference_price: option?.outbound_reference_price ?? null,
      return_reference_price: option?.return_reference_price ?? null,
      price_breakdown_note: option?.price_breakdown_note || '',
      outbound_date: option?.departure_date || null,
      return_date: option?.return_date || null,
      nights: option?.nights ?? null,
      search_source: option?.source || 'smart_flight_search',
      checked_baggage_signal: option?.checked_baggage_signal || 'unknown',
      checked_baggage_note: option?.checked_baggage_note || '',
      booking_urls: bookingUrls,
      return_flight: returnFlight,
      return_options: returnFlight ? [{ label: '搭配返程', flight: returnFlight }] : [],
    }
    const label = index === 0 ? `最低價 · ${sourceLabel}` : `${sourceLabel} · 第 ${index + 1} 筆`
    return {
      label,
      reason: option?.checked_baggage_note || '',
      flight,
    }
  }

  async function fetchSmartCheapestFlights(query) {
    const res = await fetch(`${API_URL}/api/flights/compare`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        query,
        include_checked_baggage: queryWantsCheckedBaggage(query),
        strict_checked_baggage: false,
        currency: 'TWD',
        max_results: 4,
        hydrate_return_top_n: 9,
        hydrate_leg_prices_top_n: 4,
        outbound_candidates_per_window: 5,
        max_outbound_candidates: 9,
        max_stops_per_leg: 0,
        require_return_leg: true,
        no_cache: true,
        deep_search: true,
        show_hidden: true,
      }),
    })
    const data = await res.json()
    if (!res.ok || data.status !== 'success' || !Array.isArray(data.options) || !data.options.length) {
      const msg = data.message || data.errors?.[0]?.message || '查不到可用機票'
      throw new Error(msg)
    }
    return data
  }

  function mergeSmartFlightSearchResult(planData, flightData) {
    const mapped = (flightData.options || [])
      .map((option, index) => smartOptionToFlightOption(option, index))
      .filter(Boolean)
    if (!mapped.length) return planData
    const primary = mapped[0].flight
    const primaryReturn = primary.return_flight || null
    const dateRange = primary.outbound_date && primary.return_date
      ? `${primary.outbound_date} 至 ${primary.return_date}`
      : planData.date_range
    const providerSummary = flightProviderSummary(flightData.providers || [])
    const providerText = providerSummary.pricedCount > 1
      ? `${providerSummary.pricedCount} 個可用來源（${providerSummary.text}）`
      : providerSummary.text
    return {
      ...planData,
      date_range: dateRange,
      skip_flight: false,
      flight: primary,
      outbound_flight: primary,
      return_flight: primaryReturn,
      flight_options: mapped,
      return_flight_options: [],
      selected_transport: {
        ...(planData.selected_transport || {}),
        mode: 'flight',
        outbound: primary,
        return: primaryReturn,
        summary: `使用 /api/flights/compare，由 ${providerText} 回傳的最低價來回航班。`,
        warnings: flightData.warnings || [],
      },
      selection_trace: [
        ...(planData.selection_trace || []),
        `flight_compare：以 /api/flights/compare 比價，${providerSummary.pricedCount} 個來源回傳可計價來回票，掃描 ${flightData.searched_windows || 0} 個可行日期窗。`,
      ],
      total_cost: primary.price ?? planData.total_cost,
      cost_breakdown: primary.price != null ? `來回機票 TWD ${primary.price}（住宿另於行程定稿後規劃）` : planData.cost_breakdown,
      smart_flight_search: {
        parsed: flightData.parsed,
        candidate_windows: flightData.candidate_windows,
        providers: flightData.providers || [],
        warnings: flightData.warnings || [],
        errors: flightData.errors || [],
      },
    }
  }

  const flightPanelStatus = computed(() => {
    if (!planResult.value) return '尚未產生'
    if (planResult.value.skip_flight) return '已略過'
    if (confirmedFlight.value) return '已確認'
    return flightOptionsList.value.length ? '待確認' : '搜尋結果'
  })

  return {
    flightOptionsList,
    selectedFlight,
    returnFlightOptionsList,
    selectedReturnFlight,
    formatFlightTitle,
    formatFlightDuration,
    formatFlightStops,
    formatFlightDetail,
    formatMoney,
    formatFlightPriceBreakdown,
    formatReturnFlightPriceNote,
    formatFlightBaggageNote,
    flightDisplay,
    returnFlightDisplay,
    shouldUseSmartFlightSearch,
    queryWantsCheckedBaggage,
    smartLegToFlight,
    flightSourceLabel,
    flightProviderSummary,
    smartOptionToFlightOption,
    fetchSmartCheapestFlights,
    mergeSmartFlightSearchResult,
    flightPanelStatus,
  }
}
