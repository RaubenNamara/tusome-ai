<script setup lang="ts">
import BackLink from '../components/BackLink.vue'
import { computed, onMounted, reactive, ref } from 'vue'
import { api, auth, ROLE_LABEL, type Role, type User } from '../lib/api'
import { askText, sure } from '../lib/ask'

// The Tusome team manages accounts here. A school's administrator sees the people of their own
// school and can stop or allow their use of the assistant; names, roles and passwords come from
// Tusome itself, so there is nothing to type (the server refuses it too: routers/admin.py).
const team = computed(() => !!auth.user?.can_dashboard)
const users = ref<User[]>([])
const loaded = ref(false)
const filter = ref<'all' | Role>('all')
const search = ref('')
const adding = ref(false)
const error = ref('')
const notice = ref('')
const form = reactive({ username: '', full_name: '', role: 'student' as Role, password: '' })

const roles: Role[] = ['student', 'teacher', 'hod', 'admin']
const count = (r: Role) => users.value.filter((u) => u.role === r).length
const shown = computed(() => {
  const q = search.value.trim().toLowerCase()
  return users.value.filter(
    (u) => (filter.value === 'all' || u.role === filter.value) && (!q || `${u.full_name} ${u.username}`.toLowerCase().includes(q)),
  )
})
// a big school has over a thousand learners: show some, and more when asked
const limit = ref(60)
const initials = (n: string) => n.split(/\s+/).filter(Boolean).slice(0, 2).map((x) => x[0]!.toUpperCase()).join('')

async function load() {
  try {
    users.value = await api<User[]>('/api/admin/users')
  } catch (e) {
    error.value = e instanceof Error ? e.message : 'Could not load the accounts'
  } finally {
    loaded.value = true
  }
}

async function create() {
  error.value = notice.value = ''
  try {
    const u = await api<User>('/api/admin/users', { method: 'POST', body: JSON.stringify(form) })
    notice.value = `Created ${u.full_name} (${ROLE_LABEL[u.role]})`
    Object.assign(form, { username: '', full_name: '', password: '' })
    adding.value = false
    await load()
  } catch (e) {
    error.value = e instanceof Error ? e.message : 'Could not create the account'
  }
}

async function update(u: User, change: Partial<User> & { password?: string }, done: string) {
  error.value = notice.value = ''
  try {
    await api(`/api/admin/users/${u.id}`, { method: 'PATCH', body: JSON.stringify(change) })
    notice.value = done
  } catch (e) {
    error.value = e instanceof Error ? e.message : 'Could not change the account'
  }
  await load()
}

async function resetPassword(u: User) {
  const pw = await askText(`New password for ${u.full_name}`, '', { text: 'At least 8 characters.', password: true, minlength: 8, yes: 'Reset password' })
  if (pw) update(u, { password: pw }, `Password reset for ${u.full_name}`)
}

async function toggle(u: User) {
  if (u.is_active && !(await sure(`Stop ${u.full_name} from using the assistant?`, 'Their chats and files are kept. You can allow them again at any time.', 'Stop access'))) return
  update(u, { is_active: !u.is_active }, u.is_active ? `${u.full_name} can no longer use the assistant` : `${u.full_name} can use the assistant again`)
}

onMounted(load)
</script>

