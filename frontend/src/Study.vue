<script setup lang="ts">
import { computed, ref, watch } from "vue";
import { type Day, labels, pad } from "./model";
import WordDetail from "./WordDetail.vue";
import ReadingPassage from "./ReadingPassage.vue";
import QuestionView from "./QuestionView.vue";
import Review from "./Review.vue";
const props = defineProps<{ day: Day; busy: boolean; readingFailed: boolean }>();
const emit = defineEmits<{
  act: [kind: string, index?: number, value?: string];
  prepare: [];
  finish: [];
}>();
const steps = ["cards", "recognition", "reading", "final", "review"] as const;
const questions = computed(() =>
  props.day.questions.filter((q) => q.stage === props.day.stage),
);
const q = computed(() => questions.value[props.day.cursor]);
const reading = ref<HTMLElement>();
const word = computed(() => props.day.words[props.day.cursor]);
const activeStep = computed(() =>
  props.day.stage === "done" ? "review" : props.day.stage,
);
const stepProgress = computed(() => {
  const day = props.day;
  if (day.stage === "done") return "已打卡";
  if (day.stage === "review") return `${day.questions.length} 题`;
  if (day.stage === "reading" && !day.prepared) return;
  const total =
    day.stage === "cards" ? day.words.length : questions.value.length;
  return `${pad(day.cursor + 1)} / ${pad(total)}`;
});
const passage = computed(() =>
  props.day.passages.find((p) => p.id === q.value?.passage),
);
watch(
  () => passage.value?.id,
  (id, previousId) => {
    if (id != null && previousId != null) reading.value?.scrollIntoView();
  },
  { flush: "post" },
);
const nextText = computed(() =>
  props.day.cursor + 1 < questions.value.length
    ? "下一题"
    : props.day.stage === "recognition"
      ? "进入阅读"
      : props.day.stage === "reading"
        ? "进入巩固练习"
        : "查看完整回顾",
);
</script>
<template>
  <header class="page-title study-title">
    <h1>{{ day.words.length }} 个目标词</h1>
    <span>Day {{ pad(day.number) }}</span>
  </header>
  <ol class="steps" aria-label="学习阶段">
    <li
      v-for="s in steps"
      :key="s"
      :aria-current="activeStep === s ? 'step' : undefined"
    >
      {{ labels[s] }}
      <small v-if="activeStep === s && stepProgress">{{ stepProgress }}</small>
    </li>
  </ol>
  <section v-if="day.stage === 'cards'" class="panel card-stage">
    <div class="card-navigation">
      <button
        :disabled="busy || day.cursor === 0"
        @click="emit('act', 'move', day.cursor - 1)"
      >
        上一词
      </button>
      <button
        v-if="day.cursor < day.words.length - 1"
        :disabled="busy"
        @click="emit('act', 'move', day.cursor + 1)"
      >
        下一词
      </button>
      <button
        v-else
        class="primary"
        :disabled="busy"
        @click="emit('act', 'next')"
      >
        下一步 · 词汇测试
      </button>
    </div>
    <WordDetail :word="word" :show-example="!!day.flipped || !word.example">
      <div v-if="word.example" class="actions">
        <button
          class="primary"
          type="button"
          :aria-disabled="busy || undefined"
          :aria-expanded="!!day.flipped"
          @click="!busy && emit('act', 'flip')"
        >
          单词例句
        </button>
      </div>
    </WordDetail>
  </section>
  <div v-else-if="day.stage === 'reading' && !day.prepared">
    <button v-if="readingFailed && !busy" type="button" @click="emit('prepare')">
      重新加载文章
    </button>
    <p v-else class="muted" role="status">正在生成文章和题目…</p>
  </div>
  <div v-else-if="q" ref="reading" class="study-content" :class="{ 'reading-content': day.stage === 'reading' }">
    <p v-if="day.stage === 'reading' && day.mode === 'demo_after_ai'" role="status" class="muted">
      AI 阅读材料暂不可用，本课包含本地阅读材料。
    </p>
    <ReadingPassage
      v-if="passage && day.stage === 'reading'"
      :key="passage.id"
      :passage="passage"
      :words="day.words"
      :demo="day.mode === 'demo' || day.mode === 'demo_after_ai'"
    />
    <section class="panel quiz">
      <QuestionView
        :q="q"
        :busy="busy"
        :next-label="nextText"
        @answer="(v) => emit('act', 'answer', q!.id, v)"
        @next="emit('act', 'next')"
      />
    </section>
  </div>
  <template v-else-if="day.stage === 'review' || day.stage === 'done'">
    <Review :day="day" />
    <div v-if="day.stage === 'done'" class="actions">
      <button class="primary" type="button" @click="emit('finish')">完成今日学习</button>
    </div>
  </template>
</template>
