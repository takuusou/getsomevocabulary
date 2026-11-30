<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import Icon from "./Icon.vue";
import ReadingPassage from "./ReadingPassage.vue";
import Review from "./Review.vue";
import WordGrid from "./WordGrid.vue";
import { api, labels, pad, type Day, type Summary } from "./model";

const props = defineProps<{ record: Summary; date?: string; today: string }>();
const emit = defineEmits<{ close: [loaded: boolean] }>();
const dialog = ref<HTMLDialogElement>();
const day = ref<Day>();
const error = ref("");
const dateTitle = computed(() => {
  const [year, month, day] = (props.date ?? props.record.local_date ?? props.record.date).split("-");
  return `${year} 年 ${Number(month)} 月 ${Number(day)} 日`;
});
const answeredDay = computed(() => day.value && {
  ...day.value,
  questions: day.value.questions.filter((question) => question.response !== null),
});
const learned = computed(() => day.value?.words.filter((word) => word.rating).length ?? 0);
const passage = computed(() => day.value?.passages[0]);
const status = computed(() => {
  if (props.record.completed_at) return "已打卡";
  if (props.record.date < props.today || props.record.stage === "done") return "未完成";
  return labels[day.value?.stage ?? props.record.stage];
});

async function load() {
  error.value = "";
  try {
    day.value = await api<Day>("days/" + props.record.id);
  } catch (e) {
    error.value = e instanceof Error ? e.message : String(e);
  }
}

onMounted(() => {
  dialog.value?.showModal();
  void load();
});
</script>

<template>
  <dialog
    ref="dialog"
    class="day-record"
    aria-labelledby="day-record-date"
    @click.self="dialog?.close()"
    @close="emit('close', !!day)"
  >
    <div class="record-content">
      <header class="record-header">
        <div>
          <h2 id="day-record-date">{{ dateTitle }}</h2>
          <p class="muted">Day {{ pad(record.number) }} · {{ status }}</p>
        </div>
        <button type="button" aria-label="关闭学习记录" @click="dialog?.close()">
          <Icon name="close" />
        </button>
      </header>
      <div class="record-body">
        <div v-if="error" role="alert">
          <p>{{ error }}</p>
          <button type="button" @click="load">重试</button>
        </div>
        <p v-else-if="!day" role="status" class="muted">正在读取学习记录…</p>
        <template v-else>
          <section aria-labelledby="record-words">
            <div class="record-section-heading">
              <h3 id="record-words">当天单词</h3>
              <span class="muted">{{ learned }} / {{ day.words.length }} 已学习</span>
            </div>
            <WordGrid :words="day.words" inline />
          </section>
          <section aria-labelledby="record-reading">
            <h3 id="record-reading">阅读文章</h3>
            <template v-if="passage">
              <h4 class="record-passage-title" lang="en">{{ passage.title }}</h4>
              <ReadingPassage :passage="passage" :words="day.words" :demo="day.mode === 'demo' || day.mode === 'demo_after_ai'" embedded />
            </template>
            <p v-else class="muted">这一天还没有阅读文章。</p>
          </section>
          <section aria-labelledby="record-answers">
            <div class="record-section-heading">
              <h3 id="record-answers">答题结果</h3>
              <span class="muted">{{ answeredDay?.questions.length }} 题已作答</span>
            </div>
            <Review v-if="answeredDay?.questions.length" :day="answeredDay" inline />
            <p v-else class="muted">这一天还没有答题记录。</p>
          </section>
        </template>
      </div>
    </div>
  </dialog>
</template>
