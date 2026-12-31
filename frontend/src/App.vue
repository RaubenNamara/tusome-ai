<script setup lang="ts">
import { useRoute, useRouter } from 'vue-router'
import AskDialog from './components/AskDialog.vue'
import { computed, watch } from 'vue'
import { auth, clearSession, embedded, ROLE_LABEL } from './lib/api'
import { assistant, loadAssistant } from './lib/assistant'
import { tellParent } from './lib/parent'
import { theme, toggleDark } from './lib/theme'

const route = useRoute()
const router = useRouter()
// The chat screen has everything in its side bar (like other chat apps): no top bar there.
const onChat = computed(() => route.path === '/' || route.path.startsWith('/c/'))

// Which assistant (Akili, Hekima, Kiongozi, Busara) comes from the user's role on the server.
watch(
  () => auth.user?.id,
  (id) => (id ? loadAssistant() : (assistant.info = null)),
  { immediate: true },
)

// Inside Tusome: tell the page around this frame once the assistant is on screen, so it can stop
// its "Opening..." and show the frame (the sign-in steps before it are never seen).
let told = false
watch(
  () => [auth.user?.id, route.path] as const,
  ([id, path]) => {
    if (told || !id || !embedded.on || ['/sso', '/login', '/tutor'].includes(path)) return
    told = true
    tellParent('ready')
  },
  { immediate: true },
)

function signOut() {
  clearSession()
  router.push('/login')
}
</script>

<template>
  <div class="shell" :class="{ embedded: embedded.on, 'chat-route': onChat }">
    <!-- Inside Tusome: only a slim bar with the assistant's name (Tusome's own bar is above it). -->
    <header v-if="auth.user && embedded.on && !onChat && route.path !== '/sso' && route.path !== '/tutor'" class="topbar slim">
      <nav>
        <RouterLink to="/" :class="{ on: route.path === '/' || route.path.startsWith('/c/') }">{{ assistant.info?.name ?? 'Assistant' }}</RouterLink>
        <RouterLink v-if="auth.user.can_dashboard" to="/admin" :class="{ on: route.path === '/admin' }">Dashboard</RouterLink>
      </nav>
    </header>
    <header v-else-if="auth.user && !onChat && route.path !== '/login' && route.path !== '/sso' && route.path !== '/tutor'" class="topbar">
      <RouterLink to="/" class="brand">Tusome <span>AI</span></RouterLink>
      <nav>
        <RouterLink to="/" :class="{ on: route.path === '/' || route.path.startsWith('/c/') }">{{ assistant.info?.name ?? 'Assistant' }}</RouterLink>
      </nav>
      <div class="who">
        <RouterLink to="/account" class="name" title="Your account">{{ auth.user.full_name }}</RouterLink>
        <span class="role-chip" :data-role="auth.user.role">{{ ROLE_LABEL[auth.user.role] }}</span>
        <button class="theme-btn" :title="theme.dark ? 'Switch to light' : 'Switch to dark'" :aria-label="theme.dark ? 'Switch to light' : 'Switch to dark'" @click="toggleDark">
          <svg v-if="theme.dark" viewBox="0 0 24 24" width="17" height="17" aria-hidden="true"><circle cx="12" cy="12" r="4" fill="none" stroke="currentColor" stroke-width="1.8"/><path d="M12 2.5v2M12 19.5v2M2.5 12h2M19.5 12h2M5.3 5.3l1.4 1.4M17.3 17.3l1.4 1.4M5.3 18.7l1.4-1.4M17.3 6.7l1.4-1.4" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/></svg>
          <svg v-else viewBox="0 0 24 24" width="17" height="17" aria-hidden="true"><path d="M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5z" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/></svg>
        </button>
        <button class="link" @click="signOut">Sign out</button>
      </div>
    </header>
    <main class="content">
      <RouterView />
    </main>
    <AskDialog />
  </div>
</template>
