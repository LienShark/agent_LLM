<script setup>
import { computed } from 'vue'
import { bookingUrlEntries } from '../utils/bookingUrls'

const props = defineProps({
  urls: {
    type: Object,
    default: null,
  },
})

const entries = computed(() => bookingUrlEntries(props.urls))
</script>

<template>
  <div v-if="entries.length" class="booking-link-row" @click.stop>
    <a
      v-for="row in entries"
      :key="row.key"
      :href="row.href"
      target="_blank"
      rel="noopener noreferrer"
    >{{ row.label }}</a>
  </div>
</template>

<style scoped>
.booking-link-row {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 12px;
  margin-bottom: 10px;
  font-size: 12px;
}
.booking-link-row a {
  color: #3949ab;
  text-decoration: underline;
  text-underline-offset: 2px;
}
.booking-link-row a:hover {
  color: #1a237e;
}
</style>
