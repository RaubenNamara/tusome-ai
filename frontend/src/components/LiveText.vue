<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { lineKind, type LineKind, type LiveSentence, type LiveSpeech } from '../lib/liveSpeech'
import { mathDisplay } from '../lib/mathText'

// Text being spoken as it is written: finished sentences (the one being
// spoken highlighted), then the part still being written, in grey. The
// answer keeps its shape while it is written: headings, numbered points and
// bullets each start their own line, as they will in the finished answer.
const props = defineProps<{ live: LiveSpeech; text: string }>()
const root = ref<HTMLElement | null>(null)

const tailRaw = computed(() => props.text.slice(props.live.state.used))
const tail = computed(() =>
  mathDisplay(tailRaw.value)
    .replace(/\*\*|`|^\s*#+\s*/gm, '')
    .replace(/^\s*[-*•]\s+/gm, '')
    .replace(/\s+/g, ' ')
    .trim(),
)

interface Line {
  kind: LineKind | 'lead'
  items: { s: LiveSentence; i: number }[]
}

/** Sentences grouped into the lines of the answer. */
const lines = computed<Line[]>(() => {
  const out: Line[] = []
  props.live.state.sentences.forEach((s, i) => {
    const kind: LineKind | 'lead' | undefined = s.lead ? 'lead' : s.line
    if (kind || !out.length) out.push({ kind: kind ?? 'para', items: [] })
    out[out.length - 1].items.push({ s, i })
  })
  return out
})

/** The label a word's meaning starts each line with (documents.py WORD_LAYOUT), kept bold as it is read. */
function label(line: Line, i: number, text: string): string {
  return line.items[0].i === i ? (/^(Meaning|On this page|Example):/.exec(text)?.[0] ?? '') : ''
}

/** Whether the part still being written starts a line of its own, and what kind. */
const tailLine = computed<LineKind | null>(() => {
  const used = props.live.state.used
  const starts = used === 0 || props.text[used - 1] === '\n' || /^\n/.test(tailRaw.value)
  return starts && tail.value ? lineKind(tailRaw.value) : null
})

watch(
  () => props.live.state.current,
  (i) =>
    nextTick(() =>
      root.value?.querySelector<HTMLElement>(`[data-i="${i}"]`)?.scrollIntoView({ block: 'nearest', behavior: 'smooth' }),
    ),
)
</script>

<template>
  <div ref="root" class="spoken live">
    <div v-for="(line, n) in lines" :key="n" class="lt-line" :class="`lt-${line.kind}`">
      <template v-for="{ s, i } in line.items" :key="i">
        <span
          :data-i="i"
          class="sentence"
          :class="{
            now: i === live.state.current && (live.state.playing || live.state.paused),
            done: i < live.state.current,
            queued: s.status === 'pending',
            lead: s.lead,
          }"
          @click="live.seek(i)"
          ><strong v-if="label(line, i, s.text)">{{ label(line, i, s.text) }}</strong>{{ s.text.slice(label(line, i, s.text).length) }}</span
        >{{ ' ' }}
      </template>
      <template v-if="n === lines.length - 1 && !tailLine">
        <span v-if="tail" class="writing">{{ tail }}</span>
        <span v-if="!live.state.finalized" class="caret"></span>
      </template>
    </div>
    <div v-if="tailLine || !lines.length" class="lt-line" :class="`lt-${tailLine ?? 'para'}`">
      <span v-if="tail" class="writing">{{ tail }}</span>
      <span v-if="!live.state.finalized" class="caret"></span>
    </div>
  </div>
</template>
