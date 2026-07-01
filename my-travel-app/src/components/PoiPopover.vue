<script setup>
import {
  formatAlternativeMeta,
  formatRouteLeg,
  getAlternativeDescription,
} from '../utils/itineraryHelpers'

defineProps({
  popover: {
    type: Object,
    required: true,
  },
})

defineEmits(['close', 'image-error', 'open-alternative', 'apply-alternative'])
</script>

<template>
  <div class="poi-popover-backdrop" @click="$emit('close')">
    <aside class="poi-popover" @click.stop>
      <button type="button" class="poi-popover-close" aria-label="關閉" @click="$emit('close')">×</button>
      <div class="poi-popover-kicker">{{ popover.kicker }}</div>
      <h3>{{ popover.title }}</h3>
      <p v-if="popover.subtitle" class="poi-popover-subtitle">{{ popover.subtitle }}</p>

      <figure v-if="popover.imageUrl" class="poi-popover-hero">
        <img
          :src="popover.imageUrl"
          :alt="popover.title"
          loading="lazy"
          referrerpolicy="no-referrer"
          @error="$emit('image-error')"
        />
      </figure>

      <p v-if="popover.highlight" class="poi-popover-highlight">{{ popover.highlight }}</p>

      <div v-if="popover.vibe?.length" class="poi-popover-vibe">
        <span v-for="tag in popover.vibe" :key="tag">{{ tag }}</span>
      </div>

      <div v-if="popover.meta?.length" class="poi-popover-meta">
        <span v-for="row in popover.meta" :key="row">{{ row }}</span>
      </div>

      <p v-if="popover.intro" class="poi-popover-lead">{{ popover.intro }}</p>

      <section v-if="popover.why" class="poi-popover-section">
        <h4>為什麼安排這裡</h4>
        <p>{{ popover.why }}</p>
      </section>

      <section v-if="popover.transport || formatRouteLeg(popover.routeLeg)" class="poi-popover-section">
        <h4>交通與銜接</h4>
        <p>{{ popover.transport || formatRouteLeg(popover.routeLeg) }}</p>
      </section>

      <section v-if="popover.review" class="poi-popover-section">
        <h4>評論參考</h4>
        <p>{{ popover.review }}</p>
      </section>

      <div v-if="popover.pros?.length || popover.cons?.length" class="poi-popover-procon">
        <div v-if="popover.pros?.length">
          <h4>適合你的地方</h4>
          <ul>
            <li v-for="item in popover.pros" :key="item">{{ item }}</li>
          </ul>
        </div>
        <div v-if="popover.cons?.length">
          <h4>需要注意</h4>
          <ul>
            <li v-for="item in popover.cons" :key="item">{{ item }}</li>
          </ul>
        </div>
      </div>

      <section v-if="popover.alternatives?.length" class="poi-popover-section">
        <h4>不喜歡的話可考慮</h4>
        <div class="poi-popover-alt-list">
          <button
            v-for="alt in popover.alternatives"
            :key="`pop-${alt.candidate_id || alt.title}`"
            type="button"
            class="poi-popover-alt"
            @click="$emit('open-alternative', popover.dayNum, popover.activityIndex, alt)"
          >
            <span>{{ alt.title }}</span>
            <small>{{ formatAlternativeMeta(alt) || getAlternativeDescription(alt) }}</small>
          </button>
        </div>
        <p v-if="popover.alternativesSummary" class="poi-popover-note">{{ popover.alternativesSummary }}</p>
      </section>

      <div class="poi-popover-actions">
        <button
          v-if="popover.canSelect"
          type="button"
          class="btn-popover-primary"
          @click="$emit('apply-alternative')"
        >
          改選這個地點
        </button>
        <button type="button" class="btn-popover-secondary" @click="$emit('close')">關閉</button>
      </div>
    </aside>
  </div>
</template>

