import json
import os
import random
from datetime import datetime, timezone
from itertools import groupby
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import HTTPException

from . import content

LIMIT = 100
LEGACY_BATCH_SIZE = 10
LEGACY_READING_PER = 4
STAGES = ("cards","recognition","reading","final","done")


def require(condition, message, code=409):
    if not condition:
        raise HTTPException(code, message)


def now():
    return datetime.now(timezone.utc)


def zone(name):
    try:
        return ZoneInfo(name)
    except (ValueError, ZoneInfoNotFoundError):
        raise HTTPException(422, "无效的时区。") from None


def require_today(day, stamp, timezone_name=None):
    today = stamp.astimezone(zone(timezone_name if timezone_name is not None else day["timezone"])).date().isoformat()
    require(day["date"] == today,
            "这个学习日已结束，请返回首页开始今天的学习。")


def rows(db, sql, params=()):
    return [dict(r) for r in db.execute(sql, params)]


def mode():
    name = os.getenv("IELTS_CONTENT_MODE", "demo")
    if name not in ("demo","deepseek"):
        raise RuntimeError("IELTS_CONTENT_MODE 只能设为 demo 或 deepseek。")
    return name


def history(db, profile=1):
    return rows(db, """SELECT d.*,c.local_date,c.completed_at,
      (SELECT COUNT(*) FROM day_words WHERE day=d.id) AS size,
      (SELECT COUNT(*) FROM answers a JOIN questions q ON q.id=a.question WHERE q.day=d.id AND a.correct=1) AS correct,
      (SELECT COUNT(*) FROM answers a JOIN questions q ON q.id=a.question WHERE q.day=d.id AND a.correct=0) AS wrong
      FROM days d LEFT JOIN checkins c ON c.day=d.id WHERE profile=? ORDER BY number DESC""", (profile,))


def home(db, timezone_name, profile=1, *, content_mode=None):
    today = now().astimezone(zone(timezone_name)).date().isoformat()
    days = history(db, profile)
    last = days[0] if days else None
    stats = dict(db.execute("""SELECT count(*) AS total, count(p.state) AS learned,
        count(CASE WHEN dw.word_id IS NULL THEN 1 END) AS available,
        count(CASE WHEN w.ready=0 THEN 1 END) AS pending FROM words w
        LEFT JOIN day_words dw ON dw.word_id=w.id AND dw.profile=?
        LEFT JOIN word_progress p ON p.word_id=w.id AND p.profile=?""", (profile, profile)).fetchone())
    return {**stats, "latest":last, "days":days, "today":today, "limit":LIMIT,"mode":content_mode or mode(),
            "daily_count":db.execute("SELECT daily_count FROM profiles WHERE id=?", (profile,)).fetchone()[0]}


def add_questions(db, day, stage, questions, passage=None):
    for q in questions:
        random.shuffle(q.options)
        db.execute("INSERT INTO questions(day,stage,passage,material,prompt) VALUES(?,?,?,?,?)",
            (day,stage,passage,q.model_dump_json(),q.prompt))


def pool(db):
    return rows(db,"SELECT * FROM words WHERE ready=1")


