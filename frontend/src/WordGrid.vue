<script setup lang="ts">
import { nextTick, ref } from "vue";
import type { Word } from "./model";
import Icon from "./Icon.vue";
import WordDetail from "./WordDetail.vue";

const props = defineProps<{ words: Word[]; inline?: boolean }>();
const selected = ref<Word>();
const dialog = ref<HTMLDialogElement>();
const inlineDetail = ref<HTMLElement>();

async function open(word: Word) {
  if (props.inline) {
    selected.value = selected.value?.id === word.id ? undefined : word;
    await nextTick();
    inlineDetail.value?.scrollIntoView({ block: "nearest" });
    return;
  }
  selected.value = word;
  await nextTick();
  dialog.value?.showModal();
}
</script>

<template>
  <div class="vocab-grid">
    <button
      v-for="word in words"
      :key="word.id"
      type="button"
      :class="{ learned: word.state || word.rating }"
      :aria-haspopup="inline ? undefined : 'dialog'"
      :aria-expanded="inline ? selected?.id === word.id : undefined"
      @click="open(word)"
    >
      {{ word.word }}
    </button>
  </div>
  <div v-if="inline && selected" ref="inlineDetail" class="word-inline-detail">
    <WordDetail :word="selected" />
  </div>
  <dialog
    v-if="!inline"
    ref="dialog"
    aria-label="单词详情"
    @close="selected = undefined"
    @click.self="dialog?.close()"
  >
    <section v-if="selected">
      <button
        type="button"
        aria-label="关闭详情"
        class="dialog-close"
        @click="dialog?.close()"
      >
        <Icon name="close" />
      </button>
      <WordDetail :word="selected" />
    </section>
  </dialog>
</template>
