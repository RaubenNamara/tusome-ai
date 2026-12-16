import { api } from './api'

/**
 * Messages to the Tusome page this app is framed in (never to anyone else): only the addresses
 * Tusome AI is set up to trust (/api/auth/tusome "origins") receive them.
 */
let origins: Promise<string[]> | null = null

export function tellParent(type: 'ready' | 'close') {
  if (window.parent === window) return
  origins ??= api<{ origins: string[] }>('/api/auth/tusome').then((r) => r.origins ?? []).catch(() => [])
  origins.then((list) => {
    for (const o of list) window.parent.postMessage({ source: 'tusome-ai', type }, o)
  })
}
