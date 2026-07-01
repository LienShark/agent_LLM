<script setup>
import { computed, ref } from 'vue'

const props = defineProps({
  room: {
    type: Object,
    default: null,
  },
  participant: {
    type: Object,
    default: null,
  },
  shareUrl: {
    type: String,
    default: '',
  },
  loading: {
    type: Boolean,
    default: false,
  },
  polling: {
    type: Boolean,
    default: false,
  },
  syncingPlan: {
    type: Boolean,
    default: false,
  },
  error: {
    type: String,
    default: '',
  },
  canCreate: {
    type: Boolean,
    default: false,
  },
})

const emit = defineEmits([
  'create-room',
  'join-room',
  'vote',
  'add-candidate',
  'add-feedback',
  'request-group-revision',
])

const joinName = ref('')
const joinPassword = ref('')
const ownerName = ref('我')
const roomPassword = ref('')
const candidateName = ref('')
const candidateNote = ref('')
const feedbackText = ref('')
const copied = ref(false)

const hasParticipant = computed(() => !!props.participant?.participant_id)
const participants = computed(() => Object.values(props.room?.participants || {}))
const items = computed(() => props.room?.items || [])
const votes = computed(() => props.room?.votes || {})

function voteCounts(poiId) {
  const rows = votes.value[poiId] || {}
  const counts = { want: 0, neutral: 0, avoid: 0 }
  Object.values(rows).forEach((row) => {
    if (counts[row.value] != null) counts[row.value] += 1
  })
  return counts
}

function myVote(poiId) {
  const pid = props.participant?.participant_id
  return pid ? votes.value[poiId]?.[pid]?.value || '' : ''
}

function participantName(participantId) {
  return props.room?.participants?.[participantId]?.display_name || '旅伴'
}

async function copyShareUrl() {
  if (!props.shareUrl) return
  try {
    await navigator.clipboard.writeText(props.shareUrl)
    copied.value = true
    setTimeout(() => {
      copied.value = false
    }, 1400)
  } catch (_) {
    copied.value = false
  }
}

function submitJoin() {
  const name = joinName.value.trim()
  if (!name) return
  emit('join-room', { name, password: joinPassword.value })
  joinName.value = ''
  joinPassword.value = ''
}

function submitCreateRoom() {
  emit('create-room', {
    ownerName: ownerName.value.trim() || '房主',
    password: roomPassword.value.trim(),
  })
}

function submitCandidate() {
  const name = candidateName.value.trim()
  if (!name) return
  emit('add-candidate', { name, note: candidateNote.value.trim() })
  candidateName.value = ''
  candidateNote.value = ''
}

function submitFeedback() {
  const note = feedbackText.value.trim()
  if (!note) return
  emit('add-feedback', note)
  feedbackText.value = ''
}
</script>

