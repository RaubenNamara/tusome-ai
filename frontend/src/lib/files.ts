import { api, auth } from './api'

export type FileFormat = 'docx' | 'pdf' | 'xlsx' | 'pptx' | 'png'

export interface MadeFile {
  id: number
  format: FileFormat
  kind: 'document' | 'chart' | 'image'
  template: string | null
  title: string
  size: number
  created_at: string
  download: string
}

export const FORMAT_LABEL: Record<FileFormat, string> = {
  docx: 'Word',
  pdf: 'PDF',
  xlsx: 'Excel',
  pptx: 'PowerPoint',
  png: 'Image',
}

async function fetchBlob(url: string): Promise<{ blob: Blob; name: string }> {
  const r = await fetch(url, { headers: { Authorization: `Bearer ${auth.token}` } }).catch(() => {
    throw new Error('No connection to Tusome AI. Check your internet, then try again.')
  })
  if (!r.ok) throw new Error(r.status === 404 ? 'This file is no longer here.' : 'Could not get the file. Try again in a minute.')
  const cd = r.headers.get('Content-Disposition') ?? ''
  const name = decodeURIComponent(cd.match(/filename\*=utf-8''([^;]+)/i)?.[1] ?? cd.match(/filename="?([^";]+)"?/)?.[1] ?? 'file')
  return { blob: await r.blob(), name }
}

/** Downloads a file the signed-in user owns (the link needs the token). */
export async function downloadFile(f: MadeFile) {
  const { blob, name } = await fetchBlob(f.download)
  const a = document.createElement('a')
  a.href = URL.createObjectURL(blob)
  a.download = name
  document.body.appendChild(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(a.href), 10_000)
}

/** An object URL for showing an image file in the page. */
export async function imageUrl(f: MadeFile): Promise<string> {
  const { blob } = await fetchBlob(`${f.download}?inline=true`)
  return URL.createObjectURL(blob)
}

export async function exportAnswer(messageId: number, format: Exclude<FileFormat, 'png'>) {
  const f = await api<MadeFile>(`/api/messages/${messageId}/export`, { method: 'POST', body: JSON.stringify({ format }) })
  await downloadFile(f)
  return f
}

export function prettySize(n: number) {
  return n < 1024 ? `${n} B` : n < 1024 * 1024 ? `${Math.round(n / 1024)} KB` : `${(n / 1024 / 1024).toFixed(1)} MB`
}
