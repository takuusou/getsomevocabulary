<script setup lang="ts">
import { computed } from "vue";
import AudioButton from "./AudioButton.vue";
import type { Passage, Word } from "./model";

const props = defineProps<{
  passage: Passage;
  words: Word[];
  demo?: boolean;
  embedded?: boolean;
}>();

// Layout and contextual glosses for built-in readings.
const layouts: Record<string, [string, string[], string[]]> = {
  "How Evidence Changes Our Minds": ["举例与论证", [], []],
  "Room for the river": [
    "问题与解决",
    ["An ecologist", "The town decided"],
    ["一名生态学家", "镇上决定"],
  ],
  "The missing minute": [
    "原因与改进",
    ["Before changing", "Giving buses"],
    ["部门先请", "在那个路口"],
  ],
  "A quieter table": [
    "过程叙述",
    ["The aim", "A tutor"],
    ["活动的目的是", "一名导师"],
  ],
  "Two trays of soup": [
    "试验与观察",
    ["On Monday", "Tuesday's tray"],
    ["周一", "周二午饭结束"],
  ],
  "The name on the envelope": [
    "发现与证据",
    ["A curator", "A railway map"],
    ["一位策展人", "一张铁路地图"],
  ],
  "The light above the stairs": [
    "问题与解决",
    ["The engineer found", "The council decided"],
    ["工程师发现", "议会决定"],
  ],
};
const contextual: Record<string, string> = {
  rare: "珍稀",
  species: "鸟类",
  flow: "水流",
  transport: "交通",
  proposal: "建议",
  route: "线路",
  priority: "优先",
  essay: "论文",
  deadline: "截止日期",
  feedback: "反馈",
  portion: "每份的量",
  measure: "称量",
  permanent: "固定下来",
  archive: "档案",
  detect: "检测",
  council: "议会",
};
const layout = computed(() =>
  props.demo ? layouts[props.passage.title] : undefined,
);
const translationTerms = computed(() =>
  props.words
    .filter(({ word }) => Object.hasOwn(props.passage.forms, word))
    .flatMap(({ word, meaning }) => {
      if (layout.value && (word === "session" || word === "image")) {
        return [word === "session" ? "活动(?=上)" : "照片(?=可能)"];
      }
      const terms =
        layout.value && contextual[word]
          ? [contextual[word]]
          : meaning.split(/[；;、，,／/]/);
      return terms
        .map((term) =>
          term
            .trim()
            .replace(/^[（(][^）)]+[）)]/, "")
            .replace(/的$/, ""),
        )
        .filter((term) => /[\u3400-\u9fff]/.test(term))
        .map(escapePattern);
    }),
);

function escapePattern(text: string) {
  return text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function paragraphs(text: string, breaks: string[] = []) {
  for (const start of breaks) {
    const at = text.indexOf(start);
    if (at > 0) text = text.slice(0, at).trimEnd() + "\n\n" + text.slice(at);
  }
  return text.trim().split(/\r?\n\s*\r?\n/);
}

function highlight(text: string, patterns: string[], english: boolean) {
  const terms = [...new Set(patterns.filter(Boolean))].sort(
    (a, b) => b.length - a.length,
  );
  const pattern = "(" + terms.join("|") + ")";
  const split = terms.length
    ? text.split(
        new RegExp(
          english ? "(?<![a-z])" + pattern + "(?![a-z])" : pattern,
          english ? "gi" : "g",
        ),
      )
    : [text];
  return split.map((text, i) => ({ text, target: i % 2 === 1 }));
}

const english = computed(() => {
  const forms = Object.values(props.passage.forms).map(escapePattern);
  return paragraphs(props.passage.body, layout.value?.[1]).map((text) =>
    highlight(text, forms, true),
  );
});
const chinese = computed(() =>
  paragraphs(props.passage.translation, layout.value?.[2]).map((text) => {
    const parts = text.split(/\[\[([^\[\]\r\n]+)\]\]/);
    return parts.length > 1
      ? parts.map((text, i) => ({ text, target: i % 2 === 1 }))
      : highlight(text, translationTerms.value, false);
  }),
);
</script>

<template>
  <article class="passage" :class="{ panel: !embedded }">
    <header class="passage-heading">
      <component :is="embedded ? 'h4' : 'h2'" :class="{ 'record-passage-title': embedded }" lang="en">{{ passage.title }}</component>
      <AudioButton :english="passage.body" label="朗读全文" />
    </header>
    <p v-if="layout" class="passage-genre">{{ layout[0] }}</p>
    <div class="article" lang="en">
      <p v-for="(paragraph, i) in english" :key="i">
        <template v-for="(part, j) in paragraph" :key="j"
          ><mark v-if="part.target">{{ part.text }}</mark
          ><template v-else>{{ part.text }}</template></template
        >
      </p>
    </div>
    <details class="translation">
      <summary>中文译文</summary>
      <p v-for="(paragraph, i) in chinese" :key="i">
        <template v-for="(part, j) in paragraph" :key="j"
          ><mark v-if="part.target">{{ part.text }}</mark
          ><template v-else>{{ part.text }}</template></template
        >
      </p>
    </details>
  </article>
</template>
