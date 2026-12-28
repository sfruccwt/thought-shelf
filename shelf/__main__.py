"""Run with python -m shelf --config path/to/settings.json COMMAND."""
import argparse
from datetime import datetime
import json
from pathlib import Path
import sys
import time

from .scan import scan
from .search import pending, search, sync
from .store import connect, present, read, review


def parser():
    p = argparse.ArgumentParser(description="Thought Shelf")
    p.add_argument("--config", type=Path, required=True)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    sub.add_parser("demo")
    s = sub.add_parser("scan")
    s.add_argument("--since")
    s.add_argument("--until")
    for name in ("queue", "search", "sync"):
        s = sub.add_parser(name)
        s.add_argument("--limit", type=int, default=20)
        if name == "queue":
            s.add_argument("--source", default="")
            s.add_argument("--match", default="")
            s.add_argument("--key", default="")
            s.add_argument("--since", default="")
            s.add_argument("--min", type=int, default=1)
            s.add_argument("--preview", type=int, default=900)
            s.add_argument("--offset", type=int, default=0)
        if name == "search":
            s.add_argument("query", nargs="?", default="")
            s.add_argument("--focus", action="append", default=[],
                           help="Anonymous text to send for embedding. Repeat for separate intents.")
            s.add_argument("--manual", action="store_true")
            s.add_argument("--unwritten", action="store_true")
            s.add_argument("--exclude", type=int, nargs="+", default=[])
            for field in ("since", "until", "facet"):
                s.add_argument("--" + field)
    sub.add_parser("review").add_argument("input", type=Path)
    sub.add_parser("show").add_argument("id", type=int)
    s = sub.add_parser("written")
    s.add_argument("id", type=int)
    s.add_argument("article", help="Article reference or empty string to undo")
    return p


def run(db, cfg, a):
    db.execute("create table if not exists progress (root text primary key, last real)")
    last = db.execute("select last from progress where root=?", (cfg["root"],)).fetchone()
    if a.cmd == "scan":
        history = bool(a.since or a.until)
        now = time.time()
        start = datetime.fromisoformat(a.since).timestamp() if a.since else (
            last[0] if last and not history else now-86400*7)
        end = datetime.fromisoformat(a.until).timestamp() if a.until else now
        if start >= end:
            raise ValueError("Invalid time window")
        result = scan(db, cfg, start, end, history)
        if not history and not result["errors"]:
            db.execute("insert or replace into progress values(?,?)", (cfg["root"], now))
        result["advanced"] = not history and not result["errors"]
        return result
    if a.cmd == "queue":
        rows = db.execute("""with ranked as (
            select key, row_number() over(partition by substr(ref,1,instr(ref,'#')-1)
                order by priority desc, day desc, key) n
            from inbox where done=0 and instr(ref,?)>0 and priority>=?
                and instr(text,?)>0 and day>=? and key like ?)
            select i.key,i.day,i.ref,substr(i.text,1,?) text,i.priority
            from ranked join inbox i using(key)
            order by (i.priority>=10) desc,n,priority desc,day desc,key limit ? offset ?""",
            (a.source, a.min, a.match, a.since, a.key+"%", a.preview, a.limit, a.offset))
        return [dict(r) for r in rows]
    if a.cmd == "review":
        return review(db, json.loads(a.input.read_text(encoding="utf-8-sig")))
    if a.cmd == "sync":
        return sync(db, cfg, a.limit)
    if a.cmd == "search":
        return search(db, cfg, a)
    if a.cmd == "written":
        db.execute("update cards set written=? where id=?", (a.article, a.id))
    if a.cmd in ("show", "written"):
        return present(read(db, a.id))
    summary = dict(db.execute("""select count(*) cards,coalesce(sum(manual),0) manual,
        count(nullif(written,'')) written,count(nullif(focus,'')) indexable from cards""").fetchone())
    summary.update(vector_texts_pending=len(pending(db)),
                   queued=db.execute("select count(*) from inbox where done=0").fetchone()[0],
                   through=datetime.fromtimestamp(last[0]).isoformat() if last else None)
    return summary


def main():
    a = parser().parse_args()
    cfg = json.loads(a.config.read_text(encoding="utf-8-sig"))
    if a.cmd == "demo":
        from .demo import test_service
        result = test_service(cfg)
        print(json.dumps(result))
        return int(result["best"] != "plants")
    db = connect(cfg["db"])
    try:
        with db:
            result = run(db, cfg, a)
        print(json.dumps(result, ensure_ascii=False))
        if a.cmd == "scan" and result["errors"]:
            return 2
    finally:
        db.close()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError, KeyError) as exc:
        sys.exit(str(exc))
