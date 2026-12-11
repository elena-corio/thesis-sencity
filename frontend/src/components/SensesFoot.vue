<script setup>
// The end of a Senses card, for an area and for routes alike: what kind of rating this is, and the status line.
// Without a profile, the shortcut to the onboarding (board 2c).
import { computed } from 'vue'
import { useRouter } from 'vue-router'
import { SHOW_COST, predictionLabel, runStatusLine } from '../lib/senses.js'
import { useProfileStore } from '../stores/profile.js'
import { useSensesStore } from '../stores/senses.js'
import { useAdjustStore } from '../stores/adjust.js'
import { adjustNote } from '../lib/adjust.js'

const props = defineProps({ scope: { type: String, required: true } })
const senses = useSensesStore()
const profile = useProfileStore()
const router = useRouter()
const adjustments = useAdjustStore()
// Personal predictions only: general ones are never adjusted (lib/adjust.js).
const note = computed(() => (profile.personal ? adjustNote(adjustments.gap) : ''))
const run = computed(() => senses.runs[props.scope])
const rated = computed(() => (props.scope === 'area' ? senses.areaProgress : senses.routesProgress).rated)
// Model, cache and seconds: for development only, as the cost.
const showStatus = computed(() => SHOW_COST && run.value.model && !['idle', 'rating'].includes(run.value.status))

function create() {
  profile.begin()
  router.push('/profile')
}
</script>

<template>
  <div class="senses-foot" data-testid="senses-foot">
    <p class="general">{{ predictionLabel(profile.personal, run.stale) }}</p>
    <p v-if="note" class="adjust-note" data-testid="adjust-note">{{ note }}</p>
    <div v-if="run.stale && profile.personal" class="stale" data-testid="senses-stale">
      <p>Your profile changed. These ratings are from before; they are rated again only when you ask.</p>
      <button type="button" class="btn btn-primary" @click="senses.rateAgain(scope)">Rate again with your profile</button>
    </div>
    <p v-if="showStatus" class="status" data-testid="senses-status">{{ runStatusLine(run, rated) }}</p>
    <div v-if="!profile.personal" class="not-yet" data-testid="not-personalised">
      <button type="button" class="btn btn-primary" @click="create">Create your profile</button>
    </div>
  </div>
</template>

<style scoped>
p { margin: 0; }
.senses-foot { margin-top: var(--space-4); padding-top: var(--space-4); border-top: var(--hairline) solid var(--line); }
.general { font-size: var(--fs-sm); font-weight: var(--fw-semibold); }
.adjust-note { margin: 0; font-size: var(--fs-sm); color: var(--text-2); }
.status { margin-top: var(--space-2); font-size: var(--fs-xs); color: var(--text-muted); overflow-wrap: anywhere; font-variant-numeric: tabular-nums; }
.stale {
  margin-top: var(--space-3); padding: var(--space-3) var(--space-4); border: var(--hairline) solid var(--line);
  border-radius: var(--radius-btn); display: flex; flex-direction: column; align-items: flex-start; gap: var(--space-2);
  font-size: var(--fs-sm); color: var(--text-2);
}
.not-yet {
  margin-top: var(--space-3); padding: var(--space-3) var(--space-4);
  border: var(--hairline) solid var(--line); border-radius: var(--radius-btn); background: var(--btn-selected-bg);
  display: flex; flex-direction: column; align-items: flex-start; gap: var(--space-2);
}
</style>
