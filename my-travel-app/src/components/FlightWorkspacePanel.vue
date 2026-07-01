<script setup>
import BookingLinks from './BookingLinks.vue'

const selectedFlightIndex = defineModel('selectedFlightIndex', { type: Number, default: 0 })

defineProps({
  open: {
    type: Boolean,
    default: true,
  },
  status: {
    type: String,
    default: '',
  },
  skipFlight: {
    type: Boolean,
    default: false,
  },
  flightOptions: {
    type: Array,
    default: () => [],
  },
  flightDisplay: {
    type: Object,
    default: null,
  },
  returnFlightOptions: {
    type: Array,
    default: () => [],
  },
  returnFlightDisplay: {
    type: Object,
    default: null,
  },
  selectedFlight: {
    type: Object,
    default: null,
  },
  selectedReturnFlight: {
    type: Object,
    default: null,
  },
  confirmedFlight: {
    type: Boolean,
    default: false,
  },
})

const emit = defineEmits(['toggle', 'confirm'])

const flightTitle = (flight, fallback = '航班') => {
  return flight?.flight_number || flight?.flightNumber || fallback
}

const flightDuration = (flight) => {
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

const flightStops = (flight) => {
  const stops = Number(flight?.stops ?? 0)
  if (!Number.isFinite(stops) || stops <= 0) return '直飛'
  return `轉機 ${stops} 次`
}

const flightDetail = (flight) => {
  if (!flight) return ''
  const duration = flightDuration(flight)
  const currency = flight.currency || 'TWD'
  const priceLabel = flight.price_note ? `${flight.price_note} ${currency}` : currency
  return [
    flight.departure_time && flight.arrival_time && `${flight.departure_time} → ${flight.arrival_time}`,
    duration && `飛行 ${duration}`,
    flightStops(flight),
    flight.price != null && `${priceLabel} ${flight.price}`,
  ].filter(Boolean).join(' · ')
}

const money = (value, currency = 'TWD') => {
  if (value == null || value === '') return ''
  const n = Number(value)
  if (!Number.isFinite(n)) return `${currency} ${value}`
  return `${currency} ${Math.round(n).toLocaleString('zh-TW')}`
}

const flightPriceBreakdown = (flight) => {
  if (!flight) return ''
  const currency = flight.currency || 'TWD'
  const total = flight.price != null
    ? `來回總價 ${money(flight.price, currency)}（已包含去程與返程）`
    : ''
  const parts = [
    flight.outbound_reference_price != null && `去程單程參考價 ${money(flight.outbound_reference_price, currency)}`,
    flight.return_reference_price != null && `返程單程參考價 ${money(flight.return_reference_price, currency)}`,
  ].filter(Boolean)
  if (total || parts.length) {
    const note = parts.length
      ? '單程參考價只是查價提示，不會再加到總費用；實際來回票可能是套票價。'
      : (flight.price_breakdown_note || '')
    return [`票價拆解：${[total, ...parts].filter(Boolean).join(' · ')}`, note].filter(Boolean).join('。')
  }
  return flight.price_breakdown_note || ''
}

const returnFlightPriceNote = (flight) => {
  if (!flight) return ''
  const currency = flight.currency || 'TWD'
  const total = flight.roundtrip_total_price != null
    ? `已包含在來回總價 ${money(flight.roundtrip_total_price, currency)}`
    : '已包含在上方來回總價'
  const ref = flight.return_reference_price != null
    ? `返程單程參考價 ${money(flight.return_reference_price, currency)}`
    : ''
  return [total, ref, '不用再加總'].filter(Boolean).join('；')
}

const baggageNote = (flight) => {
  const signal = String(flight?.checked_baggage_signal || '').toLowerCase()
  if (!signal) return ''
  if (signal === 'likely_included') return '托運行李：來源文字顯示可能已包含'
  if (signal === 'paid_or_not_included') return '托運行李：來源文字顯示可能需加購或不含'
  if (signal === 'unknown') return '托運行李：來源未提供明確資訊，請以訂票頁為準'
  return ''
}
</script>

<template>
  <section class="workspace-panel">
    <button type="button" class="workspace-panel-head" @click="emit('toggle')">
      <span class="panel-caret">{{ open ? '▼' : '▶' }}</span>
      <span class="panel-title">機票</span>
      <span class="panel-status">{{ status }}</span>
    </button>

    <div v-show="open" class="workspace-panel-body">
      <div v-if="skipFlight" class="panel-empty">這次規劃已略過機票。</div>

      <template v-else-if="flightOptions.length">
        <div
          v-for="(opt, idx) in flightOptions"
          :key="'side-flight-'+idx"
          :class="['panel-option', { selected: selectedFlightIndex === idx }]"
          @click="() => { if (!confirmedFlight) selectedFlightIndex = idx }"
        >
          <div class="panel-option-title">
            {{ flightTitle(opt.flight) }}
            <span v-if="opt.label" class="opt-label">{{ opt.label }}</span>
          </div>
          <div class="panel-option-detail">{{ flightDetail(opt.flight) || '航班時間待確認' }}</div>
          <div v-if="flightPriceBreakdown(opt.flight)" class="panel-option-note">{{ flightPriceBreakdown(opt.flight) }}</div>
          <div v-if="baggageNote(opt.flight)" class="panel-option-note">{{ baggageNote(opt.flight) }}</div>
          <BookingLinks :urls="opt.flight?.booking_urls" />
        </div>

        <div class="return-panel-block">
          <div class="return-panel-title">返程航班</div>
          <template v-if="returnFlightOptions.length">
            <div
              v-for="(opt, idx) in returnFlightOptions"
              :key="'side-return-flight-'+idx"
              class="panel-option return-panel-option"
            >
              <div class="panel-option-title">
                {{ flightTitle(opt.flight, '返程航班') }}
                <span v-if="opt.label" class="opt-label">{{ opt.label }}</span>
              </div>
              <div class="panel-option-detail">{{ flightDetail(opt.flight) || '返程時間待確認' }}</div>
              <div v-if="returnFlightPriceNote(opt.flight)" class="panel-option-note">{{ returnFlightPriceNote(opt.flight) }}</div>
              <div v-if="baggageNote(opt.flight)" class="panel-option-note">{{ baggageNote(opt.flight) }}</div>
              <BookingLinks :urls="opt.flight?.booking_urls" />
            </div>
          </template>
          <div v-else class="panel-empty compact">尚未取得可列出的返程航班。</div>
        </div>

        <button v-if="!confirmedFlight" class="btn-confirm panel-action" @click="emit('confirm')">
          確認機票
        </button>
        <span v-else class="confirmed-tag">
          ✓ 已確認 {{ flightTitle(selectedFlight) }}<span v-if="selectedReturnFlight"> / {{ flightTitle(selectedReturnFlight, '返程航班') }}</span>
        </span>
      </template>

      <template v-else-if="flightDisplay">
        <div class="panel-option selected">
          <div class="panel-option-title">{{ flightDisplay.title }}</div>
          <div class="panel-option-detail">{{ flightDisplay.detail }}</div>
          <div v-if="flightPriceBreakdown(selectedFlight)" class="panel-option-note">{{ flightPriceBreakdown(selectedFlight) }}</div>
          <div v-if="baggageNote(selectedFlight)" class="panel-option-note">{{ baggageNote(selectedFlight) }}</div>
        </div>
        <div v-if="returnFlightDisplay" class="return-panel-block">
          <div class="return-panel-title">返程航班</div>
          <div class="panel-option return-panel-option">
            <div class="panel-option-title">{{ returnFlightDisplay.title }}</div>
            <div class="panel-option-detail">{{ returnFlightDisplay.detail }}</div>
            <div v-if="returnFlightPriceNote(selectedReturnFlight)" class="panel-option-note">{{ returnFlightPriceNote(selectedReturnFlight) }}</div>
            <div v-if="baggageNote(selectedReturnFlight)" class="panel-option-note">{{ baggageNote(selectedReturnFlight) }}</div>
          </div>
        </div>
        <button v-if="!confirmedFlight" class="btn-confirm panel-action" @click="emit('confirm')">
          確認機票
        </button>
        <span v-else class="confirmed-tag">✓ 已確認</span>
      </template>

      <div v-else class="panel-empty">尚未取得機票選項。</div>
    </div>
  </section>
</template>

<style scoped>
.workspace-panel {
  margin-bottom: 12px;
  border: 1px solid #e2e6f2;
  border-radius: 8px;
  background: #fff;
  overflow: hidden;
  box-shadow: 0 1px 4px rgba(28, 36, 76, 0.04);
}

.workspace-panel-head {
  width: 100%;
  min-height: 48px;
  display: grid;
  grid-template-columns: 24px minmax(0, 1fr) auto;
  align-items: center;
  gap: 8px;
  padding: 10px 14px;
  border: none;
  border-radius: 0;
  background: #f7f8fc;
  color: #1f2937;
  text-align: left;
  cursor: pointer;
}

.workspace-panel-head:hover {
  background: #eef2ff;
  border-color: transparent;
}

.panel-caret {
  color: #667eea;
  font-size: 12px;
}

.panel-title {
  min-width: 0;
  font-size: 15px;
  font-weight: 700;
  color: #242b3a;
}

.panel-status {
  max-width: 160px;
  padding: 4px 8px;
  border-radius: 999px;
  background: #e9edff;
  color: #4a56a8;
  font-size: 12px;
  font-weight: 600;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.workspace-panel-body {
  padding: 14px;
  border-top: 1px solid #edf0f7;
}

.panel-empty {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 12px;
  border-radius: 8px;
  background: #fafbff;
  color: #667085;
  font-size: 13px;
  line-height: 1.45;
}

.panel-empty.compact {
  padding: 10px;
  font-size: 12px;
}

.panel-option {
  margin-bottom: 10px;
  padding: 12px;
  border: 1px solid #e1e5f4;
  border-left: 4px solid #c6ccec;
  border-radius: 8px;
  background: #fff;
  cursor: pointer;
  transition: background 0.18s ease, border-color 0.18s ease;
}

.panel-option:hover {
  background: #f8f9ff;
}

.panel-option.selected {
  border-color: #667eea;
  border-left-color: #2e7d32;
  background: #f2f8f3;
}

.return-panel-block {
  margin: 12px 0;
  padding-top: 10px;
  border-top: 1px solid #edf0f7;
}

.return-panel-title {
  margin-bottom: 8px;
  font-size: 13px;
  font-weight: 700;
  color: #344054;
}

.return-panel-option {
  border-left-color: #5c6bc0;
  background: #fbfcff;
  cursor: default;
}

.return-panel-option:hover {
  background: #fbfcff;
}

.panel-option-title {
  font-size: 13px;
  font-weight: 700;
  color: #263238;
  margin-bottom: 5px;
  word-break: break-word;
}

.panel-option-detail {
  font-size: 12px;
  color: #5f6675;
  line-height: 1.45;
}

.panel-option-note {
  margin-top: 5px;
  font-size: 11px;
  line-height: 1.45;
  color: #667085;
}

.opt-label {
  font-size: 11px;
  color: #667eea;
  font-weight: normal;
  margin-left: 6px;
}

.btn-confirm {
  background: #667eea;
  color: white;
  border: none;
  padding: 8px 16px;
  border-radius: 8px;
  cursor: pointer;
  font-size: 13px;
}

.panel-action {
  margin-top: 4px;
}

.confirmed-tag {
  display: inline-block;
  color: #2e7d32;
  font-weight: 600;
  font-size: 13px;
  margin-top: 8px;
}
</style>
