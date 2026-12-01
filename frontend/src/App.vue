<script setup lang="ts">
import { computed, onMounted, onBeforeUnmount, ref } from "vue";
import Calendar from "./Calendar.vue";
import DayRecord from "./DayRecord.vue";
import Icon from "./Icon.vue";
import Vocabulary from "./Vocabulary.vue";
import Study from "./Study.vue";
import StudyWave from "./StudyWave.vue";
import { api, tz, pad, type Day, type Home, type Summary } from "./model";
const countKey = "getsomevocabulary.study-count";
const timezoneQuery = "?timezone=" + encodeURIComponent(tz);
const nav = [
  { id: "home", name: "首页", icon: "home" },
  { id: "vocabulary", name: "单词合集", icon: "layers" },
] as const;
const route = ref("home"),
  home = ref<Home>(),
  day = ref<Day>(),
  record = ref<{ summary: Summary; date?: string; purpose?: "review" }>(),
  reviewedDay = ref<number>(),
  busy = ref(false),
  preparingDay = ref<number>(),
  error = ref(""),
  count = ref<number | string>(20),
  countStorageError = ref("");
const name = ref(""),
  joining = ref(false);
const menuOpen = ref(false),
  menuButton = ref<HTMLButtonElement>(),
  header = ref<HTMLElement>();
