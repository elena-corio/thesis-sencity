<script setup>
// The onboarding's bar (onboardingFlow.js): one count and one bar through the profile, the questions about new places
// and the test's photos, with the part's own title on the left.
defineProps({
  title: { type: String, required: true },
  position: { type: Number, required: true }, // 0-based
  total: { type: Number, required: true },
  suffix: { type: String, default: '' },
  phone: Boolean,
  testid: { type: String, default: 'onboarding-step' },
})
</script>

<template>
  <div class="progress-row">
    <span v-if="!phone" class="progress-title">{{ title }}</span>
    <span class="step" :data-testid="testid">Step {{ position + 1 }} of {{ total }}{{ suffix }}</span>
  </div>
  <div class="progress" role="progressbar" :aria-valuemin="1" :aria-valuemax="total" :aria-valuenow="position + 1"
       :aria-valuetext="`Step ${position + 1} of ${total}`" :aria-label="title">
    <span v-for="i in total" :key="i" class="seg" :class="{ on: i - 1 <= position }" />
  </div>
</template>

<style scoped>
.progress-row { display: flex; justify-content: space-between; font-weight: var(--fw-semibold); color: var(--text-2); }
.progress-row .step { margin-left: auto; }
.progress { display: grid; grid-auto-flow: column; grid-auto-columns: 1fr; gap: var(--space-1); margin: var(--space-2) 0 var(--space-4); }
.seg { height: var(--progress-h); border-radius: var(--radius-pill); background: var(--line); }
.seg.on { background: var(--text-muted); }
</style>