def create_day(db, count, timezone_name, reviewed, profile=1, *, content_mode=None):
    info = home(db, timezone_name, profile, content_mode=content_mode)
    last = info["latest"]
    if last:
        if last["stage"] != "done" and last["date"] == info["today"]:
            return last["id"]
        last_date = max(last["date"], last["local_date"] or last["date"])
        require(info["today"] > last_date,
                "下一个当地日期可开始新的学习日。")
        require(reviewed is None or reviewed == last["id"], "复习记录与上一学习日不符，请刷新后重试。")
    available = info["available"]
    require(1 <= count <= min(available, LIMIT),
        f"每天最多学习 {LIMIT} 个新词。当前有 {available} 个可用新词。", 422)
    if last and last["stage"] != "done":
        # Close the previous session without creating a check-in or changing its saved work.
        db.execute("UPDATE days SET stage='done',revision=revision+1 WHERE id=?", (last["id"],))
    db.execute("UPDATE profiles SET timezone=?,daily_count=? WHERE id=?", (timezone_name, count, profile))
    day = db.execute("INSERT INTO days(profile,number,date,timezone,mode) VALUES(?,?,?,?,?)",
        (profile, (last["number"] if last else 0)+1, info["today"], timezone_name, info["mode"])).lastrowid
    candidates = rows(db, """SELECT * FROM words w WHERE NOT EXISTS
        (SELECT 1 FROM day_words dw WHERE dw.word_id=w.id AND dw.profile=?) ORDER BY topic,random()""", (profile,))
    groups = [list(group) for _,group in groupby(candidates,key=lambda w:w["topic"])]
    random.shuffle(groups)
    selected = [w for group in groups for w in group][:count]
    db.executemany("INSERT INTO day_words(day,profile,word_id,position,snapshot) VALUES(?,?,?,?,?)",
        [(day, profile, w["id"], i, json.dumps(w,ensure_ascii=False)) for i,w in enumerate(selected)])
    add_questions(db,day,"recognition",content.recognition(selected,pool(db)))
    if last and reviewed == last["id"]:
        db.execute("INSERT INTO reviews VALUES(?,?,?)",(day,last["id"],now().isoformat()))
    return day


def get_day(db, day, profile=1):
    d = db.execute("SELECT * FROM days WHERE id=? AND profile=?",(day, profile)).fetchone()
    require(d is not None, "学习日不存在。",404)
    return dict(d)


def words_for(db,day):
    return [dict(json.loads(r["snapshot"]),rating=r["rating"]) for r in db.execute(
        "SELECT snapshot,rating FROM day_words WHERE day=? ORDER BY position",(day,))]


def snapshot(db, day, profile=1):
    d = get_day(db,day,profile)
    questions = []
    for r in db.execute("""SELECT q.*,a.response,a.correct FROM questions q LEFT JOIN answers a ON a.question=q.id
        WHERE day=? ORDER BY CASE stage WHEN 'recognition' THEN 1 WHEN 'reading' THEN 2 ELSE 3 END,q.id""",(day,)):
        q = json.loads(r["material"])
        if r["response"] is None:
            q = {"prompt":q["prompt"],"options":q["options"]}
        questions.append({**q,**{k:r[k] for k in ("id","stage","passage","response","correct")}})
    passages = rows(db,"SELECT id, title, body, translation, forms FROM passages WHERE day=? ORDER BY batch",(day,))
    for p in passages:
        p["forms"] = json.loads(p["forms"])
    words = words_for(db,day)
    expected = len(material_groups(db, day, words)[0]) if passages else 1
    return {**d,"prepared":len(passages)==expected,"words":words,"questions":questions,"passages":passages}


def topic_batches(words):
    for _, group in groupby(words,key=lambda w:w["topic"]):
        items = list(group)
        for i in range(0, len(items), LEGACY_BATCH_SIZE):
            yield items[i:i+LEGACY_BATCH_SIZE]


def material_groups(db, day, words):
    # The earlier format saved up to three reading questions per passage.
    first_count = db.execute("""SELECT count(*) FROM passages p JOIN questions q ON q.passage=p.id
        WHERE p.day=? AND p.batch=0 AND q.stage='reading'""", (day,)).fetchone()[0]
    legacy = 1 <= first_count <= 3
    return (list(topic_batches(words)) if legacy else [words]), legacy


def stored_unit(db,day,batch,unit):
    p = db.execute("INSERT INTO passages(day,batch,title,body,translation,forms) VALUES(?,?,?,?,?,?)",
        (day,batch,unit.title,unit.text,unit.translation,json.dumps(unit.forms))).lastrowid
    add_questions(db,day,"reading",unit.reading,p)
    add_questions(db,day,"final",unit.final,p)


