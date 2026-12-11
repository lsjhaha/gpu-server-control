import { ref } from 'vue'

export type Theme = 'light' | 'dark'
// The small head script restores this class before the first paint.
export const theme = ref<Theme>(document.documentElement.classList.contains('dark') ? 'dark' : 'light')
const storageKey = 'gpuq.v2.theme'

function applyTheme(value: Theme) {
  document.documentElement.classList.toggle('dark', value === 'dark')
  theme.value = value
}

export function selectTheme(value: Theme) {
  applyTheme(value)
  try {
    localStorage.setItem(storageKey, value)
  } catch { /* The selected theme still applies for this visit. */ }
}

window.addEventListener('storage', event => {
  if (event.key === storageKey || event.key === null) {
    applyTheme(event.newValue === 'dark' ? 'dark' : 'light')
  }
})
