<script setup lang="ts">
import BackLink from '../components/BackLink.vue'
import { computed, onMounted, reactive, ref } from 'vue'
import { api, auth, ROLE_LABEL, type Role, type User } from '../lib/api'

const users = ref<User[]>([])
const filter = ref<'all' | Role>('all')
const error = ref('')
const notice = ref('')
const form = reactive({ username: '', full_name: '', role: 'student' as Role, password: '' })

const roles: Role[] = ['student', 'teacher', 'hod', 'admin']
const shown = computed(() => users.value.filter((u) => filter.value === 'all' || u.role === filter.value))

async function load() {
  users.value = await api<User[]>('/api/admin/users')
}

async function create() {
  error.value = notice.value = ''
  try {
    const u = await api<User>('/api/admin/users', { method: 'POST', body: JSON.stringify(form) })
    notice.value = `Created ${u.full_name} (${ROLE_LABEL[u.role]})`
    Object.assign(form, { username: '', full_name: '', password: '' })
    await load()
  } catch (e) {
    error.value = e instanceof Error ? e.message : 'Could not create user'
  }
}

async function update(u: User, change: Partial<User> & { password?: string }) {
  error.value = notice.value = ''
  try {
    await api(`/api/admin/users/${u.id}`, { method: 'PATCH', body: JSON.stringify(change) })
    await load()
  } catch (e) {
    error.value = e instanceof Error ? e.message : 'Could not update user'
    await load()
  }
}

function resetPassword(u: User) {
  const pw = prompt(`New password for ${u.full_name} (at least 8 characters)`)
  if (pw) update(u, { password: pw }).then(() => (notice.value = `Password reset for ${u.full_name}`))
}

onMounted(load)
</script>

<template>
  <div class="page">
    <BackLink />
    <h1>Users</h1>
    <form class="card form-row" @submit.prevent="create">
      <label>Username<input v-model="form.username" required minlength="3" pattern="[A-Za-z0-9_.\-]+" /></label>
      <label>Full name<input v-model="form.full_name" required minlength="2" /></label>
      <label>Role
        <select v-model="form.role"><option v-for="r in roles" :key="r" :value="r">{{ ROLE_LABEL[r] }}</option></select>
      </label>
      <label>Password<input v-model="form.password" type="password" required minlength="8" autocomplete="new-password" /></label>
      <button class="primary">Add user</button>
    </form>
    <p v-if="error" class="error">{{ error }}</p>
    <p v-if="notice" class="ok">{{ notice }}</p>

    <div class="toolbar">
      <select v-model="filter">
        <option value="all">All roles ({{ users.length }})</option>
        <option v-for="r in roles" :key="r" :value="r">{{ ROLE_LABEL[r] }}</option>
      </select>
    </div>
    <table class="table">
      <thead><tr><th>Name</th><th>Username</th><th>Role</th><th>Status</th><th></th></tr></thead>
      <tbody>
        <tr v-for="u in shown" :key="u.id" :class="{ inactive: !u.is_active }">
          <td>{{ u.full_name }}</td>
          <td>{{ u.username }}</td>
          <td>
            <select :value="u.role" :disabled="u.id === auth.user?.id" @change="update(u, { role: ($event.target as HTMLSelectElement).value as Role })">
              <option v-for="r in roles" :key="r" :value="r">{{ ROLE_LABEL[r] }}</option>
            </select>
          </td>
          <td>{{ u.is_active ? 'Active' : 'Deactivated' }}</td>
          <td class="actions">
            <button class="link" @click="resetPassword(u)">Reset password</button>
            <button v-if="u.id !== auth.user?.id" class="link" @click="update(u, { is_active: !u.is_active })">
              {{ u.is_active ? 'Deactivate' : 'Activate' }}
            </button>
          </td>
        </tr>
      </tbody>
    </table>
  </div>
</template>
