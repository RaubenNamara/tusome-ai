import { reactive } from 'vue'

/**
 * Light or dark. On its own, Tusome AI remembers the person's choice (the moon button). Inside
 * Tusome it follows Tusome's theme: Tusome passes it in the sign-in address (?theme=dark) and sends
 * {source: 'tusome', type: 'theme', dark} whenever the person switches it there.
 */
const OWN_KEY = 'tusome_ai_theme' // localStorage: this person's choice on this computer
const TUSOME_KEY = 'tusome_ai_theme_tusome' // sessionStorage: Tusome's theme, for this frame

export const theme = reactive({ dark: false })

function apply() {
  document.documentElement.classList.toggle('dark', theme.dark)
}

export function setDark(dark: boolean, fromTusome = false) {
  theme.dark = dark
  try {
    if (fromTusome) sessionStorage.setItem(TUSOME_KEY, dark ? 'dark' : 'light')
    else localStorage.setItem(OWN_KEY, dark ? 'dark' : 'light')
  } catch {
    /* private mode: the choice lasts until the page closes */
  }
  apply()
}

export function toggleDark() {
  setDark(!theme.dark)
}

/** Called once at start-up, before the first page shows. */
export function initTheme() {
  let stored: string | null = null
  try {
    const fromAddress = new URLSearchParams(window.location.search).get('theme')
    if (fromAddress === 'dark' || fromAddress === 'light') sessionStorage.setItem(TUSOME_KEY, fromAddress)
    stored = window.self !== window.top ? sessionStorage.getItem(TUSOME_KEY) : localStorage.getItem(OWN_KEY)
  } catch {
    /* private mode */
  }
  theme.dark = stored === 'dark'
  apply()
  // Tusome (the page around this frame) switches the theme. Only the page that holds this frame
  // may, and only the colours change.
  window.addEventListener('message', (e) => {
    const d = e.data as { source?: string; type?: string; dark?: unknown } | null
    if (e.source !== window.parent || window.parent === window || !d || d.source !== 'tusome' || d.type !== 'theme') return
    setDark(d.dark === true, true)
  })
}
