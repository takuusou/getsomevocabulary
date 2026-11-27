<script setup lang="ts">
import { computed, ref } from "vue";
import type { Home, Summary } from "./model";
import { pad } from "./model";
import Icon from "./Icon.vue";
const props = defineProps<{ home: Home }>();
const emit = defineEmits<{ open: [record: Summary, date: string] }>();
const offset = ref(0);
const month = computed(() => {
  const d = new Date(props.home.today + "T12:00:00");
  return new Date(d.getFullYear(), d.getMonth() + offset.value, 1);
});
const empty = computed(() => (month.value.getDay() + 6) % 7);
const count = computed(() =>
  new Date(month.value.getFullYear(), month.value.getMonth() + 1, 0).getDate(),
);
const stamp = (n: number) =>
  month.value.getFullYear() +
  "-" +
  pad(month.value.getMonth() + 1) +
  "-" +
  pad(n);
const dates = computed(() => {
  const records = new Map(props.home.days.map((record) => [record.date, record]));
  for (const record of props.home.days) {
    if (record.local_date && !records.has(record.local_date)) records.set(record.local_date, record);
  }
  return Array.from({ length: count.value }, (_, i) => {
    const number = i + 1;
    const date = stamp(number);
    const record = records.get(date);
    const checked = record?.local_date === date;
    const status = checked ? "已打卡" : record?.completed_at ? "有学习记录"
      : date === props.home.today && record?.stage !== "done" ? "学习中" : "未完成";
    return { number, date, record, checked, status };
  });
});
</script>
<template>
  <section class="panel calendar">
    <div class="calendar-heading">
      <div class="card-title">
        <Icon name="calendar" />
        <h2>打卡日历</h2>
      </div>
      <div class="month">
        <strong
          >{{ month.getFullYear() }} 年 {{ month.getMonth() + 1 }} 月</strong
        >
        <span>
          <button aria-label="上个月" @click="offset--">
            <Icon name="left" />
          </button>
          <button aria-label="下个月" @click="offset++">
            <Icon name="right" />
          </button>
        </span>
      </div>
    </div>
    <div class="calendar-grid">
      <small v-for="s in '一二三四五六日'" :key="s">{{ s }}</small
      ><span v-for="n in empty" :key="'blank' + n"></span>
      <div v-for="{ number, date, record, checked, status } in dates" :key="date">
        <button
          v-if="record"
          type="button"
          :class="{ checked, 'has-record': !checked, today: date === home.today }"
          :aria-current="date === home.today ? 'date' : undefined"
          :aria-label="`${date} ${status}，查看记录`"
          aria-haspopup="dialog"
          @click="emit('open', record, date)"
        >
          {{ number }}
        </button>
        <span v-else :class="{ today: date === home.today }">{{ number }}</span>
      </div>
    </div>
  </section>
</template>
