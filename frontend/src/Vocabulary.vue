<script setup lang="ts">
import { ref, watch } from "vue";
import { api, type Word } from "./model";
import Icon from "./Icon.vue";
import WordGrid from "./WordGrid.vue";
const items = ref<Word[]>([]),
  total = ref(0),
  page = ref(1),
  search = ref(""),
  state = ref("all"),
  loading = ref(true),
  error = ref("");
let serial = 0;
async function load() {
  const seq = ++serial;
  loading.value = true;
  error.value = "";
  try {
    const d = await api<{ total: number; items: Word[] }>(
      "words?" +
        new URLSearchParams({
          page: String(page.value),
          search: search.value,
          state: state.value,
        }),
    );
    if (seq === serial) {
      items.value = d.items;
      total.value = d.total;
    }
  } catch (e) {
    if (seq === serial) error.value = String(e);
  } finally {
    if (seq === serial) loading.value = false;
  }
}
watch([search, state], () => {
  page.value = 1;
});
watch([page, search, state], load, { immediate: true });
</script>
<template>
  <div class="filters">
    <label class="search">
      <Icon name="search" />
      <input
        v-model="search"
        placeholder="搜索英文单词"
        aria-label="搜索英文单词"
      />
    </label>
    <div class="state-filter">
      <select v-model="state" aria-label="学习状态">
        <option value="all">全部状态</option>
        <option value="learned">已学习</option>
        <option value="new">未学习</option>
      </select>
      <Icon name="right" />
    </div>
  </div>
  <p v-if="error" role="alert">
    {{ error }} <button @click="load">重试</button>
  </p>
  <p class="muted" role="status">
    {{ loading ? "正在读取词库…" : "共 " + total + " 个词" }}
  </p>
  <WordGrid v-if="!loading" :words="items" />
  <p v-if="!loading && !total">没有匹配的单词。</p>
  <div class="pager" v-if="total > 60">
    <button :disabled="page === 1" @click="page--">上一页</button
    ><span>{{ page }} / {{ Math.ceil(total / 60) }}</span
    ><button :disabled="page * 60 >= total" @click="page++">下一页</button>
  </div>
</template>
