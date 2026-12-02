<script lang="ts">
// Only one button can play at a time, even when the article is still loading.
let stopCurrent: (() => void) | undefined;
const recordedClips = new Set(document.getElementById("pronunciation-clips")?.textContent?.split(" "));

function recordedClip(text: string) {
  if (!recordedClips.size) return;
  // Match the deploy-time FNV-1a key without waiting for an async hash in a tap handler.
  let key = 0xcbf29ce484222325n;
  for (const byte of new TextEncoder().encode(text)) {
    key = BigInt.asUintN(64, (key ^ BigInt(byte)) * 0x100000001b3n);
  }
  const id = key.toString(16).padStart(16, "0");
  if (recordedClips.has(id)) return `/pronunciation/cori/${id}.mp3`;
}
</script>

<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from "vue";
import Icon from "./Icon.vue";
import { playBrowserSpeech } from "./browserSpeech";
const props = defineProps<{
  english: string;
  label: string;
}>();
const error = ref("");
const loading = ref(false);
const playback = ref<"idle" | "playing" | "paused">("idle");
const actionLabel = computed(() =>
  playback.value === "playing"
    ? `暂停${props.label}`
    : playback.value === "paused"
      ? `继续${props.label}`
      : props.label,
);
let active: ReturnType<typeof playBrowserSpeech> | undefined;
let firstClick: { at: number; startedPlayback: boolean } | undefined;
let pendingResume: number | undefined;
const doubleClickMs = 350;
function stop() {
  if (!active) return;
  const previous = active;
  window.clearTimeout(pendingResume);
  pendingResume = undefined;
  firstClick = undefined;
  active = undefined;
  playback.value = "idle";
  loading.value = false;
  stopCurrent = undefined;
  previous.dispose();
}
function start() {
  error.value = "";
  if (!props.english.trim() || /[\u3400-\u9fff]/.test(props.english)) {
    error.value = "缺少可朗读的英文内容。";
    return;
  }
  stopCurrent?.();
  let source: NonNullable<typeof active>;
  const ended = () => { if (active === source) stop(); };
  const failed = () => {
    if (active !== source) return;
    stop();
    error.value = clip ? "音频暂时无法播放，请重试。" : "全文语音暂时无法播放，请重试或刷新页面。";
  };
  const clip = recordedClip(props.english);
  if (clip) {
    const audio = new Audio(clip);
    audio.onended = ended;
    audio.onerror = failed;
    source = {
      pause: () => audio.pause(),
      resume: () => {
        void audio.play().catch((cause: unknown) => {
          if (!(cause instanceof DOMException && cause.name === "AbortError")) failed();
        });
      },
      dispose() {
        audio.pause();
        audio.removeAttribute("src");
        audio.load();
      },
    };
  } else {
    if (typeof AudioContext !== "function" || typeof DecompressionStream !== "function") {
      error.value = "此浏览器不支持全文朗读。";
      return;
    }
    source = playBrowserSpeech(props.english, () => {
      if (active === source) loading.value = false;
    }, ended, failed);
    loading.value = true;
  }
  active = source;
  stopCurrent = stop;
  playback.value = "playing";
  if (clip) source.resume();
}
function toggle(event: MouseEvent) {
  const previous = firstClick;
  firstClick = undefined;
  window.clearTimeout(pendingResume);
  pendingResume = undefined;
  if (previous && event.timeStamp - previous.at <= doubleClickMs) {
    if (!previous.startedPlayback) start();
    return;
  }
  if (playback.value === "idle") {
    // Start within the gesture so Safari can authorize speech on the first tap.
    start();
    if (active) firstClick = { at: event.timeStamp, startedPlayback: true };
    return;
  }
  firstClick = { at: event.timeStamp, startedPlayback: false };
  if (playback.value === "playing") {
    playback.value = "paused";
    active?.pause();
    return;
  }
  // A second tap should restart without briefly reading from the old position.
  pendingResume = window.setTimeout(() => {
    pendingResume = undefined;
    firstClick = undefined;
    playback.value = "playing";
    active?.resume();
  }, doubleClickMs);
}
watch(() => props.english, stop);
onBeforeUnmount(stop);
</script>
<template>
  <span class="audio">
    <button
      type="button"
      class="sound"
      :aria-label="actionLabel"
      :title="`${actionLabel}（双击从头播放）`"
      @click="toggle"
      @keydown.enter="$event.repeat && $event.preventDefault()"
    >
      <Icon :name="playback === 'playing' ? 'pause' : playback === 'paused' ? 'play' : 'volume'" />
    </button>
    <small v-if="error || loading" role="status">{{ error || "正在准备朗读…" }}</small>
  </span>
</template>
