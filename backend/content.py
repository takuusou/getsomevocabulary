"""Build one validated, cacheable reading unit at a time."""
import json
import math
import os
import random
import re
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from pydantic import BaseModel, Field, field_validator

from .db import starter

RECOGNITION_PER = 2
READING_COUNT = 5
FINAL_PER = 2


class ContentError(Exception):
    pass


class Question(BaseModel):
    prompt: str = Field(min_length=3)
    options: list[str]
    answer: str = Field(min_length=1)
    point: str = Field(min_length=2)
    explanation: str = Field(min_length=3)
    reasons: dict[str, str]
    evidence: str = ""

    @field_validator("options")
    @classmethod
    def distinct_choices(cls, values):
        if values and (len(values) != 4 or len({v.strip().casefold() for v in values}) != 4 or not all(v.strip() for v in values)):
            raise ValueError("选择题需要四个不同选项")
        return values


class Material(BaseModel):
    title: str = Field(min_length=2)
    text: str = Field(min_length=20)
    translation: str = Field(min_length=5)
    forms: dict[str, str]
    reading: list[Question]
    final: list[Question]


class Verdict(BaseModel):
    issues: list[str]


def has_reviewed_example(word):
    return bool(word.get("ready", True) and word["example"].strip() and word["example_zh"].strip())


def definition(word):
    return f'{word["word"]}（{word["pos"]}）意为“{word["meaning"]}”。'


def _distractors(word, pool):
    other = {v["meaning"]: v for v in pool if v["meaning"] != word["meaning"] and v["word"] != word["word"]}
    # Prefer a different part of speech to avoid plausible synonyms from uncurated imports.
    candidates = [v for v in other.values() if v["pos"] != word["pos"]]
    return random.sample(candidates if len(candidates) >= 3 else list(other.values()), 3)


def recognition(words, pool):
    questions = []
    for w in random.sample(words, math.ceil(len(words) / RECOGNITION_PER)):
        distractors = _distractors(w, pool)
        options = [w["meaning"]] + [v["meaning"] for v in distractors]
        random.shuffle(options)
        contextual = has_reviewed_example(w)
        prompt = f'在例句 “{w["example"]}” 中，{w["word"]} 表示什么？' if contextual else f'{w["word"]} 的中文释义是什么？'
        reasons = {v["meaning"]: f'“{v["meaning"]}”对应 {v["word"]}。' for v in distractors}
        questions.append(Question(prompt=prompt, options=options, answer=w["meaning"],
            point="语境词义" if contextual else "单词释义",
            explanation=w["example_zh"] if contextual else definition(w), reasons=reasons))
    return questions


def word_pattern(word):
    return r"(?<![a-z])" + re.escape(word) + r"(?![a-z])"


def contains(text, word):
    return re.search(word_pattern(word), text, re.I) is not None


def validate_unit(unit, words, used, reading_count, practice_counts):
    targets = {w["word"] for w in words}
    if set(unit.forms) != targets or any(not f.strip() or not contains(unit.text, f) for f in unit.forms.values()):
        raise ValueError("目标词覆盖不完整")
    if re.search(r"[\u3400-\u9fff]", unit.text) or not re.search(r"[\u3400-\u9fff]", unit.translation):
        raise ValueError("文章或译文语言错误")
    if len(unit.reading) != reading_count or len(unit.final) != sum(practice_counts):
        raise ValueError("题数不符")
    start = 0
    for count in practice_counts:
        end = start + count
        if all(q.options for q in unit.final[start:end]):
            raise ValueError("巩固练习分组缺少主动回忆题")
        start = end
    prompts = {p.strip().casefold() for p in used}
    for q in unit.reading + unit.final:
        key = q.prompt.strip().casefold()
        if key in prompts or contains(q.prompt, q.answer):
            raise ValueError("题干重复或泄露答案")
        prompts.add(key)
        if q.options and (q.answer not in q.options or any(not q.reasons.get(v, "").strip() for v in q.options if v != q.answer)):
            raise ValueError("选项或解析不完整")
        if q in unit.reading and (not q.options or not q.evidence.strip() or q.evidence not in unit.text):
            raise ValueError("缺少原文依据")
    return unit