def current_question(db,d):
    result = db.execute("SELECT * FROM questions WHERE day=? AND stage=? ORDER BY id LIMIT 1 OFFSET ?",
        (d["id"],d["stage"],d["cursor"])).fetchone()
    require(result is not None,"当前没有待答题目。")
    return result


def action(db,day,cmd,timezone_name=None,profile=1):
    d = get_day(db,day,profile)
    stamp = now()
    require_today(d, stamp, timezone_name)
    stage,cursor = d["stage"],d["cursor"]
    require(d["revision"]==cmd.revision, "进度已更新，请按最新页面继续。")
    words = words_for(db,day)
    flipped = d["flipped"]
    if cmd.kind in ("flip", "move") or (stage == "cards" and cmd.kind == "next"):
        require(stage == "cards", "当前不处于卡片阶段。")
        viewed_through = cursor
        if cmd.kind == "flip":
            flipped = int(not flipped)
        elif cmd.kind == "move":
            require(cmd.index is not None and 0 <= cmd.index < len(words) and abs(cmd.index - cursor) == 1,
                    "请选择上一词或下一词。", 422)
            cursor, flipped = cmd.index, 0
        else:
            require(cursor == len(words) - 1, "请先浏览到最后一个单词。")
            stage, cursor, flipped = "recognition", 0, 0
        # Older sessions saved the cursor even when the learner skipped self-ratings.
        db.execute("""INSERT INTO word_progress(profile,word_id,state)
                   SELECT profile,word_id,'viewed' FROM day_words
                   WHERE day=? AND position<=? AND rating IS NULL
                   ON CONFLICT(profile,word_id) DO NOTHING""", (day, viewed_through))
        db.execute("UPDATE day_words SET rating='viewed' WHERE day=? AND position<=? AND rating IS NULL",
                   (day, viewed_through))
    elif cmd.kind=="answer":
        require(stage in ("recognition","reading","final"),"当前不处于答题阶段。")
        q = current_question(db,d)
        material = json.loads(q["material"])
        value = cmd.value.strip()
        require(q["id"]==cmd.index and value and (not material["options"] or value in material["options"]),"答案或题目无效。",422)
        require(not db.execute("SELECT 1 FROM answers WHERE question=?",(q["id"],)).fetchone(),"这道题已经作答。")
        db.execute("INSERT INTO answers VALUES(?,?,?)",(q["id"],value,int(value.casefold()==material["answer"].strip().casefold())))
    elif cmd.kind=="next":
        if stage in ("recognition","reading","final"):
            if stage=="reading":
                groups, _ = material_groups(db, day, words)
                require(db.execute("SELECT count(*) FROM passages WHERE day=?",(day,)).fetchone()[0] == len(groups), "请先准备完整阅读材料。")
            q = current_question(db,d)
            require(db.execute("SELECT 1 FROM answers WHERE question=?",(q["id"],)).fetchone(),"请先提交答案。")
            nxt = db.execute("SELECT 1 FROM questions WHERE day=? AND stage=? AND id>? LIMIT 1",(day,stage,q["id"])).fetchone()
            if nxt:
                db.execute("UPDATE days SET cursor=cursor+1,revision=revision+1 WHERE id=?",(day,))
                return
        elif stage!="review":
            raise HTTPException(409,"本学习日已完成。")
        stage = "done" if stage == "review" else STAGES[STAGES.index(stage)+1]
        if stage == "done":
            db.execute("INSERT INTO checkins VALUES(?,?,?)",(day,stamp.isoformat(),d["date"]))
        cursor, flipped = 0, 0
    else:
        raise HTTPException(422,"不支持的操作。")
    db.execute("UPDATE days SET stage=?,cursor=?,flipped=?,revision=revision+1 WHERE id=?",(stage,cursor,flipped,day))