<template>
  <section class="collab-panel">
    <div class="collab-head">
      <div>
        <div class="collab-kicker">多人共編</div>
        <h3>分享投票房間</h3>
      </div>
    </div>

    <p v-if="!room" class="collab-empty">
      建立房間後，可以把連結分享給旅伴，大家一起對景點投票、新增候選，最後再請 AI 根據群體偏好產生修訂提案。
    </p>

    <p v-if="error" class="collab-error">{{ error }}</p>

    <form v-if="!room" class="create-room-form" @submit.prevent="submitCreateRoom">
      <input v-model="ownerName" type="text" placeholder="房主暱稱" />
      <input v-model="roomPassword" type="password" placeholder="設定房間密碼（建議 demo 必填）" />
      <button type="submit" class="btn-primary" :disabled="loading || !canCreate || !roomPassword.trim()">
        建立分享房間
      </button>
      <p>分享連結不會包含密碼，請用訊息另外告訴朋友。</p>
    </form>

    <template v-if="room">
      <div class="share-box">
        <div>
          <strong>{{ room.title || '共同旅遊規劃' }}</strong>
          <p>{{ participants.length }} 位旅伴 · {{ items.length }} 個可投票項目</p>
        </div>
        <button type="button" class="btn-secondary" @click="copyShareUrl">
          {{ copied ? '已複製' : '複製連結' }}
        </button>
      </div>
      <input class="share-url" :value="shareUrl" readonly />
      <div v-if="hasParticipant" class="sync-status">
        <span>{{ syncingPlan ? '正在寫入共享行程' : polling ? '同步中' : '已加入房間' }}</span>
        <span v-if="room.plan_version">版本 {{ room.plan_version }}</span>
        <span v-if="room.last_plan_change">{{ room.last_plan_change }}</span>
      </div>

      <form v-if="!hasParticipant" class="join-form" @submit.prevent="submitJoin">
        <input v-model="joinName" type="text" placeholder="輸入你的暱稱" />
        <input
          v-model="joinPassword"
          type="password"
          :placeholder="room.password_required ? '輸入房間密碼' : '房間密碼（可留空）'"
        />
        <button type="submit" :disabled="loading || !joinName.trim() || (room.password_required && !joinPassword.trim())">加入投票</button>
      </form>

      <div v-else class="participant-pill">
        目前身分：{{ participant.display_name }}
      </div>

      <div v-if="room.locked && !hasParticipant" class="locked-box">
        輸入房間密碼後才能查看完整行程、投票與新增候選。
      </div>

      <div v-else class="collab-grid">
        <section class="vote-section">
          <div class="section-title">景點投票</div>
          <div class="vote-list">
            <div v-for="item in items" :key="item.poi_id" class="vote-item">
              <div class="vote-main">
                <strong>{{ item.title }}</strong>
                <small>
                  <span v-if="item.day">Day {{ item.day }}</span>
                  <span v-else>候選池</span>
                  <span v-if="item.added_by"> · {{ participantName(item.added_by) }} 新增</span>
                </small>
              </div>
              <div class="vote-actions">
                <button
                  type="button"
                  :class="{ selected: myVote(item.poi_id) === 'want' }"
                  :disabled="!hasParticipant || loading"
                  @click="emit('vote', item.poi_id, 'want')"
                >
                  想去 {{ voteCounts(item.poi_id).want }}
                </button>
                <button
                  type="button"
                  :class="{ selected: myVote(item.poi_id) === 'neutral' }"
                  :disabled="!hasParticipant || loading"
                  @click="emit('vote', item.poi_id, 'neutral')"
                >
                  還好 {{ voteCounts(item.poi_id).neutral }}
                </button>
                <button
                  type="button"
                  :class="{ selected: myVote(item.poi_id) === 'avoid' }"
                  :disabled="!hasParticipant || loading"
                  @click="emit('vote', item.poi_id, 'avoid')"
                >
                  不想去 {{ voteCounts(item.poi_id).avoid }}
                </button>
              </div>
            </div>
          </div>
        </section>

        <section class="candidate-section">
          <div class="section-title">旅伴補充</div>
          <form class="candidate-form" @submit.prevent="submitCandidate">
            <input v-model="candidateName" type="text" placeholder="新增想去的小眾景點" />
            <input v-model="candidateNote" type="text" placeholder="備註，例如必買、朋友推薦" />
            <button type="submit" :disabled="!hasParticipant || loading || !candidateName.trim()">加入候選</button>
          </form>

          <form class="feedback-form" @submit.prevent="submitFeedback">
            <textarea v-model="feedbackText" rows="3" placeholder="留言偏好，例如不想早起、想多排咖啡廳"></textarea>
            <button type="submit" :disabled="!hasParticipant || loading || !feedbackText.trim()">送出意見</button>
          </form>

          <div v-if="room.feedback?.length" class="feedback-list">
            <div v-for="f in room.feedback" :key="f.feedback_id" class="feedback-item">
              <strong>{{ participantName(f.participant_id) }}</strong>
              <span>{{ f.note }}</span>
            </div>
          </div>
        </section>
      </div>

      <div class="collab-actions">
        <button
          type="button"
          class="btn-primary"
          :disabled="!room.summary?.item_count || loading"
          @click="emit('request-group-revision')"
        >
          請 AI 根據投票重排行程
        </button>
      </div>
    </template>
  </section>
</template>

<style scoped>
.collab-panel {
  margin-bottom: 14px;
  padding: 14px;
  border: 1px solid #c8d7f0;
  border-radius: 10px;
  background: #f8fbff;
}

.collab-head,
.share-box,
.collab-actions {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 12px;
}

.collab-kicker {
  color: #2563eb;
  font-size: 12px;
  font-weight: 800;
}

.collab-head h3 {
  margin: 2px 0 0;
  color: #1f2937;
  font-size: 17px;
}

.collab-empty,
.share-box p {
  margin: 6px 0 0;
  color: #5f6b7a;
  font-size: 13px;
  line-height: 1.45;
}

