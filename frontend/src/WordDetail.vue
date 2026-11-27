<script setup lang="ts">
import type { Word } from "./model";
import AudioButton from "./AudioButton.vue";
withDefaults(defineProps<{ word: Word; showExample?: boolean }>(), {
  showExample: true,
});
</script>
<template>
  <div class="word-detail">
    <div class="word-heading">
      <h2 lang="en">{{ word.word }}</h2>
      <AudioButton :key="word.word" :english="word.word" label="朗读单词" />
    </div>
    <p class="ipa">{{ word.ipa || "英式音标待补充" }}</p>
    <p class="definition"><i>{{ word.pos }}</i> {{ word.meaning }}</p>
    <slot />
    <template v-if="showExample">
      <div v-if="word.example" class="example">
        <small v-if="!word.ready" class="muted">补充例句待核对</small>
        <div class="example-line">
          <span lang="en">{{ word.example }}</span>
          <AudioButton
            :key="word.example"
            :english="word.example"
            label="朗读英文例句"
          />
        </div>
        <p>{{ word.example_zh || "例句译文待补充" }}</p>
      </div>
      <p v-else class="muted">双语例句待补充</p>
    </template>
  </div>
</template>
