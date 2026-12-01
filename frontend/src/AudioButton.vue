<script lang="ts">
// Only one button can play at a time, including device speech in reading passages.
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
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";
import Icon from "./Icon.vue";
const props = defineProps<{
  english: string;
  label: string;
}>();
const error = ref("");
const playback = ref<"idle" | "playing" | "paused">("idle");
const actionLabel = computed(() =>
  playback.value === "playing"
    ? `暂停${props.label}`
    : playback.value === "paused"
      ? `继续${props.label}`
      : props.label,
);
// Web Speech exposes voice names and languages, but no gender field.
const femaleVoiceName =
  /\b(?:female|serena|kate|martha|stephanie|flo|sandy|shelley|hazel|sonia|libby|maisie|samantha|karen|moira|fiona|tessa|tara|victoria|allison|ava|susan|zoe|aria|jenny|zira|michelle|emma|olivia|natasha|clara)\b/i;
function isBritish(voice: SpeechSynthesisVoice) {
  return /^en[-_]gb$/i.test(voice.lang);
}

function learningVoicePriority(voice: SpeechSynthesisVoice) {
  const accent = isBritish(voice) ? 3 : 0;
  // Chrome on macOS exposes the Eloquence voices by their display names.
  if (/\b(?:eloquence|flo|sandy|shelley)\b/i.test(`${voice.name} ${voice.voiceURI}`)) {
    return accent;
  }
  const quality = /\b(?:premium|enhanced|natural|neural)\b/i.test(voice.name) ? 10 : 4;
  const preferred = /\bkaren\b/i.test(voice.name) ? 2 : /\bsamantha\b/i.test(voice.name) ? 1 : 0;
  return quality + accent + preferred;
}

let active: HTMLAudioElement | SpeechSynthesisUtterance | null = null;
let firstClick: { at: number; startedPlayback: boolean } | undefined;
let pendingResume: number | undefined;
const doubleClickMs = 350;
onMounted(() => window.speechSynthesis?.getVoices());
function finish() {
  window.clearTimeout(pendingResume);
  pendingResume = undefined;
  firstClick = undefined;
  active = null;
  playback.value = "idle";
  stopCurrent = undefined;
}
function stop() {
  if (!active) return;
  const previous = active;
  finish();
  if (previous instanceof HTMLAudioElement) {
    previous.pause();
    previous.removeAttribute("src");
    previous.load();
  } else {
    speechSynthesis.cancel();
    if (speechSynthesis.paused) speechSynthesis.resume();
  }
}
function startPlayback(source: NonNullable<typeof active>) {
  stopCurrent?.();
  active = source;
  stopCurrent = stop;
  playback.value = "playing";
}
function clipFailed(audio: HTMLAudioElement) {
  if (active !== audio) return;
  stop();
  error.value = "音频暂时无法播放，请重试。";
}
function playClip(audio: HTMLAudioElement) {
  void audio.play().catch((failure: unknown) => {
    if (!(failure instanceof DOMException && failure.name === "AbortError")) clipFailed(audio);
  });
}
function start() {
  error.value = "";
  if (!props.english.trim() || /[\u3400-\u9fff]/.test(props.english)) {
    error.value = "缺少可朗读的英文内容。";
    return;
  }
  const clip = recordedClip(props.english);
  if (clip) {
    const audio = new Audio(clip);
    audio.onended = () => {
      if (active === audio) finish();
    };
    audio.onerror = () => clipFailed(audio);
    startPlayback(audio);
    playClip(audio);
    return;
  }
  if (!window.speechSynthesis || typeof window.SpeechSynthesisUtterance !== "function") {
    error.value = "此浏览器不支持英语朗读。";
    return;
  }
  const voice = speechSynthesis.getVoices()
    .filter((voice) => voice.localService && /^en(?:[-_]|$)/i.test(voice.lang))
    .sort((a, b) =>
      Number(femaleVoiceName.test(b.name)) - Number(femaleVoiceName.test(a.name)) ||
      learningVoicePriority(b) - learningVoicePriority(a),
    )[0];
  if (!voice) {
    error.value = "暂无本地英语语音，请在设备设置中安装后重试。";
    return;
  }
  const u = new SpeechSynthesisUtterance(props.english);
  startPlayback(u);
  if (speechSynthesis.paused) speechSynthesis.resume();
  u.voice = voice;
  u.lang = voice.lang.replace("_", "-");
  u.rate = 0.98;
  u.onend = () => {
    if (active === u) finish();
  };
  u.onerror = (e) => {
    if (active === u) {
      finish();
      if (!["canceled", "interrupted"].includes(e.error))
        error.value = "无法播放，请检查设备的英文语音设置。";
    }
  };
  speechSynthesis.speak(u);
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
    if (active instanceof HTMLAudioElement) active.pause();
    else speechSynthesis.pause();
    return;
  }
  // A second tap should restart without briefly reading from the old position.
  pendingResume = window.setTimeout(() => {
    pendingResume = undefined;
    firstClick = undefined;
    playback.value = "playing";
    if (active instanceof HTMLAudioElement) playClip(active);
    else speechSynthesis.resume();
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
    <small v-if="error" role="status">{{ error }}</small>
  </span>
</template>