const last = computed(() => home.value?.latest);
const onboarded = computed(() => !!home.value?.visitor);
const active = computed(
  () => !!last.value && last.value.date === home.value?.today && last.value.stage !== "done",
);
const checked = computed(
  () => !!last.value?.local_date && last.value.local_date >= home.value!.today,
);
const reviewDay = computed(() =>
  home.value?.days.find((entry) =>
    entry.date < home.value!.today && (!checked.value || entry.id !== last.value?.id),
  ),
);
const number = computed(
  () => (last.value?.number ?? 0) + (active.value || checked.value ? 0 : 1),
);
const maximum = computed(() =>
  Math.min(home.value?.available ?? 0, home.value?.limit ?? 0),
);
const valid = computed(
  () =>
    Number.isInteger(count.value) &&
    +count.value > 0 &&
    +count.value <= maximum.value,
);
const countError = computed(() => {
  const limit = home.value?.limit;
  return limit && Number(count.value) > limit
    ? `目前每天最多只能学习${limit}个单词`
    : "";
});
const studyLabel = computed(() =>
  active.value ? "继续学习" : checked.value ? "查看今日回顾" : "学习今日词汇",
);
function capCount() {
  if (maximum.value > 0 && +count.value > maximum.value) {
    count.value = maximum.value;
    rememberCount();
  }
}
function rememberCount() {
  if (!valid.value) return;
  try {
    localStorage.setItem(countKey, String(count.value));
    countStorageError.value = "";
  } catch {
    countStorageError.value = "浏览器无法保存学习词数，重新打开后请再输入。";
  }
}
async function refresh() {
  const summary = await api<Home>("home" + timezoneQuery);
  const first = !home.value;
  home.value = summary;
  if (!first) return;
  let selected = summary.daily_count;
  try {
    const saved = Number(
      localStorage.getItem(countKey) ?? localStorage.getItem("ielts-vocabulary.study-count"),
    );
    if (Number.isInteger(saved) && saved > 0) selected = saved;
  } catch {
    countStorageError.value = "浏览器无法读取已保存的学习词数。";
  }
  count.value = Math.min(selected, maximum.value) || 1;
}
async function join() {
  const trimmed = name.value.trim();
  if (!trimmed || joining.value) return;
  joining.value = true;
  error.value = "";
  try {
    home.value = await api<Home>("visitor", { name: trimmed, timezone: tz });
    count.value = home.value.daily_count;
  } catch (e) {
    error.value = e instanceof Error ? e.message : String(e);
  } finally {
    joining.value = false;
  }
}
async function guarded(fn: () => Promise<void>) {
  if (busy.value) return;
  busy.value = true;
  error.value = "";
  try {
    await fn();
  } catch (e) {
    error.value = e instanceof Error ? e.message : String(e);
  } finally {
    busy.value = false;
  }
}
function closeMenu() {
  if (!menuOpen.value) return;
  menuOpen.value = false;
  menuButton.value?.focus({ preventScroll: true });
}
function dismissMenu(event: PointerEvent) {
  if (
    menuOpen.value &&
    event.target instanceof Node &&
    !header.value?.contains(event.target)
  ) {
    menuOpen.value = false;
  }
}
let version = 0;
async function sync() {
  menuOpen.value = false;
  const seq = ++version;
  const [page, id] = location.hash.slice(1).split("/");
  route.value = page === "study" || nav.some((n) => n.id === page) ? page : "home";
  error.value = "";
  record.value = undefined;
  try {
    await refresh();
    if (seq !== version) return;
    if (page === "history") {
      // Keep bookmarks to older records usable after removing the history page.
      const summary = home.value?.days.find((entry) => entry.id === Number(id));
      if (summary) openRecord(summary);
    }
    if (route.value === "study") {
      if (last.value && !active.value && !checked.value) {
        route.value = "home";
        history.replaceState(null, "", "#home");
      } else if (last.value) {
        const d = await api<Day>("days/" + last.value.id);
        if (seq === version) {
          const current = day.value;
          const stale =
            current?.id === d.id &&
            (current.revision > d.revision ||
              (current.revision === d.revision && current.prepared && !d.prepared));
          if (!stale) day.value = d;
          void prepare();
        }
      }
    }
  } catch (e) {
    if (seq === version)
      error.value = e instanceof Error ? e.message : String(e);
  }
  if (seq === version) window.scrollTo(0, 0);
}
onMounted(() => {
  window.addEventListener("hashchange", sync);
  document.addEventListener("pointerdown", dismissMenu);
  void sync();
});
onBeforeUnmount(() => {
  window.removeEventListener("hashchange", sync);
  document.removeEventListener("pointerdown", dismissMenu);
});
function go(path: string) {
  if (location.hash === "#" + path) {
    void sync();
  } else location.hash = path;
}
async function start() {
  await guarded(async () => {
    const d = await api<Day>("days", {
      count: +count.value,
      timezone: tz,
      reviewed: reviewedDay.value === last.value?.id
        ? reviewedDay.value
        : undefined,
    });
    day.value = d;
    reviewedDay.value = undefined;
    await refresh();
    go("study");
  });
}
async function openStudy() {
  const pending = last.value;
  if (pending?.stage !== "review") {
    go("study");
    return;
  }

  // Finish sessions that reached the old manual check-in screen.
  const seq = version;
  await guarded(async () => {
    try {
      await api<Day>("days/" + pending.id + "/action" + timezoneQuery, {
        kind: "next",
        revision: pending.revision,
      });
    } catch (e) {
      await refresh();
      if (last.value?.id !== pending.id || last.value.stage !== "done") throw e;
    }
    if (seq === version) go("study");
  });
}
function openRecord(summary: Summary, date?: string) {
  record.value = { summary, date };
}
function closeRecord(loaded: boolean) {
  const id = record.value?.summary.id;
  if (loaded && record.value?.purpose === "review" && !active.value && !checked.value && id === last.value?.id)
    reviewedDay.value = id;
  record.value = undefined;
  if (location.hash.startsWith("#history/")) history.replaceState(null, "", "#home");
}
async function begin() {
  if (busy.value) return;
  await guarded(refresh);
  if (error.value) return;
  if (checked.value) {
    openRecord(last.value!);
    return;
  }
  if (active.value) {
    void openStudy();
    return;
  }
  if (valid.value) void start();
}
async function act(kind: string, index?: number, value?: string) {
  const d = day.value!;
  await guarded(async () => {
    try {
      day.value = await api<Day>("days/" + d.id + "/action" + timezoneQuery, {
        kind,
        index,
        value,
        revision: d.revision,
      });
    } catch (e) {
      day.value = await api<Day>("days/" + d.id);
      throw e;
    }
    if (d.stage !== day.value.stage) {
      window.scrollTo(0, 0);
      if (day.value.stage !== "reading") await refresh();
    }
  });
  if (d.stage !== "reading" && day.value?.stage === "reading") await prepare();
}
async function prepare() {
  const current = day.value;
  if (!current) return;
  const early = current.mode === "workers_ai" &&
    (current.stage === "cards" || current.stage === "recognition");
  if (
    busy.value || preparingDay.value === current.id || route.value !== "study" || !active.value ||
    current.id !== last.value?.id ||
    (current.stage !== "reading" && !early) || current.prepared
  ) return;
  preparingDay.value = current.id;
  if (current.stage === "reading") error.value = "";
  try {
    const prepared = await api<Day>("days/" + current.id + "/materials" + timezoneQuery, {}, { keepalive: true });
    if (route.value === "study" && day.value?.id === current.id && day.value.stage === "reading" && !day.value.prepared) {
      // Keep the learner's cursor when the generation response predates their last answer.
      const saved = prepared.revision >= day.value.revision ? prepared : await api<Day>("days/" + current.id);
      if (day.value?.id === saved.id && saved.revision >= day.value.revision) day.value = saved;
    }
  } catch (e) {
    if (route.value === "study" && day.value?.id === current.id && day.value.stage === "reading" && !day.value.prepared)
      error.value = e instanceof Error ? e.message : String(e);
  } finally {
    if (preparingDay.value === current.id) preparingDay.value = undefined;
  }
}
const launchDisabled = computed(
  () => busy.value || (!active.value && !checked.value && !valid.value),
);
</script>
<template>
  <div class="shell">
    <header v-if="onboarded" ref="header" class="top" @keydown.esc="closeMenu">
      <div class="wrap top-inner">
        <a
          class="brand"
          href="#home"
          aria-label="getsomevocabulary 首页"
          @click="menuOpen = false"
        >
          getsomevocabulary
        </a>
        <button
          ref="menuButton"
          type="button"
          class="menu-toggle"
          :aria-expanded="menuOpen"
          aria-controls="main-nav"
          :aria-label="menuOpen ? '关闭导航' : '打开导航'"
          @click="menuOpen = !menuOpen"
        >
          <Icon name="menu" />
        </button>
        <nav id="main-nav" :class="{ 'is-open': menuOpen }" aria-label="主导航">
          <a
            v-for="n in nav"
            :key="n.id"
            :href="'#' + n.id"
            @click="closeMenu"
            :aria-current="route === n.id ? 'page' : undefined"
            ><Icon :name="n.icon" />{{ n.name }}</a
          >
          <a
            href="https://github.com/takuusou/getsomevocabulary"
            target="_blank"
            rel="noopener noreferrer"
            @click="closeMenu"
          >GitHub</a>
        </nav>
      </div>
    </header>
    <main class="wrap" :class="{ 'home-page': route === 'home', 'start-page': !onboarded }">
      <div v-if="error" role="alert" class="error">
        {{ error }} <button v-if="!home" @click="sync">重试</button>
      </div>
      <p v-if="!home && !error">正在读取学习记录…</p>
      <section v-if="home && !onboarded" class="welcome">
        <form class="welcome-form" @submit.prevent="join">
          <input
            v-model="name"
            aria-label="输入您的名字"
            maxlength="40"
            autocomplete="nickname"
            placeholder="输入您的名字"
            autofocus
          />
          <button class="primary" type="submit" :disabled="joining || !name.trim()">
            {{ joining ? "正在开始…" : "开始" }}
          </button>
        </form>
      </section>
      <template v-else-if="home"
        ><template v-if="route === 'home'">
          <div class="dashboard">
            <section class="day-card">
              <div class="day-visual">
                <h1 class="sr-only">DAY {{ pad(number) }}</h1>
                <StudyWave :day="number" />
              </div>
              <div class="day-info">
                <p class="day-greeting">欢迎您 {{ home.visitor?.name }}</p>
                <label for="count">学习词数</label>
                <input
                  id="count"
                  type="number"
                  inputmode="numeric"
                  v-model.number="count"
                  min="1"
                  :max="maximum || undefined"
                  step="1"
                  :disabled="!maximum"
                  :aria-invalid="(maximum > 0 && !valid) || undefined"
                  :aria-describedby="countError ? 'count-error' : (active || !maximum) ? 'count-next' : undefined"
                  @input="rememberCount"
                  @blur="capCount"
                />
              </div>
              <small v-if="countError" id="count-error" class="count-error">{{ countError }}</small>
              <small v-else-if="active || !maximum" id="count-next" class="count-note">
                {{ maximum ? `本次仍按 ${last?.size} 个词继续。` : "词库暂无可用新词。" }}
              </small>
              <small v-if="countStorageError" class="count-note" role="status">{{ countStorageError }}</small>
              <div class="day-launches">
                <button
                  class="launch review-launch"
                  type="button"
                  :disabled="busy || !reviewDay"
                  aria-haspopup="dialog"
                  @click="record = { summary: reviewDay!, purpose: 'review' }"
                >
                  词汇复习
                </button>
                <button
                  class="launch"
                  type="button"
                  :disabled="launchDisabled"
                  @click="begin"
                >
                  {{ busy ? "正在读取…" : studyLabel }}
                </button>
              </div>
            </section>
            <Calendar :home="home" @open="openRecord" />
          </div>
          <DayRecord
            v-if="record"
            :record="record.summary"
            :date="record.date"
            :today="home.today"
            @close="closeRecord"
          />
          <section class="overview">
            <div class="section-head">
              <h2>学习概览</h2>
              <span class="muted">累计记录</span>
            </div>
            <div class="stat-grid">
              <div>
                <span><Icon name="book" />已学习单词</span
                ><strong>{{ home.learned }} <small>词</small></strong>
              </div>
              <div>
                <span><Icon name="layers" />可用新词</span
                ><strong>{{ home.available }} <small>词</small></strong>
              </div>
              <div>
                <span><Icon name="calendar" />累计打卡</span
                ><strong
                  >{{ home.days.filter((d) => d.completed_at).length }}
                  <small>天</small></strong
                >
              </div>
            </div>
          </section>
        </template
        >
        <Vocabulary v-else-if="route === 'vocabulary'" />
        <template v-else>
          <Study
            v-if="day && day.id === last?.id && (active || checked)"
            :day="day"
            :busy="busy || (day.stage === 'reading' && preparingDay === day.id)"
            :reading-failed="!!error"
            @act="act"
            @prepare="prepare"
            @finish="go('home')"
          />
          <section v-else-if="!last" class="panel empty">
            <Icon name="book" />
            <h1>开始 Day 01</h1>
            <label class="count-label"
              >每日新词<input
                type="number"
                v-model.number="count"
                min="1"
                :max="maximum"
                @input="rememberCount"
                @blur="capCount" /></label
            ><button
              class="primary"
              :disabled="launchDisabled"
              @click="start()"
            >
              开始背词
            </button>
          </section>
          <p v-else>正在读取学习日…</p></template
        >
      </template>
    </main>
  </div>
</template>
