export const labels = {
  cards: "单词卡片",
  recognition: "词汇测试",
  reading: "阅读理解",
  final: "巩固练习",
  review: "完整回顾",
  done: "已打卡",
};
export type Stage = keyof typeof labels;
export interface Word {
  id: number;
  word: string;
  pos: string;
  meaning: string;
  ipa: string;
  example: string;
  example_zh: string;
  ready: number;
  rating?: string;
  state?: string;
}
export interface Summary {
  id: number;
  number: number;
  date: string;
  local_date: string | null;
  completed_at: string | null;
  size: number;
  correct: number;
  wrong: number;
  timezone: string;
  stage: Stage;
  revision: number;
}
export interface Home {
  visitor: { id: number; name: string } | null;
  total: number;
  learned: number;
  available: number;
  pending: number;
  latest: Summary | null;
  days: Summary[];
  today: string;
  limit: number;
  mode: string;
  daily_count: number;
}
export interface Question {
  id: number;
  stage: Stage;
  passage: number | null;
  prompt: string;
  options: string[];
  answer?: string;
  point?: string;
  explanation?: string;
  reasons?: Record<string, string>;
  evidence?: string;
  response: string | null;
  correct: number | null;
}
export interface Passage {
  id: number;
  title: string;
  body: string;
  translation: string;
  forms: Record<string, string>;
}
export interface Day {
  id: number;
  number: number;
  date: string;
  timezone: string;
  mode: string;
  stage: Stage;
  cursor: number;
  flipped: number;
  revision: number;
  prepared: boolean;
  words: Word[];
  passages: Passage[];
  questions: Question[];
}
export const pad = (n: number) => String(n).padStart(2, "0");
export const tz = Intl.DateTimeFormat().resolvedOptions().timeZone;
export async function api<T>(path: string, body?: object, options: Pick<RequestInit, "keepalive"> = {}): Promise<T> {
  const response = await fetch(
    "/api/" + path,
    body === undefined
      ? options
      : {
          ...options,
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        },
  );
  if (!response.ok) {
    const msg = await response
      .json()
      .catch(() => ({ detail: "服务暂时不可用，请重试。" }));
    throw new Error(
      typeof msg.detail === "string"
        ? msg.detail
        : "输入内容无效，请检查后重试。",
    );
  }
  return response.json();
}
