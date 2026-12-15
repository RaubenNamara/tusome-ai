import { reactive } from 'vue'
import { api } from './api'

export interface AssistantInfo {
  key: 'akili' | 'hekima' | 'kiongozi' | 'busara'
  name: string
  meaning: string
  audience: string
  tagline: string
  color: string
  can: string[]
}

/** The assistant for the signed-in user's role (decided by the server). */
export const assistant = reactive<{ info: AssistantInfo | null }>({ info: null })

export async function loadAssistant() {
  try {
    assistant.info = await api<AssistantInfo>('/api/conversations/assistant')
  } catch {
    assistant.info = null
  }
}
