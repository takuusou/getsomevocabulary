<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from "vue";
import { pad } from "./model";

const props = defineProps<{ day: number }>();
const canvas = ref<HTMLCanvasElement>();
let cleanup: (() => void) | undefined;

// Each character uses a five-column, seven-row pixel grid.
const glyphs: Record<string, string> = {
  D: "11110 10001 10001 10001 10001 10001 11110",
  A: "01110 10001 10001 11111 10001 10001 10001",
  Y: "10001 10001 01010 00100 00100 00100 00100",
  "0": "01110 10001 10001 10001 10001 10001 01110",
  "1": "00100 01100 00100 00100 00100 00100 01110",
  "2": "01110 10001 00001 00010 00100 01000 11111",
  "3": "11110 00001 00001 01110 00001 00001 11110",
  "4": "00010 00110 01010 10010 11111 00010 00010",
  "5": "11111 10000 10000 11110 00001 00001 11110",
  "6": "01110 10000 10000 11110 10001 10001 01110",
  "7": "11111 00001 00010 00100 01000 01000 01000",
  "8": "01110 10001 10001 01110 10001 10001 01110",
  "9": "01110 10001 10001 01111 00001 00001 01110",
};

onMounted(() => {
  const surface = canvas.value;
  if (!surface) return;
  const context = surface.getContext("2d");
  if (!context) return;

  const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)");
  const colorPeriod = 14000;
  const ripplePeriod = 10000;
  const turn = 2 * Math.PI;
  let cells: { x: number; y: number; phase: number; distance: number; glyph: boolean }[] = [];
  let width = 0;
  let height = 0;
  let pitch = 15;
  let elapsed = 0;
  let previousTime: number | undefined;
  let frame = 0;
  let visible = false;

  function draw() {
    if (!context) return;
    context.clearRect(0, 0, width, height);
    context.fillStyle = "#dcdcdc";
    const colorPhase = ((elapsed % colorPeriod) / colorPeriod) * turn;
    const rippleTime = elapsed % ripplePeriod - 500;

    for (const { x, y, phase, distance, glyph } of cells) {
      const swell = ((1 + Math.cos(phase - colorPhase)) / 2) ** 2;
      // The gap opens and closes with zero velocity at either end.
      const t = (rippleTime - distance * 1120) / 700;
      const ripple = t > 0 && t < 1 ? Math.sin(Math.PI * t) ** 2 : 0;
      const size = pitch * (glyph ? 0.8 : 0.4) * (0.965 + 0.07 * swell);
      const shade = glyph ? 0.53 + 0.18 * swell : 0.045 + 0.09 * swell;
      context.globalAlpha = shade + (glyph ? 0.12 : 0.055) * ripple;
      if (ripple === 0) {
        context.fillRect(x - size / 2, y - size / 2, size, size);
        continue;
      }

      const half = size * (0.5 + 0.09 * ripple);
      const inset = size * 0.3 * ripple;
      const fragment = half - inset;
      // Fill the four pieces together so a nearly closed seam doesn't darken.
      context.beginPath();
      context.rect(x - half, y - half, fragment, fragment);
      context.rect(x + inset, y - half, fragment, fragment);
      context.rect(x - half, y + inset, fragment, fragment);
      context.rect(x + inset, y + inset, fragment, fragment);
      context.fill();
    }
  }

  function tick(now: number) {
    if (previousTime !== undefined)
      elapsed += Math.min(now - previousTime, 64);
    previousTime = now;
    draw();
    frame = requestAnimationFrame(tick);
  }

  function syncMotion() {
    cancelAnimationFrame(frame);
    previousTime = undefined;
    if (visible && !reducedMotion.matches) frame = requestAnimationFrame(tick);
  }

  function layout() {
    if (!surface || !context || !width || !height) return;
    const text = [...`DAY ${pad(props.day)}`].map((char) => glyphs[char]?.split(" "));
    const textWidth = text.length * 6 - 1;
    pitch = Math.max(1, Math.min(15, Math.floor(width / (textWidth + 6)), Math.floor(height / 9)));
    const density = Math.min(devicePixelRatio || 1, 2);
    surface.width = Math.round(width * density);
    surface.height = Math.round(height * density);
    context.setTransform(density, 0, 0, density, 0, 0);

    const columns = Math.ceil(width / pitch);
    const rows = Math.ceil(height / pitch);
    const left = Math.floor((columns - textWidth) / 2);
    const top = Math.floor((rows - 7) / 2);
    const radius = Math.hypot(width / 2, height / 2);
    const diagonalLength = columns - 1 + (rows - 1) * 0.95;
    cells = [];
    for (let row = 0; row < rows; row++) {
      for (let column = 0; column < columns; column++) {
        // One wavelength spans the diagonal. Keep both ends at the same phase.
        const progress = (column + (rows - 1 - row) * 0.95) / (diagonalLength || 1);
        const bend = 0.22 * Math.sin((column + row) * 0.23) * Math.sin(Math.PI * progress);
        const x = (column + 0.5) * pitch;
        const y = (row + 0.5) * pitch;
        const letterColumn = column - left;
        cells.push({
          x,
          y,
          phase: progress * turn + bend,
          distance: Math.hypot(x - width / 2, y - height / 2) / radius,
          glyph: text[Math.floor(letterColumn / 6)]?.[row - top]?.[letterColumn % 6] === "1",
        });
      }
    }
    draw();
  }
  const resize = new ResizeObserver(([entry]) => {
    ({ width, height } = entry.contentRect);
    layout();
  });
  const stopWatching = watch(() => props.day, layout);
  const intersection = new IntersectionObserver((entries) => {
    visible = entries.at(-1)?.isIntersecting ?? false;
    syncMotion();
  });
  resize.observe(surface);
  intersection.observe(surface);
  reducedMotion.addEventListener("change", syncMotion);

  cleanup = () => {
    cancelAnimationFrame(frame);
    resize.disconnect();
    intersection.disconnect();
    intersection.takeRecords();
    stopWatching();
    reducedMotion.removeEventListener("change", syncMotion);
  };
});

onBeforeUnmount(() => cleanup?.());
</script>

<template>
  <canvas ref="canvas" class="study-wave" aria-hidden="true"></canvas>
</template>

<style scoped>
.study-wave {
  position: absolute;
  inset: 0;
  z-index: -1;
  width: 100%;
  height: 100%;
  border-radius: inherit;
  pointer-events: none;
}
</style>