def demo_passage(words, groups, used):
    topics = list(dict.fromkeys(w["topic"] for w in words if w["topic"] in groups))
    cases = [groups[topic] for topic in topics] or [next(iter(groups.values()))]
    opening = "The class wanted to understand how evidence can change a first impression. The students compared reports from their community to find out what people checked before deciding what to do."
    closing = "The cases helped the students see the value of checking what they could observe. Before writing its report, the class checked which claims the records could support and which questions still needed more evidence."
    body = [opening]
    translation = ["这个班想弄清证据如何改变第一印象。学生对比了社区里的几项记录，看看人们在做决定之前都核实了什么。"]
    transitions = {
        "Room for the river": ("The study of a local wetland showed what long-term observation could reveal.", "对一片本地湿地的研究显示了长期观察能发现什么。"),
        "The missing minute": ("On a bus route, collecting data helped the transport office locate a problem.", "在一条公交线路上，收集数据帮助交通部门找到了问题所在。"),
        "A quieter table": ("At a writing workshop, students tested how well a reader could follow their reasoning.", "在一场写作工作坊上，学生检验读者能否读懂自己想表达的意思。"),
        "Two trays of soup": ("A school kitchen tested a simple change by comparing the results on two days.", "一所学校的厨房通过比较两天的结果，检验了一项简单的改变。"),
        "The name on the envelope": ("The museum's records showed how a single piece of evidence can narrow down the possibilities.", "博物馆的记录显示，一条证据就能缩小判断的范围。"),
        "The light above the stairs": ("In another setting, the local council planned to use measurements to check whether a change would work.", "在另一个场景中，地方议会打算用实测数据确认一项改变是否有效。"),
    }
    for case in cases:
        lead, lead_zh = transitions[case["title"]]
        body.append(f"{lead} {case['text']}")
        translation.append(lead_zh + case["translation"])
    case_words = {w["word"] for case in cases for w in case["words"]}
    examples, glossary = [], []
    for word in words:
        if word["topic"] in groups and word["word"] in case_words:
            continue
        (examples if has_reviewed_example(word) else glossary).append(word)
    if examples:
        body.append("The students also kept short examples in their vocabulary notes. " + " ".join(w["example"] for w in examples))
        translation.append("学生们还在词汇笔记里记下了一些简短的例子。" + "".join(w["example_zh"] for w in examples))
    if glossary:
        body.append("The students listed these terms in their glossary: " + ", ".join(w["word"] for w in glossary) + ".")
        translation.append("学生把这些词收录进了词汇表：" + "；".join(
            f'{w["word"]}（{w["meaning"]}）' for w in glossary) + "。")
    body.append(closing)
    translation.append("这些案例让学生看到了核实可观察到的事实的价值。动笔写报告前，全班核对了哪些说法有记录支撑，哪些问题还需要更多证据。")
    first = Question(prompt="What was the main purpose of the class project?",
        options=["To see how evidence can affect an initial judgment.", "To rank the people in the community.",
            "To learn how to write faster.", "To see whether everyone made the same choice."],
        answer="To see how evidence can affect an initial judgment.", point="理解文章目的", evidence=opening,
        explanation="开头说明，学生想了解证据如何改变人们的第一印象。",
        reasons={"To rank the people in the community.": "学生收集的是决策案例，文章没有给人物排名。",
            "To learn how to write faster.": "报告是成果，项目的目标与写作速度无关。",
            "To see whether everyone made the same choice.": "他们关注证据如何影响判断，文中没有比较决策是否相同。"})
    last = Question(prompt="What did the class do before writing the report?",
        options=["It checked which conclusions had support.", "It removed every uncertain case from the record.",
            "It asked the community to vote.", "It selected only examples that matched its first impressions."],
        answer="It checked which conclusions had support.", point="定位事实细节", evidence=closing,
        explanation="结尾说明学生检查了现有记录能支持哪些说法，并识别有待调查的问题。",
        reasons={"It removed every uncertain case from the record.": "学生标出了仍需证据的问题，文中没有提到删除案例。",
            "It asked the community to vote.": "判断依据是案例记录，文中没有提到投票。",
            "It selected only examples that matched its first impressions.": "学生检查证据能支持哪些说法，文中没有提到按第一印象筛选。"})
    available = [q for case in cases for q in case["reading"] if q["prompt"] not in used]
    # Keep the case questions in the same order as the supporting material.
    selected = sorted(random.sample(range(len(available)), READING_COUNT - 2))
    return dict(title="How Evidence Changes Our Minds", text="\n\n".join(body), translation="\n\n".join(translation),
        reading=[first, *(Question.model_validate(available[i]) for i in selected), last])


REVIEW_GUIDE = (
    ("Read the English examples before checking the Chinese notes.", "先读英文例句，再查看中文笔记。",
     "读者应该先做什么？", ("读英文例句", "背诵中文译文", "重写词表", "删去不会的单词")),
    ("Say each target word aloud once you understand its meaning.", "理解词义后，大声读一遍每个目标词。",
     "理解词义后，文中建议做什么？", ("大声读一遍单词", "立刻翻到下一课", "把所有单词抄十次", "只听中文解释")),
    ("Cover the notes and try to recall the English spelling.", "盖住笔记，试着回忆英文拼写。",
     "文中建议如何练习拼写？", ("盖住笔记后回忆", "照着笔记逐字抄写", "直接跳过拼写", "请同伴先拼写")),
    ("Write one new sentence to check that you can use the word.", "写一个新句子，检验自己是否会用这个词。",
     "怎样检验自己会不会使用目标词？", ("写一个新句子", "只数单词的字母", "把词表重新排序", "检查笔记的页数")),
)


