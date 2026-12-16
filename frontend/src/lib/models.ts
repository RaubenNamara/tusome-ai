import { reactive } from 'vue'
import { api } from './api'

/** A model people can choose under the message box (named by the school's admin). */
export interface ModelChoice {
  key: string
  name: string
  description: string
  default: boolean
  available?: boolean
  loaded?: boolean
}

// v2 (2026-12-16): everyone starts on the school's default again (Swift); an older pick is not kept
const KEY = 'tusome_ai_model_v2'

export const models = reactive<{ list: ModelChoice[]; picked: string | null }>({
  list: [],
  picked: localStorage.getItem(KEY),
})

export async function loadModels() {
  try {
    models.list = await api<ModelChoice[]>('/api/models')
  } catch {
    return
  }
  // A pick that was switched off (or never made) falls back to the school's default.
  if (!models.list.some((m) => m.key === models.picked)) {
    models.picked = models.list.find((m) => m.default)?.key ?? models.list[0]?.key ?? null
  }
}

export function pickModel(key: string) {
  models.picked = key
  localStorage.setItem(KEY, key)
}

export function pickedModel(): ModelChoice | undefined {
  return models.list.find((m) => m.key === models.picked)
}
