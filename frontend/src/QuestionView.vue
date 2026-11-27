<script setup lang="ts">
import { ref, watch } from "vue";
import Icon from "./Icon.vue";
import type { Question } from "./model";
const props = defineProps<{
  q: Question;
  busy?: boolean;
  review?: boolean;
  nextLabel?: string;
}>();
const emit = defineEmits<{ answer: [value: string]; next: [] }>();
const input = ref("");
const actionButton = ref<HTMLButtonElement>();
watch(
  [() => props.q.id, () => props.q.response],
  ([, response]) => (input.value = response ?? ""),
  { immediate: true },
);
watch(
  () => !props.busy && !props.review && props.q.response !== null,
  (answered) => {
    if (answered) actionButton.value?.focus({ preventScroll: true });
  },
  { flush: "post" },
);

function submit() {
  if (props.busy || props.review) return;
  if (props.q.response !== null) emit("next");
  else if (input.value.trim()) emit("answer", input.value);
}
</script>
<template>
  <section class="question">
    <h3>{{ q.prompt }}</h3>
    <form
      class="question-form"
      @submit.prevent="submit"
      @keydown.enter="$event.repeat && $event.preventDefault()"
    >
      <div v-if="q.options.length" class="options">
        <button
          v-for="(v, i) in q.options"
          :key="v"
          :disabled="busy || review || q.response !== null"
          :aria-pressed="(q.response ?? input) === v"
          :class="{
            chosen: input === v && q.response === null,
            right: q.response !== null && v === q.answer,
            wrong: q.response === v && !q.correct,
          }"
          type="button"
          @click="input = v"
        >
          <b>{{ String.fromCharCode(65 + i) }}</b>
          <span>{{ v }}</span>
          <template
            v-if="q.response !== null && (v === q.answer || v === q.response)"
          >
            <Icon :name="v === q.answer ? 'check' : 'close'" />
            <span class="sr-only">{{
              v === q.answer ? "正确选项" : "所选错误选项"
            }}</span>
          </template>
        </button>
      </div>
      <label v-else-if="!review" class="recall">
        输入英文答案
        <span class="recall-answer">
          <input
            v-model="input"
            autocomplete="off"
            spellcheck="false"
            :readonly="q.response !== null"
          />
          <Icon
            v-if="q.response !== null"
            :name="q.correct ? 'check' : 'close'"
            :class="q.correct ? 'good' : 'bad'"
          />
        </span>
      </label>
      <button
        v-if="!review"
        ref="actionButton"
        class="primary"
        :disabled="q.response === null && !input.trim()"
        :aria-disabled="busy || undefined"
        type="submit"
        @click="$event.detail > 1 && $event.preventDefault()"
      >
        {{ q.response === null ? "提交答案" : nextLabel }}
      </button>
    </form>
    <p
      v-if="review && !q.options.length && q.response !== null"
      class="recall-result"
      :class="q.correct ? 'good' : 'bad'"
    >
      <Icon :name="q.correct ? 'check' : 'close'" />
      <span class="sr-only">{{ q.correct ? "回答正确" : "回答错误" }}</span>
      <span>{{ q.response }}</span>
    </p>
    <span class="sr-only" role="status">
      <template v-if="q.response !== null && !review">
        {{ q.correct ? "回答正确" : "回答错误" }}。正确答案是 {{ q.answer }}
      </template>
    </span>
    <div v-if="q.response !== null" class="feedback">
      <strong>正确答案 · {{ q.answer }}</strong>
      <p>
        <b>{{ q.point }}</b>
      </p>
      <p>{{ q.explanation }}</p>
      <p v-if="!q.correct && q.reasons?.[q.response]">
        {{ q.reasons[q.response] }}
      </p>
      <blockquote v-if="q.evidence" lang="en">{{ q.evidence }}</blockquote>
    </div>
    <p v-else-if="review" class="muted">尚未作答</p>
  </section>
</template>
