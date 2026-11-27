<script setup lang="ts">
import { computed, nextTick, ref } from "vue";
import { labels, type Day } from "./model";
import Icon from "./Icon.vue";
import QuestionView from "./QuestionView.vue";

const props = defineProps<{ day: Day; inline?: boolean }>();
const details = ref<HTMLElement>();
const selected = ref<number>();
const question = computed(() =>
  selected.value === undefined
    ? undefined
    : props.day.questions[selected.value],
);
const correct = computed(
  () => props.day.questions.filter((q) => q.correct === 1).length,
);
const wrong = computed(
  () => props.day.questions.filter((q) => q.correct === 0).length,
);

async function open(index: number) {
  if (props.inline) {
    selected.value = selected.value === index ? undefined : index;
    if (selected.value !== undefined) {
      await nextTick();
      details.value?.scrollIntoView({ block: "nearest" });
    }
    return;
  }
  selected.value = index;
  await nextTick();
  if (details.value instanceof HTMLDialogElement) details.value.showModal();
}

function dismiss() {
  if (details.value instanceof HTMLDialogElement) details.value.close();
}
</script>

<template>
  <section class="review" aria-label="答题回顾">
    <div class="review-summary">
      <span class="good">
        <Icon name="check" /><span class="sr-only">答对 </span>{{ correct }}
      </span>
      <span class="bad">
        <Icon name="close" /><span class="sr-only">答错 </span>{{ wrong }}
      </span>
    </div>
    <div v-if="day.questions.length" class="review-grid">
      <button
        v-for="(q, i) in day.questions"
        :key="q.id"
        type="button"
        :class="q.correct === 1 ? 'right' : q.correct === 0 ? 'wrong' : 'muted'"
        :aria-label="`第 ${i + 1} 题，${q.correct === 1 ? '答对' : q.correct === 0 ? '答错' : '尚未作答'}`"
        :aria-haspopup="inline ? undefined : 'dialog'"
        :aria-expanded="inline ? selected === i : undefined"
        @click="open(i)"
      >
        <Icon
          v-if="q.correct !== null"
          :name="q.correct === 1 ? 'check' : 'close'"
        />
        <Icon v-else name="minus" />
      </button>
    </div>
    <p v-else class="muted">暂无题目。</p>
    <component
      :is="inline ? 'div' : 'dialog'"
      ref="details"
      :class="inline ? 'inline-review' : 'review-dialog'"
      :aria-labelledby="inline ? undefined : 'review-question-title'"
      :aria-describedby="inline ? undefined : 'review-dismiss'"
      @click.self="dismiss"
      @close="selected = undefined"
    >
      <section v-if="question && selected !== undefined">
        <p id="review-question-title" class="muted">
          第 {{ selected + 1 }} / {{ day.questions.length }} 题 ·
          {{ labels[question.stage] }}
        </p>
        <span v-if="!inline" id="review-dismiss" class="sr-only">点卡片外或按 Esc 关闭</span>
        <QuestionView :q="question" review />
      </section>
    </component>
  </section>
</template>
