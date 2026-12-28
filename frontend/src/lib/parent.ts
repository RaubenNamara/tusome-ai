import { api } from './api'

/**
 * Messages to the Tusome page this app is framed in (never to anyone else): only the addresses
 * Tusome AI is set up to trust (/api/auth/tusome "origins") receive them.
 */
let origins: Promise<string[]> | null = null

export function tellParent(type: 'ready' | 'close' | 'send-questions', data: Record<string, unknown> = {}) {
  if (window.parent === window) return
  origins ??= api<{ origins: string[] }>('/api/auth/tusome').then((r) => r.origins ?? []).catch(() => [])
  origins.then((list) => {
    for (const o of list) window.parent.postMessage({ ...data, source: 'tusome-ai', type }, o)
  })
}

/**
 * Multiple-choice questions the AI wrote, handed to Tusome: it opens a new assessment with them in
 * its "Import questions" box, where the teacher checks each one before anything is added.
 */
export function sendQuestionsToTusome(title: string, text: string) {
  tellParent('send-questions', { title: title.slice(0, 200), text: text.slice(0, 60000) })
}
