"""Import numbered vocabulary PDFs and optional reviewed supplements."""
import argparse
import hashlib
import json
import re
import unicodedata
from pathlib import Path

from pypdf import PdfReader

from .content import contains
from .db import DATABASE, initialize, transaction

NUMBER = re.compile(r"(?:^|(?<=\s))(\d{1,5})(?:[.、)．:：]\s*|\s+)(?=[A-Za-z])")
HEADWORD = r"[A-Za-z]+(?:[-'./ ][A-Za-z]+)*?\.?"
POS_TAG = r"(?:adj|adv|ad|prep|pron|conj|interj|int|num|aux|art|vt|vi|n|v|a)"
ENTRY = re.compile(
    rf"^({HEADWORD})(?:\s+\(=[^)]*\))?\s*[,，;；]?\s*"
    rf"({POS_TAG}(?:\.|,(?=[\u3400-\u9fff]))(?:\s*[/&]\s*{POS_TAG}\.)*)\s*(.+)$",
    re.I,
)
ABBREVIATION = re.compile(rf"^({HEADWORD})\s+(\(缩\).+)$", re.I)
POS_NAMES = {"ad": "adv", "int": "interj"}
HAN = re.compile(r"[\u3400-\u9fff]")
WRAPPED_HAN = re.compile(r"(?<=[\u3400-\u9fff])[^\S\r\n]*\r?\n[^\S\r\n]*(?=[\u3400-\u9fff])")
FIELDS = ("word","pos","meaning","ipa","example","example_zh")


def parse_pages(pages):
    lines = []
    warnings = []
    for n,text in enumerate(pages,1):
        if not text.strip():
            warnings.append({"page":n,"reason":"无文本层，需 OCR 或人工转录"})
        clean = unicodedata.normalize("NFKC",text).replace("\u00ad","").replace("\u200b","")
        page_lines = [line for line in clean.splitlines() if line.strip()]
        # A standalone number before a headword can be the entry number.
        if page_lines and page_lines[-1].strip() == str(n):
            page_lines.pop()
        lines.extend(line for line in page_lines if not re.fullmatch(r"\s*第\s*\d+\s*页\s*",line))
    combined = "\n".join(lines)
    matches = list(NUMBER.finditer(combined))
    if combined.strip() and not matches:
        warnings.append({"reason":"未识别到编号词条","raw":combined[:300]})
    entries = []
    for i,m in enumerate(matches):
        entry_text = combined[m.end():matches[i+1].start() if i+1<len(matches) else None]
        raw = " ".join(entry_text.split())
        normalized = " ".join(WRAPPED_HAN.sub("", entry_text).split())
        number = int(m[1])
        parsed = ENTRY.fullmatch(normalized)
        abbr = ABBREVIATION.fullmatch(normalized) if not parsed else None
        if parsed:
            word, tags, meaning = parsed.groups()
            tags = re.findall(POS_TAG, tags.lower())
            pos = "/".join(POS_NAMES.get(tag, tag) + "." for tag in tags)
        elif abbr:
            word, meaning = abbr.groups()
            pos = "abbr."
        else:
            meaning = ""
        if not HAN.search(meaning) or "�" in raw:
            warnings.append({"number":number,"raw":raw,"reason":"词形、词性或中文释义异常"})
            continue
        entries.append((number,raw,word.strip().lower(),pos,meaning.strip()))
    return entries,warnings


def reviewed_file(path):
    if not path:
        return {}
    result = {}
    for row in json.loads(path.read_text()):
        if not all(isinstance(row.get(k),str) and row[k].strip() for k in (*FIELDS,"source")):
            raise ValueError("校对表须包含完整双语字段、英式 IPA 和授权来源 source。")
        word = row["word"].strip().lower()
        if not contains(row["example"],word) or re.search("[\u3400-\u9fff]",row["example"]) or word in result:
            raise ValueError(f"校对表例句或重复词有误：{word}")
        result[word] = {**row,"word":word}
    return result


def import_pdf(pdf,path=DATABASE,reviewed=None):
    approved = reviewed_file(reviewed)
    dictionary = Path("/usr/share/dict/words")
    spelling = set(dictionary.read_text().lower().splitlines()) if dictionary.exists() else set()
    pages = PdfReader(pdf).pages
    entries,issues = parse_pages([page.extract_text(extraction_mode="layout") or "" for page in pages])
    source = pdf.name+"#"+hashlib.sha256(pdf.read_bytes()).hexdigest()[:16]
    initialize(path)
    report = {"source":source,"pages":len(pages),"inserted":0,"duplicates":0,"pending":0,"anomalies":0,"details":issues}
    numbered = set()
    with transaction(path) as db:
        for n,raw,word,pos,meaning in entries:
            if n in numbered:
                issues.append({"number":n,"raw":raw,"reason":"文件内编号重复"})
                continue
            numbered.add(n)
            old = db.execute("SELECT * FROM words WHERE word=?",(word,)).fetchone()
            official = approved.get(word)
            if old:
                report["duplicates"]+=1
            else:
                db.execute("INSERT INTO words(word,pos,meaning) VALUES(?,?,?)",(word,pos,meaning))
                report["inserted"]+=1
            if official:
                db.execute("""UPDATE words SET pos=:pos,meaning=:meaning,ipa=:ipa,example=:example,example_zh=:example_zh,
                    ready=1 WHERE word=:word""",official)
            exact = old and old["ready"] and old["meaning"]==meaning and old["pos"]==pos
            if not official and not exact:
                report["pending"]+=1
                issues.append({"number":n,"word":word,"raw":raw,"review":True,
                    "reason":"词形可与原表核对" if spelling and word not in spelling else "可补充英式音标和双语例句"})
            db.execute("""INSERT OR IGNORE INTO word_sources SELECT ?,?,?,id FROM words WHERE word=?""",(source,n,raw,word))
            if official:
                db.execute("INSERT OR IGNORE INTO word_sources SELECT ?,?,?,id FROM words WHERE word=?",
                    (source+" · "+official["source"],n,json.dumps(official,ensure_ascii=False),word))
    report["anomalies"] = sum(not issue.get("review") for issue in issues)
    report["ready_entries"] = len(numbered)-report["pending"]
    return report


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf",type=Path)
    parser.add_argument("--reviewed",type=Path,help="人工校对并有授权来源的 JSON 词条")
    parser.add_argument("--report",type=Path)
    args=parser.parse_args()
    report=import_pdf(args.pdf,reviewed=args.reviewed)
    target=args.report or args.pdf.with_suffix(".report.json")
    target.write_text(json.dumps(report,ensure_ascii=False,indent=2))
    print(json.dumps({k:v for k,v in report.items() if k!="details"},ensure_ascii=False))
    print(target)


if __name__=="__main__":
    main()