def context_unit(words, pool, used, reading_count, final, forms):
    """围绕目标词自身的例句或释义出题，文章由目标词的例句组成。"""
    lines_en, lines_zh = [], []
    examples = []
    for w in words:
        en = w["example"].strip()
        if en:
            lines_en.append(en if contains(en, w["word"]) else f'{w["word"]}: {en}')
            lines_zh.append(w["example_zh"].strip() or f'{w["word"]}：{w["meaning"]}')
        else:
            lines_en.append(f'The word "{w["word"]}" is on today\'s list.')
            lines_zh.append(f'{w["word"]}：{w["meaning"]}')
        examples.append((w, en, en or lines_en[-1]))
    prompts = {p.strip().casefold() for p in used}
    reading = []
    prompts.update(q.prompt.strip().casefold() for q in final)
    for w, en, evidence in examples:
        if len(reading) >= reading_count:
            break
        contextual = bool(en)
        prompt = (f'依据例句，哪项是“{evidence}”中 {w["word"]} 的含义？' if contextual
                  else f'“{w["word"]}”的中文释义是什么？')
        key = prompt.strip().casefold()
        if key in prompts:
            continue
        prompts.add(key)
        distractors = _distractors(w, pool)
        options = [w["meaning"]] + [v["meaning"] for v in distractors]
        random.shuffle(options)
        reasons = {v["meaning"]: f'“{v["meaning"]}”对应 {v["word"]}。' for v in distractors}
        reading.append(Question(prompt=prompt, options=options, answer=w["meaning"],
            point="语境词义" if contextual else "单词释义",
            explanation=w["example_zh"].strip() if contextual and w["example_zh"].strip() else definition(w),
            reasons=reasons, evidence=evidence))
    # A small word set still needs five questions grounded in the same reading.
    for evidence, translation, prompt, choices in REVIEW_GUIDE:
        if len(reading) >= reading_count:
            break
        if prompt.casefold() in prompts:
            continue
        lines_en.append(evidence)
        lines_zh.append(translation)
        answer, *alternatives = choices
        reading.append(Question(prompt=prompt, options=list(choices), answer=answer,
            point="定位细节", explanation=translation, evidence=evidence,
            reasons={choice: f'文中建议「{answer}」。' for choice in alternatives}))
    return Material(title="Today's words", text="\n\n".join(lines_en),
                    translation="\n\n".join(lines_zh), reading=reading, final=final, forms=forms)


def demo_unit(words, pool, used, *, reading_count=READING_COUNT, final_batches=None, starter_groups=None):
    groups = {g["title"]: g for g in (starter() if starter_groups is None else starter_groups)}
    selected = (
        (i, word) for batch in (final_batches or [words])
        for i, word in enumerate(random.sample(batch, math.ceil(len(batch) / FINAL_PER)))
    )
    final = []
    for i,w in selected:
        answer = w["word"]
        target = word_pattern(answer)
        meaning = re.sub(target, "＿", w["meaning"], flags=re.I)
        contextual = has_reviewed_example(w)
        if contextual:
            blank = re.sub(target, "____", w["example"], flags=re.I)
            prompt = f'{blank}（{meaning}）'
            explanation = f'{w["example"]} 译为“{w["example_zh"]}”。这里需要 {w["pos"]} {answer}。'
        else:
            hint = re.sub(r"[a-z]", "＿", answer)
            if len(answer) > 1:
                hint = answer[0] + hint[1:]
            if len(answer) > 3:
                hint = hint[:-1] + answer[-1]
            prompt = f'根据释义回忆英文：{meaning}（{w["pos"]}，{hint}）'
            explanation = definition(w)
        choices = []
        reasons = {}
        point = "主动回忆"
        if i % 2:
            alternatives = random.sample([v for v in pool if v["pos"] != w["pos"] and v["word"] != w["word"]],3)
            choices = [v["word"] for v in alternatives] + [answer]
            point = "语境填空" if contextual else "释义选词"
            reasons = {v["word"]: f'{v["word"]} 表示“{v["meaning"]}”，与题目中的释义不符。' for v in alternatives}
        final.append(Question(prompt=prompt, options=choices, answer=answer, point=point,
            explanation=explanation, reasons=reasons))
    forms = {w["word"]:w["word"] for w in words}
    if any(w["topic"] not in groups for w in words):
        if len(pool) < 4:
            pool = [*pool, *(word for group in groups.values() for word in group["words"])]
        return context_unit(words, pool, used, reading_count, final, forms)
    if reading_count != READING_COUNT:
        group = groups[words[0]["topic"]]
        available = [q for q in group["reading"] if q["prompt"] not in used]
        reading = [Question.model_validate(q) for q in random.sample(available, reading_count)]
        return Material(**{k:group[k] for k in ("title","text","translation")}, reading=reading, final=final, forms=forms)
    return Material(**demo_passage(words, groups, used), final=final, forms=forms)


