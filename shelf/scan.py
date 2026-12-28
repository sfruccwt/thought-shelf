"""Incremental readers. Only user messages and text notes enter local triage."""
import json
import os
import re
import time
from datetime import datetime, date
from pathlib import Path
from .store import SECRET, digest

SKIP = set("node_modules vendor __pycache__ tmp temp cache dist target build site-packages "
           "logs log profiles private archive backups runtime playwright-report".split())
SIGNAL = re.compile(r"我觉得|想到|发现|原来|其实|一直|不确定|好奇|我想|感觉|质疑|反思|认同|"
                    r"判断|担心|意识到|困惑|在意|不同意|原因|启示|试了|观察到|权衡|我做|问自己")
QUESTION = re.compile(r"[?？]|为什么|怎么|能否|要不要|是否|假如|是不是|何时|如何")
EXPERIENCE = re.compile(r"反馈|客户|负责|经历|尝试|取舍|分工|岗位|行业|实习|轮岗|访谈|播客|"
                        r"验证|失败|预期|结果|实践|决定|选择|反例|trade.off|learned|because", re.I)


def local_day(ts):
    return datetime.fromtimestamp(ts).date().isoformat()


def priority(text, human):
    if len(text.strip()) < 6 or SECRET.search(text):
        return 0
    score = 3 * bool(SIGNAL.search(text)) + 2 * bool(QUESTION.search(text))
    score += 2 * bool(EXPERIENCE.search(text))
    if re.search("记成素材|记为素材|帮我记.{0,6}素材", text):
        score += 10
    if human and len(text) > 22:
        score += 2
    return score


def chunks(lines, size=900):
    group, start = [], 0
    for n, raw in lines:
        if raw.startswith("#") or sum(map(len, group)) + len(raw) > size:
            if group:
                yield start, "\n".join(group)
                group = []
        if not raw.strip():
            continue
        while len(raw) > size:
            yield n, raw[:size]
            raw = raw[size:]
        if raw:
            if not group:
                start = n
            group.append(raw)
    if group:
        yield start, "\n".join(group)


def note(path, day):
    match = re.match(r"(\d{4}-\d\d-\d\d)", path.name)
    if match:
        try:
            day = date.fromisoformat(match[1]).isoformat()
        except ValueError:
            pass
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    for n, block in chunks(enumerate(lines, 1)):
        yield day, f"{path}#L{n}", block


def messages(handle, oldpos, root, since, until):
    head = handle.readline()
    if not head.strip():
        handle.seek(0)
        return
    meta = json.loads(head)["payload"]
    if isinstance(meta.get("source"), dict) and "subagent" in meta["source"]:
        return
    cwd = Path(meta.get("cwd", "").removeprefix("\\\\?\\"))
    if not cwd.is_absolute() or not cwd.is_relative_to(root):
        return
    handle.seek(max(handle.tell(), oldpos))
    while True:
        offset = handle.tell()
        line = handle.readline()
        if not line.endswith(b"\n"):
            handle.seek(offset)
            return
        if b'"user"' not in line or b'"response_item"' not in line:
            continue
        entry = json.loads(line)
        p = entry["payload"]
        if entry["type"] != "response_item" or p.get("role") != "user":
            continue
        when = datetime.fromisoformat(entry["timestamp"]).timestamp()
        if when < since or when >= until:
            continue
        text = "\n".join(x["text"] for x in p["content"] if x.get("type") == "input_text")
        if text.lstrip().startswith(("# AGENTS.md", "<environment_context>", "<turn_aborted>",
                                    "<permissions instructions>", "[shelf-daily]")):
            continue
        for n, block in chunks(enumerate(text.splitlines(), 1)):
            yield local_day(when), f"{handle.name}#byte={offset}#L{n}", block


def scan(db, cfg, start, end, backfill=False):
    root = Path(cfg["root"]).resolve()
    ignored = {Path(x).resolve() for x in cfg.get("exclude", [])}
    ignored.add(Path(__file__).resolve().parents[1])
    if Path(cfg["db"]).parent.name == ".shelf":
        ignored.add(Path(cfg["db"]).resolve().parent)
    skip = SKIP | set(cfg.get("skip_dirs", []))
    stats = dict(read=0, added=0, errors=[], large=0, filtered=0)
    sources = [(root / s, False) for s in cfg.get("notes", ["."])]
    if cfg.get("sessions"):
        sources.append((Path(cfg["sessions"]), True))
    def failed(exc):
        stats["errors"].append(str(exc)[:280])

    def visit(path, session):
        key = str(path)
        st = path.stat()
        sig = f"{st.st_mtime_ns}-{st.st_size}"
        prev = db.execute("select stamp,pos from files where path=?", (key,)).fetchone()
        if not backfill and prev and sig == prev[0]:
            return
        if not session and st.st_size > cfg.get("max_note_bytes", 600000):
            stats["large"] += 1
            return
        if not session and not backfill and st.st_mtime < start and not prev:
            return
        if not session and backfill:
            match = re.match(r"(\d{4}-\d\d-\d\d)", path.name)
            stamp = st.st_mtime
            if match:
                try:
                    stamp = datetime.fromisoformat(match[1]).timestamp()
                except ValueError:
                    pass
            if not start <= stamp < end:
                return
        if session and st.st_mtime < start and not prev:
            return
        pos = 0
        if session:
            if not backfill and prev and st.st_size >= prev[1]:
                pos = prev[1]
            with path.open("rb") as h:
                rows = list(messages(h, pos, root, start if not pos else 0,
                                     end if backfill else float("inf")))
                pos = h.tell()
        else:
            rows = note(path, local_day(st.st_mtime))
        journal = any(part in cfg.get("journals", []) for part in path.parts)
        for day, ref, text in rows:
            level = priority(text, session or journal)
            if not level:
                stats["filtered"] += 1
                continue
            uid = digest(key + "\n" + day + "\n" + text)[:20]
            stats["added"] += db.execute(
                "insert or ignore into inbox(key,day,ref,text,priority) values(?,?,?,?,?)",
                (uid, day, ref, text, level + 3*journal)).rowcount
        if not backfill:
            db.execute("insert or replace into files values(?,?,?)", (key, sig, pos))
        stats["read"] += 1

    for base, session in sources:
        for i, (folder, dirs, files) in enumerate(os.walk(base, onerror=failed)):
            if i % 50 == 0:
                time.sleep(.012)
            here = Path(folder)
            dirs[:] = [s for s in dirs if not s.startswith(".") and s.lower() not in skip
                       and here / s not in ignored and not (here / s).is_symlink()
                       and not os.path.isjunction(here / s)]
            for name in files:
                if name.startswith((".", "~", "AGENTS.", "CHANGELOG.")):
                    continue
                if session:
                    if not (name.startswith("rollout-") and name.endswith(".jsonl")):
                        continue
                elif not name.lower().endswith((".md", ".txt", ".org", ".rst")):
                    continue
                path = here / name
                if path in ignored or path.is_symlink():
                    continue
                try:
                    visit(path, session)
                except (OSError, ValueError, KeyError, TypeError) as exc:
                    failed(f"{path}: {exc}")
    return stats
