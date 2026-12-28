import hashlib
import json
import re
import sqlite3
from pathlib import Path

FACETS = {"道": "认知与目的", "天": "宏观与行业", "地": "公司、业务与岗位",
          "将": "相关的人与协作", "法": "做事方法"}
SECRET = re.compile(r"(?i)sk-[\w-]{12,}|gh[pousr]_\w{12,}|-----BEGIN .*KEY|"
                    r"(password|api.?key|token|密码|密钥|authorization)\s*[=:：]\s*\S+")
PRIVATE = re.compile(r"(?i)https?://|[\w.-]+@[\w.-]+\.\w+|[a-z]:[\\/]|[/\\]{2}|\d{7,}")


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def terms(s):
    output = []
    for word in re.findall(r"[\u3400-\u9fff]+|[a-z0-9]+", s.lower()):
        if word.isascii() or len(word) == 1:
            output.append(word)
        else:
            output.extend(word[i:i+2] for i in range(len(word)-1))
    return " ".join(output)


def connect(path):
    path = Path(path).resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=8)
    db.row_factory = sqlite3.Row
    db.executescript("""
    CREATE TABLE IF NOT EXISTS cards(
        id INTEGER PRIMARY KEY, day TEXT NOT NULL, ref TEXT NOT NULL, quote TEXT NOT NULL,
        title TEXT NOT NULL, context TEXT NOT NULL, motive TEXT NOT NULL, thought TEXT NOT NULL,
        origin TEXT NOT NULL, facet TEXT NOT NULL, stage TEXT NOT NULL, purpose TEXT NOT NULL,
        manual INTEGER NOT NULL, written TEXT DEFAULT '', related TEXT, focus TEXT NOT NULL,
        uid TEXT UNIQUE NOT NULL);
    CREATE VIRTUAL TABLE IF NOT EXISTS words USING fts5(body);
    CREATE TABLE IF NOT EXISTS vectors(key TEXT PRIMARY KEY, data BLOB NOT NULL);
    CREATE TABLE IF NOT EXISTS files(path TEXT PRIMARY KEY, stamp TEXT, pos INTEGER);
    CREATE TABLE IF NOT EXISTS inbox(key TEXT PRIMARY KEY, day TEXT, ref TEXT, text TEXT,
        priority INTEGER, done INTEGER DEFAULT 0);
    CREATE INDEX IF NOT EXISTS backlog ON inbox(done,priority,day);
    """)
    return db


def card(db, item):
    from datetime import date
    item = dict(item)
    key = item.pop("key", None)
    if key:
        src = db.execute("select * from inbox where key=?", (key,)).fetchone()
        if not src or not src["text"] or item.get("quote", "") not in src["text"]:
            raise ValueError("Unknown candidate or quote not found verbatim")
        item.update(ref=src["ref"], day=src["day"])
    for field in ("day", "ref", "quote", "title"):
        if not isinstance(item.get(field), str) or not item[field].strip():
            raise ValueError("Missing " + field)
    date.fromisoformat(item["day"])
    if any(SECRET.search(str(v)) for v in item.values()):
        raise ValueError("Possible credential in card")
    if item.get("facet") and item["facet"] not in FACETS:
        raise ValueError("Use one of 道天地将法")
    item["manual"] = int(bool(item.get("manual")))
    # A paraphrase for retrieval must be explicitly supplied, never inferred from a path or quote.
    focus = item.get("focus", "")
    if len(focus) > 100 or PRIVATE.search(focus) or "\n" in focus or "\r" in focus:
        raise ValueError("Shorten or anonymize focus")
    item["uid"] = digest(json.dumps([item["ref"].split("#L")[0], item["day"], item["quote"]],
                                    ensure_ascii=False))
    fields = "day ref quote title context motive thought origin facet stage purpose manual related focus uid"
    names = fields.split()
    sql = f"INSERT INTO cards({','.join(names)}) values({','.join('?' for _ in names)})"
    row = db.execute(sql + """ ON CONFLICT(uid) DO UPDATE SET
        manual=max(manual,excluded.manual),
        focus=case when excluded.focus<>'' then excluded.focus else focus end
        returning id""", [item.get(k, "") for k in names]).fetchone()[0]
    saved = read(db, row)
    body = " ".join(saved[k] for k in "title focus quote context thought motive origin stage purpose".split())
    db.execute("insert or replace into words(rowid,body) values(?,?)", (row, terms(body)))
    return row


def read(db, number):
    row = db.execute("select * from cards where id=?", (number,)).fetchone()
    if not row:
        raise ValueError("Unknown card")
    return dict(row)


def present(row):
    out = {k: v for k, v in dict(row).items() if v and k not in ("uid", "focus")}
    if out.get("facet"):
        out["facet"] += "（" + FACETS[out["facet"]] + "）"
    return out


def review(db, payload):
    saved = [card(db, c) for c in payload.get("cards", [])]
    done = set(payload.get("skip", [])) | {c["key"] for c in payload.get("cards", []) if c.get("key")}
    for key in done:
        if not db.execute("update inbox set done=1,text=NULL where key=?", (key,)).rowcount:
            raise ValueError("Unknown inbox id")
    return dict(saved=saved, reviewed=len(done))
