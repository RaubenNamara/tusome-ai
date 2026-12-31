<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { api, clearSession, embedded, setEmbedded, setSession, type User } from '../lib/api'
import { tellParent } from '../lib/parent'

// Arrives from Tusome with a signed one-use pass in the address (#t=...). Nothing is shown while it
// signs in (Tusome shows its own "Opening..." until the assistant is ready); only a problem is.
const router = useRouter()
const error = ref('')
const tusomeUrl = ref<string | null>(null)
const loginUrl = ref<string | null>(null)

const MESSAGES: Record<string, string> = {
  signin: 'Sign in to Tusome first (students use their Reg No), then open your assistant from the Tusome menu.',
  impersonating: 'Tusome AI cannot be opened while you are logged in as someone else in Tusome.',
  role: 'Your Tusome account type cannot use Tusome AI.',
  expired: 'Your session has ended. Click your assistant in the Tusome menu again to continue.',
}

onMounted(async () => {
  const params = new URLSearchParams(window.location.hash.slice(1))
  // Each hand-off starts clean: on a shared computer the previous person's session must not
  // survive in this frame, even if this hand-off fails.
  clearSession()
  const query = new URLSearchParams(window.location.search)
  setEmbedded(query.get('embed') === '1', query.get('to') ?? '')
  // The pass is removed from the address at once, so it is not kept in history.
  history.replaceState(null, '', window.location.pathname + window.location.search)
  try {
    const info = await api<{ url: string | null; login_url: string | null }>('/api/auth/tusome')
    tusomeUrl.value = info.url
    loginUrl.value = info.login_url
  } catch {
    /* the message below still shows */
  }
  const problem = params.get('error')
  const token = params.get('t')
  if (problem || !token) {
    error.value = MESSAGES[problem ?? ''] ?? 'This sign-in link is not complete. Open Tusome AI from Tusome again.'
    tellParent('ready')
    return
  }
  try {
    const r = await api<{ token: string; user: User }>('/api/auth/tusome', { method: 'POST', body: JSON.stringify({ token }) })
    setSession(r.token, r.user)
    // to=dashboard (the AI Dashboard in eSpace's developer portal): the Tusome team lands on it.
    const toDashboard = query.get('to') === 'dashboard' && !!r.user.can_dashboard
    router.replace(embedded.to === 'tutor' ? '/tutor' : toDashboard ? '/admin' : '/')
  } catch (e) {
    error.value = e instanceof Error ? e.message : 'Could not sign in with Tusome'
    tellParent('ready')
  }
})
</script>

<template>
  <div class="login-page">
    <div v-if="error" class="card login-card">
      <div class="brand big">Tusome <span>AI</span></div>
      <p class="error" role="alert">{{ error }}</p>
      <a v-if="loginUrl" class="primary-link" :href="loginUrl" target="_top">Sign in to Tusome</a>
      <a v-if="tusomeUrl && !embedded.on" class="muted small" :href="tusomeUrl">I have signed in, try again</a>
    </div>
  </div>
</template>