<style scoped>
.poi-popover-backdrop {
  position: fixed;
  inset: 0;
  z-index: 60;
  background: rgba(17, 24, 39, 0.18);
  display: flex;
  justify-content: flex-end;
  align-items: flex-start;
  padding: 72px 28px 28px;
}
.poi-popover {
  position: relative;
  width: min(430px, calc(100vw - 32px));
  max-height: calc(100vh - 100px);
  overflow: auto;
  background: #ffffff;
  border: 1px solid #d9e2f2;
  border-radius: 14px;
  box-shadow: 0 18px 50px rgba(15, 23, 42, 0.22);
  padding: 18px;
  color: #243247;
}
.poi-popover-close {
  position: absolute;
  top: 10px;
  right: 12px;
  width: 28px;
  height: 28px;
  border-radius: 999px;
  border: 1px solid #e2e8f0;
  background: #f8fafc;
  color: #475467;
  cursor: pointer;
  font-size: 18px;
  line-height: 1;
}
.poi-popover-kicker {
  padding-right: 34px;
  color: #667eea;
  font-size: 12px;
  font-weight: 700;
}
.poi-popover h3 {
  margin: 6px 30px 4px 0;
  font-size: 20px;
  line-height: 1.25;
}
.poi-popover-subtitle,
.poi-popover-lead,
.poi-popover-section p,
.poi-popover-note {
  color: #475467;
  font-size: 13px;
  line-height: 1.65;
}
.poi-popover-subtitle {
  margin: 0 0 10px;
}
.poi-popover-hero {
  margin: 10px 0 12px;
  border-radius: 12px;
  overflow: hidden;
  border: 1px solid #e8edf5;
  background: #f1f5f9;
}
.poi-popover-hero img {
  display: block;
  width: 100%;
  max-height: 200px;
  object-fit: cover;
}
.poi-popover-highlight {
  margin: 0 0 8px;
  font-size: 15px;
  font-weight: 700;
  color: #4338ca;
  line-height: 1.35;
}
.poi-popover-vibe {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin: 0 0 10px;
}
.poi-popover-vibe span {
  background: #fdf4ff;
  color: #7e22ce;
  border: 1px solid #f3e8ff;
  border-radius: 999px;
  padding: 3px 10px;
  font-size: 11px;
  font-weight: 600;
}
.poi-popover-lead {
  margin: 12px 0;
  background: #f8fafc;
  border: 1px solid #edf1f7;
  border-radius: 10px;
  padding: 10px;
}
.poi-popover-meta {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 10px;
}
.poi-popover-meta span {
  background: #eef4ff;
  color: #3555a8;
  border: 1px solid #dbe6ff;
  border-radius: 999px;
  padding: 4px 9px;
  font-size: 11px;
}
.poi-popover-section {
  margin-top: 12px;
  border-top: 1px solid #eef2f7;
  padding-top: 12px;
}
.poi-popover-section h4,
.poi-popover-procon h4 {
  margin: 0 0 5px;
  font-size: 12px;
  color: #243247;
}
.poi-popover-procon {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 10px;
  margin-top: 12px;
}
.poi-popover-procon > div {
  background: #fbfcff;
  border: 1px solid #edf1f7;
  border-radius: 10px;
  padding: 10px;
}
.poi-popover-procon ul {
  margin: 0;
  padding-left: 16px;
  color: #475467;
  font-size: 12px;
  line-height: 1.55;
}
.poi-popover-alt-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.poi-popover-alt {
  width: 100%;
  text-align: left;
  border: 1px solid #d9def8;
  background: #f8f9ff;
  color: #344199;
  border-radius: 10px;
  padding: 9px 10px;
  cursor: pointer;
}
.poi-popover-alt:hover {
  background: #eef1ff;
}
.poi-popover-alt span {
  display: block;
  font-weight: 700;
  font-size: 13px;
}
.poi-popover-alt small {
  display: block;
  color: #667085;
  font-size: 11px;
  margin-top: 3px;
  line-height: 1.45;
}
.poi-popover-actions {
  display: flex;
  justify-content: flex-end;
  gap: 8px;
  margin-top: 16px;
}
.btn-popover-primary,
.btn-popover-secondary {
  border-radius: 8px;
  padding: 8px 12px;
  font-size: 12px;
  cursor: pointer;
}
.btn-popover-primary {
  border: 1px solid #667eea;
  background: #667eea;
  color: white;
}
.btn-popover-secondary {
  border: 1px solid #d0d5dd;
  background: white;
  color: #344054;
}
@media (max-width: 720px) {
  .poi-popover-backdrop {
    justify-content: center;
    padding: 56px 12px 16px;
  }
  .poi-popover {
    width: 100%;
    max-height: calc(100vh - 76px);
  }
  .poi-popover-procon {
    grid-template-columns: 1fr;
  }
}
</style>
