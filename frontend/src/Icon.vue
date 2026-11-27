<script setup lang="ts">
const paths = {
  book: "M3 5.5c3.5-1.2 6.3-.8 9 1.1 2.7-1.9 5.5-2.3 9-1.1v13c-3.5-1.2-6.3-.8-9 1.1-2.7-1.9-5.5-2.3-9-1.1z M12 6.6v13",
  home: "M3.5 10.5 12 3l8.5 7.5v9H15v-6H9v6H3.5z",
  layers: "M3 8l9-5 9 5-9 5z M3 12l9 5 9-5 M3 16l9 5 9-5",
  calendar: "M4 6h16v15H4z M8 3v5 M16 3v5 M4 11h16",
  clock: "M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0z M12 6v6l4 2",
  mark: "M6 3h12v18l-6-4-6 4z",
  volume: "M3 9h4l5-4v14l-5-4H3z M15 8q4 4 0 8 M18 5q6 7 0 14",
  search: "M16 10a6 6 0 1 1-12 0 6 6 0 0 1 12 0z M15 15l6 6",
  menu: "M4 6h16 M4 12h16 M4 18h16",
  minus: "M5 12h14",
  plus: "M5 12h14 M12 5v14",
  left: "m14 6-6 6 6 6",
  right: "m10 6 6 6-6 6",
  check: "m4 12 5 5L20 6",
  close: "m5 5 14 14 M19 5 5 19",
  pen: "m4 16 11-11 4 4L8 20l-5 1z M13 7l4 4",
  chart: "M4 20h16 M7 16v-5 M12 16V5 M17 16V9",
  play: "m7 4 13 8-13 8z",
  pause: "M9 5v14 M15 5v14",
};
defineProps<{ name: keyof typeof paths }>();
</script>
<template>
  <svg
    viewBox="0 0 24 24"
    fill="none"
    stroke="currentColor"
    stroke-width="1.65"
    stroke-linecap="round"
    stroke-linejoin="round"
    aria-hidden="true"
  >
    <path :d="paths[name]" />
  </svg>
</template>