.collab-error {
  margin: 10px 0 0;
  padding: 8px 10px;
  border-radius: 8px;
  background: #fff1f2;
  color: #be123c;
  font-size: 13px;
}

.share-box {
  margin-top: 12px;
  padding: 10px;
  border: 1px solid #d8e3f4;
  border-radius: 8px;
  background: #fff;
}

.share-url {
  width: 100%;
  margin-top: 8px;
  padding: 8px 10px;
  border: 1px solid #d8e3f4;
  border-radius: 8px;
  background: #fff;
  color: #4b5563;
  box-sizing: border-box;
  font-size: 12px;
}

.sync-status {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 8px;
  color: #4b5563;
  font-size: 12px;
}

.sync-status span {
  padding: 4px 7px;
  border: 1px solid #d8e3f4;
  border-radius: 999px;
  background: #fff;
}

.create-room-form,
.join-form,
.candidate-form,
.feedback-form {
  display: grid;
  gap: 8px;
  margin-top: 10px;
}

.join-form {
  grid-template-columns: minmax(0, 1fr) minmax(0, 1fr) auto;
}

.create-room-form {
  grid-template-columns: minmax(0, 1fr) minmax(0, 1fr) auto;
  align-items: start;
}

.create-room-form p {
  grid-column: 1 / -1;
  margin: -2px 0 0;
  color: #64748b;
  font-size: 11px;
  line-height: 1.4;
}

.create-room-form input,
.join-form input,
.candidate-form input,
.feedback-form textarea {
  min-width: 0;
  padding: 8px 9px;
  border: 1px solid #d8e3f4;
  border-radius: 8px;
  font: inherit;
  font-size: 12px;
}

.locked-box {
  margin-top: 12px;
  padding: 12px;
  border: 1px solid #fde68a;
  border-radius: 8px;
  background: #fffbeb;
  color: #92400e;
  font-size: 13px;
  line-height: 1.45;
}

.participant-pill {
  display: inline-flex;
  margin-top: 10px;
  padding: 6px 9px;
  border-radius: 999px;
  background: #e0ecff;
  color: #1d4ed8;
  font-size: 12px;
  font-weight: 800;
}

.collab-grid {
  display: grid;
  grid-template-columns: minmax(0, 1.3fr) minmax(280px, 0.7fr);
  gap: 12px;
  margin-top: 12px;
}

.section-title {
  margin-bottom: 8px;
  color: #374151;
  font-size: 13px;
  font-weight: 800;
}

.vote-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
  max-height: 360px;
  overflow-y: auto;
}

.vote-item {
  padding: 9px;
  border: 1px solid #e2e8f0;
  border-radius: 8px;
  background: #fff;
}

.vote-main {
  display: flex;
  flex-direction: column;
  gap: 3px;
}

.vote-main strong {
  color: #243042;
  font-size: 13px;
}

.vote-main small {
  color: #64748b;
  font-size: 11px;
}

.vote-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 8px;
}

.vote-actions button,
.btn-primary,
.btn-secondary,
.join-form button,
.candidate-form button,
.feedback-form button {
  border-radius: 8px;
  padding: 7px 10px;
  font-size: 12px;
  font-weight: 800;
  cursor: pointer;
}

.vote-actions button {
  border: 1px solid #d8e3f4;
  background: #fff;
  color: #475569;
}

.vote-actions button.selected {
  border-color: #2563eb;
  background: #e0ecff;
  color: #1d4ed8;
}

.btn-primary,
.join-form button,
.candidate-form button,
.feedback-form button {
  border: none;
  background: #2563eb;
  color: #fff;
}

.btn-secondary {
  border: 1px solid #c8d7f0;
  background: #fff;
  color: #1d4ed8;
}

button:disabled {
  opacity: 0.55;
  cursor: not-allowed;
}

.feedback-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin-top: 10px;
}

.feedback-item {
  display: flex;
  gap: 6px;
  padding: 7px 8px;
  border-radius: 8px;
  background: #fff;
  color: #475569;
  font-size: 12px;
}

.feedback-item strong {
  color: #1d4ed8;
  white-space: nowrap;
}

.collab-actions {
  margin-top: 12px;
}

@media (max-width: 900px) {
  .collab-grid,
  .join-form,
  .create-room-form {
    grid-template-columns: 1fr;
  }
}
</style>
