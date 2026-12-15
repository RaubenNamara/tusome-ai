<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api, handoffQuery, setSession, type User } from '../lib/api'

const router = useRouter()
const route = useRoute()
const username = ref('')
const password = ref('')
const error = ref('')
const busy = ref(false)
const tusomeUrl = ref<string | null>(null)
// People sign in to Tusome (students with their Reg No), never again here: when the Tusome
// sign-in is on, this page passes straight through Tusome. The form is only for Tusome AI's own
// test accounts, at /login?local=1.
const viaTusome = ref(route.query.local !== '1')

onMounted(async () => {
  try {
    tusomeUrl.value = (await api<{ url: string | null }>('/api/auth/tusome')).url
  } catch {
    tusomeUrl.value = null
  }
  if (tusomeUrl.value && viaTusome.value) {
    window.location.assign(tusomeUrl.value + handoffQuery())
  } else {
    viaTusome.value = false
  }
})

async function submit() {
  error.value = ''
  busy.value = true
  try {
    const r = await api<{ token: string; user: User }>('/api/auth/login', {
      method: 'POST',
      body: JSON.stringify({ username: username.value, password: password.value }),
    })
    setSession(r.token, r.user)
    const next = typeof route.query.next === 'string' && route.query.next.startsWith('/') ? route.query.next : '/'
    router.replace(next)
  } catch (e) {
    error.value = e instanceof Error ? e.message : 'Sign in failed'
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="login-page">
    <div v-if="viaTusome" class="card login-card">
      <div class="brand big">Tusome <span>AI</span></div>
      <p class="status-line"><span class="spinner"></span>Signing you in through Tusome...</p>
    </div>
    <form v-else class="card login-card" @submit.prevent="submit">
      <div class="brand big">Tusome <span>AI</span></div>
      <p class="muted">Tusome AI test accounts</p>
      <label>Username<input v-model="username" autocomplete="username" required autofocus /></label>
      <label>Password<input v-model="password" type="password" autocomplete="current-password" required /></label>
      <p v-if="error" class="error">{{ error }}</p>
      <button class="primary" :disabled="busy">{{ busy ? 'Signing in...' : 'Sign in' }}</button>
      <template v-if="tusomeUrl">
        <div class="or-line"><span>or</span></div>
        <a class="tusome-btn" :href="tusomeUrl">Sign in with your Tusome account</a>
      </template>
    </form>
  </div>
</template>