<template>
  <div class="page">
    <BackLink />
    <div class="page-head">
      <div>
        <h1>Users</h1>
        <p class="muted">{{ team ? 'Every account on Tusome AI.' : 'People of your school who have opened the assistant. Their names and passwords are managed in Tusome.' }}</p>
      </div>
      <button v-if="team" class="secondary" :aria-expanded="adding" @click="adding = !adding">{{ adding ? 'Close' : 'Add user' }}</button>
    </div>

    <form v-if="team && adding" class="card form-row" @submit.prevent="create">
      <label>Username<input v-model="form.username" required minlength="3" pattern="[A-Za-z0-9_.\-]+" autocomplete="off" /></label>
      <label>Full name<input v-model="form.full_name" required minlength="2" autocomplete="off" /></label>
      <label>Role
        <select v-model="form.role"><option v-for="r in roles" :key="r" :value="r">{{ ROLE_LABEL[r] }}</option></select>
      </label>
      <label>Password<input v-model="form.password" type="password" required minlength="8" autocomplete="new-password" /></label>
      <button class="primary">Add user</button>
    </form>
    <p v-if="error" class="error" role="alert">{{ error }}</p>
    <p v-if="notice" class="ok" role="status">{{ notice }}</p>

    <div class="people-bar">
      <input v-model="search" type="search" placeholder="Search a name or username" aria-label="Search a name or username" />
      <div class="tabs" role="group" aria-label="Show">
        <button :class="{ on: filter === 'all' }" :aria-pressed="filter === 'all'" @click="filter = 'all'">All ({{ users.length }})</button>
        <button v-for="r in roles.filter(count)" :key="r" :class="{ on: filter === r }" :aria-pressed="filter === r" @click="filter = r">{{ ROLE_LABEL[r] }} ({{ count(r) }})</button>
      </div>
    </div>

    <p v-if="!loaded" class="muted" role="status">Loading the accounts…</p>
    <div v-else-if="!shown.length" class="card people-none">
      <p class="muted">{{ users.length ? 'Nobody matches your search.' : error ? 'The accounts did not load.' : 'Nobody has opened the assistant yet.' }}</p>
      <button v-if="error" class="secondary" @click="error = ''; load()">Try again</button>
    </div>
    <ul v-else class="people">
      <li v-for="u in shown.slice(0, limit)" :key="u.id" class="card person" :class="{ inactive: !u.is_active }">
        <span class="person-badge" aria-hidden="true">{{ initials(u.full_name) }}</span>
        <div class="person-text">
          <b>{{ u.full_name }}</b>
          <span class="muted small">{{ u.username }}</span>
          <span class="person-tags">
            <span class="role-chip" :data-role="u.role">{{ ROLE_LABEL[u.role] }}</span>
            <span v-if="!u.is_active" class="person-off">Stopped</span>
          </span>
        </div>
        <div class="person-actions">
          <select v-if="team && u.id !== auth.user?.id" :value="u.role" :aria-label="`Role of ${u.full_name}`" @change="update(u, { role: ($event.target as HTMLSelectElement).value as Role }, `Changed the role of ${u.full_name}`)">
            <option v-for="r in roles" :key="r" :value="r">{{ ROLE_LABEL[r] }}</option>
          </select>
          <button v-if="team" class="link" @click="resetPassword(u)">Reset password</button>
          <button v-if="u.id !== auth.user?.id" class="link" @click="toggle(u)">{{ u.is_active ? 'Stop access' : 'Allow access' }}</button>
          <span v-else class="muted small">This is you</span>
        </div>
      </li>
    </ul>
    <button v-if="shown.length > limit" class="secondary people-more" @click="limit += 120">Show more ({{ shown.length - limit }} left)</button>
  </div>
</template>

<style scoped>
.people-bar { display: flex; flex-wrap: wrap; align-items: center; gap: 12px; margin: 14px 0; }
.people-bar input { flex: 1 1 220px; max-width: 340px; }
.people-bar .tabs { flex-wrap: wrap; margin: 0; }
.people { list-style: none; margin: 0; padding: 0; display: grid; gap: 12px; grid-template-columns: repeat(auto-fill, minmax(min(100%, 300px), 1fr)); }
.person { display: grid; grid-template-columns: auto 1fr; gap: 4px 12px; align-content: start; margin: 0; padding: 16px; }
.person.inactive .person-badge, .person.inactive .person-text > b { opacity: 0.55; }
.person-badge { width: 42px; height: 42px; border-radius: 14px; display: grid; place-items: center; background: var(--clay-brand); box-shadow: var(--clay-brand-shadow); color: #fff; font-weight: 700; font-size: 14px; }
.person-text { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.person-text b, .person-text .small { overflow-wrap: anywhere; }
.person-tags { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; margin-top: 4px; }
.person-off { font-size: 12px; font-weight: 600; color: var(--danger); }
.person-actions { grid-column: 1 / -1; display: flex; flex-wrap: wrap; align-items: center; gap: 6px 14px; margin-top: 8px; padding-top: 10px; border-top: 1px solid var(--line); }
.people-none { text-align: center; }
.people-more { display: block; margin: 16px auto 0; }
</style>