def request_json(instruction, payload, *, max_tokens=8000):
    key = os.getenv("DEEPSEEK_API_KEY")
    if not key:
        raise ContentError("DeepSeek 模式缺少 API Key。配置服务端密钥后重试。")
    body = {"model":os.getenv("DEEPSEEK_MODEL","deepseek-flash"),"response_format":{"type":"json_object"},
        "thinking":{"type":"disabled"}, "max_tokens":max_tokens, "messages":[{"role":"system","content":instruction},
        {"role":"user","content":json.dumps(payload,ensure_ascii=False)}]}
    req = Request("https://api.deepseek.com/chat/completions", data=json.dumps(body).encode(),
        headers={"Authorization":f"Bearer {key}","Content-Type":"application/json"})
    with urlopen(req, timeout=max(65, max_tokens // 125)) as response:
        envelope = json.load(response)
    return json.loads(envelope["choices"][0]["message"]["content"])


def generate(mode, words, pool, used, *, reading_count=READING_COUNT, final_batches=None, starter_groups=None):
    final_batches = final_batches or [words]
    practice_counts = [math.ceil(len(batch) / FINAL_PER) for batch in final_batches]
    final_count = sum(practice_counts)
    if mode == "demo":
        unit = demo_unit(words, pool, used, reading_count=reading_count, final_batches=final_batches,
                         starter_groups=starter_groups)
        return validate_unit(unit, words, used, reading_count, practice_counts)
    task = {"words":[{k:w[k] for k in ("word","pos","meaning")} for w in words],
            "reading_count":reading_count,"final_count":final_count,
            "practice_groups":[{"words":[w["word"] for w in batch],"count":count}
                for batch, count in zip(final_batches, practice_counts)],
            "existing_prompts":list(used),"schema":Material.model_json_schema()}
    # A single passage includes the whole day's practice, even for the largest word sets.
    max_tokens = max(8000, 3000 + 350 * final_count)
    for _ in range(2):
        try:
            raw = request_json("Return JSON matching schema. Write one coherent original B1–B2 English passage with a Chinese translation. "
                "Choose an appropriate article structure: cause and effect, problem and solution, or a position supported by evidence. Give it a clear opening, development and conclusion. "
                "Separate paragraphs with blank lines in both languages. In translation, surround each target word’s contextual Chinese equivalent with double square brackets, like [[反馈]]. Mark only the equivalent, with no English or extra punctuation. "
                "Use each target in its supplied sense. Map each lemma to its exact inflected surface in forms. "
                "Create the exact requested counts. Reading: 4 plausible distinct choices, one unambiguous answer, exact evidence quote. "
                "Final: keep the practice group order. Write each group's requested number of questions about its terms, including at least one free recall with options=[]. "
                "Combine contextual cloze, collocation, near-synonyms and grammar when appropriate. "
                "For recall use a Chinese clue and initial letter to disambiguate. For every wrong option give its own explanation in reasons. "
                "Point, explanations and reasons in Chinese. Explain actual grammar when applicable. Never reveal the answer in the prompt. "
                "All prompts unique across this day. Example JSON keys: title,text,translation,forms,reading,final.",task, max_tokens=max_tokens)
            unit = validate_unit(Material.model_validate(raw), words, used, reading_count, practice_counts)
            verdict = Verdict.model_validate(request_json("Independently audit the supplied lesson. Return JSON {\"issues\":[]} only if correct. "
                "Check all forms are true inflections of the lemma, sense in context, natural coherent English, faithful translation, one reasonable answer, "
                "the translation marks the Chinese equivalent of every target word, answer and explanations agree, no leaks/duplicates, each reading answer follows from the quoted evidence, "
                "and final questions follow the practice group order, counts and terms.",
                {"targets":task["words"],"practice_groups":task["practice_groups"],"lesson":raw}))
            if verdict.issues:
                raise ValueError("；".join(verdict.issues)[:500])
            return unit
        except HTTPError as exc:
            if exc.code in (400,401,402,403,404):
                raise ContentError(f"DeepSeek 返回 HTTP {exc.code}，请检查模型、余额和密钥后重试。") from exc
            problem = f"HTTP {exc.code}"
        except (URLError, OSError, KeyError, IndexError, TypeError, ValueError) as exc:
            problem = str(exc)[:500]
        task["previous_problem"] = problem
    raise ContentError("DeepSeek 请求或内容校验连续两次失败。已保留进度，请重试。")
