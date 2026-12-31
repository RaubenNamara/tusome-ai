<script setup lang="ts">
import BackLink from '../components/BackLink.vue'
import { ref } from 'vue'
import { api, auth, ROLE_LABEL, setSession, type User } from '../lib/api'

const current = ref('')
const next = ref('')
const repeat = ref('')
const msg = ref('')
const error = ref('')

async function change() {
  msg.value = ''
  error.value = ''
  if (next.value !== repeat.value) {
    error.value = 'The new passwords do not match'
    return
  }
  try {
    const r = await api<{ token: string; user: User }>('/api/auth/password', {
      method: 'POST',
      body: JSON.stringify({ current_password: current.value, new_password: next.value }),
    })
    setSession(r.token, r.user)
    current.value = next.value = repeat.value = ''
    msg.value = 'Password changed. Other devices have been signed out.'
  } catch (e) {
    error.value = e instanceof Error ? e.message : 'Could not change password'
  }
}
</script>

<template>
  <div class="page narrow">
    <BackLink />
    <h1>Account</h1>
    <div class="card">
      <dl class="facts">
        <dt>Name</dt><dd>{{ auth.user?.full_name }}</dd>
        <dt>Username</dt><dd>{{ auth.user?.username }}</dd>
        <dt>Role</dt><dd>{{ auth.user ? ROLE_LABEL[auth.user.role] : '' }}</dd>
      </dl>
    </div>
    <p v-if="auth.user?.from_tusome" class="card muted">You sign in with your Tusome account. To change your password, open Settings in Tusome.</p>
    <form v-else class="card" @submit.prevent="change">
      <h3>Change password</h3>
      <label>Current password<input v-model="current" type="password" autocomplete="current-password" required /></label>
      <label>New password (at least 8 characters)<input v-model="next" type="password" minlength="8" autocomplete="new-password" required /></label>
      <label>Repeat new password<input v-model="repeat" type="password" minlength="8" autocomplete="new-password" required /></label>
      <p v-if="error" class="error" role="alert">{{ error }}</p>
      <p v-if="msg" class="ok" role="status">{{ msg }}</p>
      <button class="primary">Change password</button>
    </form>
  </div>
</template>
