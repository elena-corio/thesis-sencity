// The onboarding as one sequence (Elena, 2026-11-29): the profile questions, the questions about new places, then (for
// a new profile, while the test is open and not started) the test's intro and its photos. One bar and one count run
// through all of them, never starting again at 1.
import { computed } from 'vue'
import { useAppTestStore } from './stores/appTest.js'
import { useProfileStore } from './stores/profile.js'

/** withTest(): whether the test's intro and photos are part of this sequence. */
export function useOnboardingFlow(withTest) {
  const profile = useProfileStore()
  const test = useAppTestStore()
  // store.steps is the profile's steps then the ones about new places: the draft's step counts through both.
  const questions = computed(() => profile.steps.length)
  const testIncluded = computed(() => !!withTest() && test.photos.length > 0)
  const total = computed(() => questions.value + (testIncluded.value ? 1 + test.photos.length : 0))
  /** Where the test starts: its intro is this position, photo i is this + 1 + i. */
  const testStart = computed(() => questions.value)
  return { total, testStart, testIncluded }
}
