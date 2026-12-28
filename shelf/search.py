import json
import math
import os
import time
import urllib.error
import urllib.request
from array import array
from pathlib import Path

from .store import SECRET, PRIVATE, digest, terms, present

MODEL = "Qwen/Qwen3-Embedding-8B"
DIM = 1024
ENDPOINT = "https://api.siliconflow.cn/v1/embeddings"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def credential(cfg):
    token = os.getenv("SILICONFLOW_API_KEY", "").strip()
    if not token and cfg.get("env_file"):
        for line in Path(cfg["env_file"]).read_text(encoding="utf-8-sig").splitlines():
            key, _, value = line.partition("=")
            if key.strip() == "SILICONFLOW_API_KEY":
                token = value.strip().strip("'\"")
                break
    if not token:
        raise ValueError("Missing SILICONFLOW_API_KEY")
    return token


def normalized(values):
    if len(values) != DIM or any(not math.isfinite(x) for x in values):
        raise ValueError("Invalid embedding")
    norm = math.sqrt(sum(x*x for x in values))
    if not norm:
        raise ValueError("Empty vector")
    return array("f", (x/norm for x in values))


def embed(cfg, texts):
    if not texts or len(texts) > 8 or any(not t.strip() or len(t) > 100 or not t.isprintable() or
            SECRET.search(t) or PRIVATE.search(t) for t in texts):
        raise ValueError("Provide short anonymous search text")
    body = json.dumps(dict(input=texts, model=MODEL, dimensions=DIM), ensure_ascii=False).encode()
    req = urllib.request.Request(ENDPOINT, body, {
        "Content-Type": "application/json", "Authorization": "Bearer " + credential(cfg)})
    try:
        client = urllib.request.build_opener(NoRedirect())
        with client.open(req, timeout=22) as response:
            buf = bytearray()
            while chunk := response.read(8192):
                buf.extend(chunk)
                if len(buf) > 524288:
                    raise ValueError("Unexpected response size")
                time.sleep(len(chunk) / 262144)
        rows = sorted(json.loads(buf)["data"], key=lambda v: v["index"])
        if [v["index"] for v in rows] != list(range(len(texts))):
            raise ValueError("Incomplete batch")
        return [normalized(x["embedding"]) for x in rows]
    except urllib.error.HTTPError as exc:
        raise ValueError(f"Embedding HTTP {exc.code}") from None
    except (OSError, KeyError, TypeError, json.JSONDecodeError) as exc:
        raise ValueError(f"Embedding unavailable ({type(exc).__name__})") from None


def cache_key(text):
    return digest(f"{MODEL}/{DIM}/{text}")


def cached(db, text):
    row = db.execute("select data from vectors where key=?", (cache_key(text),)).fetchone()
    return array("f", row[0]) if row else None


def pending(db):
    return [r[0] for r in db.execute("select distinct focus from cards where focus<>''")
            if cached(db, r[0]) is None]


def sync(db, cfg, limit):
    texts = pending(db)[:limit]
    for i in range(0, len(texts), 8):
        batch = texts[i:i+8]
        vectors = embed(cfg, batch)
        with db:
            db.executemany("insert or ignore into vectors values(?,?)",
                           [(cache_key(t), v.tobytes()) for t, v in zip(batch, vectors)])
    return {"embedded": len(texts), "remaining": len(pending(db))}


def search(db, cfg, args):
    rows = {r["id"]: r for r in db.execute("select * from cards order by day desc, id desc")
            if (not args.manual or r["manual"]) and (not args.unwritten or not r["written"])
            and (not args.since or args.since <= r["day"])
            and (not args.until or args.until > r["day"])
            and (not args.facet or args.facet == r["facet"])
            and r["id"] not in args.exclude}
    scores, reasons, warnings = {}, {}, []
    def vote(ids, reason):
        for rank, i in enumerate(ids, 1):
            scores[i] = scores.get(i, 0) + 1/(25+rank)
            reasons.setdefault(i, []).append(reason)

    queries = [q for q in [args.query, *args.focus] if q.strip()]
    if not queries:
        # Round robin across topic and source for an open-ended writing request.
        groups = {}
        for i, r in rows.items():
            groups.setdefault((r["facet"], r["origin"]), []).append(i)
        order = [g[k] for k in range(max(map(len, groups.values()), default=0))
                 for g in groups.values() if len(g) > k]
        vote(order, "browse")
    else:
        terms_seen = set()
        for q in queries:
            tokens = list(dict.fromkeys(terms(q).split()))[:120]
            if tokens and tuple(tokens) not in terms_seen:
                expr = " OR ".join(f'"{t}"' for t in tokens)
                found = db.execute("select rowid from words where words match ? order by rank", (expr,))
                vote([r[0] for r in found if r[0] in rows][:50], "words")
                terms_seen.add(tuple(tokens))
        exact = [i for i, r in rows.items() if args.query and any(
            args.query.lower() in r[k].lower() for k in ("title", "quote", "thought", "focus"))]
        vote(exact, "exact")
        if args.focus:
            vectors = {i: cached(db, r["focus"]) for i, r in rows.items() if r["focus"]}
            vectors = {i: v for i, v in vectors.items() if v is not None}
            if len(vectors) < len(rows):
                warnings.append(f"Embedding coverage {len(vectors)}/{len(rows)}")
            if vectors:
                try:
                    for q in embed(cfg, args.focus):
                        sim = {i: sum(a*b for a, b in zip(q, v)) for i, v in vectors.items()}
                        vote(sorted(sim, key=sim.get, reverse=True)[:30], "vector")
                except (ValueError, OSError) as exc:
                    warnings.append(f"Text only: {exc}")
    order = sorted(scores, key=scores.get, reverse=True)
    result = []
    for i in order[:args.limit]:
        out = present(rows[i])
        out["matched"] = reasons[i]
        result.append(out)
    return {"warnings": warnings, "candidates": result}
