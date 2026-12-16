<script setup lang="ts">
import BackLink from '../components/BackLink.vue'
import { onMounted, ref } from 'vue'
import { api } from '../lib/api'
import { downloadFile, FORMAT_LABEL, prettySize, type MadeFile } from '../lib/files'

const files = ref<MadeFile[]>([])
const error = ref('')

async function load() {
  files.value = await api<MadeFile[]>('/api/files')
}

async function remove(f: MadeFile) {
  if (!confirm(`Delete "${f.title}"?`)) return
  await api(`/api/files/${f.id}`, { method: 'DELETE' })
  await load()
}

async function get(f: MadeFile) {
  error.value = ''
  try {
    await downloadFile(f)
  } catch (e) {
    error.value = e instanceof Error ? e.message : 'Download failed'
  }
}

onMounted(load)
</script>

<template>
  <div class="page">
    <BackLink />
    <div class="page-head">
      <div>
        <h1>My files</h1>
        <p class="muted">Everything Tusome AI has made for you. Only you can see these.</p>
      </div>
      <RouterLink to="/create" class="primary-link">Create something</RouterLink>
    </div>
    <p v-if="error" class="error">{{ error }}</p>
    <table v-if="files.length" class="table">
      <thead><tr><th>Type</th><th>Title</th><th>Made</th><th>Size</th><th></th></tr></thead>
      <tbody>
        <tr v-for="f in files" :key="f.id">
          <td><span class="fmt-badge" :data-fmt="f.format">{{ f.kind === 'chart' ? 'Chart' : FORMAT_LABEL[f.format] }}</span></td>
          <td>{{ f.title }}</td>
          <td class="muted">{{ new Date(f.created_at).toLocaleString() }}</td>
          <td class="muted">{{ prettySize(f.size) }}</td>
          <td class="actions">
            <button class="link" @click="get(f)">Download</button>
            <button class="link" @click="remove(f)">Delete</button>
          </td>
        </tr>
      </tbody>
    </table>
    <div v-else class="card empty-result">
      <p class="muted">No files yet. Use Create, or Save as under any answer.</p>
    </div>
  </div>
</template>
