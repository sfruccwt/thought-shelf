import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from shelf.store import card, connect, review
from shelf.__main__ import parser, run
from shelf.search import DIM, embed, normalized, sync


class ShelfTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=Path.cwd())
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.notes = root / "notes"
        self.notes.mkdir()
        self.logs = root / "sessions"
        self.logs.mkdir()
        self.cfg = {"root": str(self.notes), "db": str(root / "test.db"), "sessions": str(self.logs)}
        self.db = connect(self.cfg["db"])
        self.addCleanup(self.db.close)
        self.sample = dict(day="2026-01-02", ref="demo#L2", title="排水",
                           quote="我发现花盆里有积水", focus="花盆积水的危害", facet="法")

    def cmd(self, *argv):
        args = parser().parse_args(["--config", "demo", *argv])
        with self.db:
            return run(self.db, self.cfg, args)

    def test_scan_review_incremental_and_history(self):
        f = self.notes / "2026-01-02.md"
        f.write_text(self.sample["quote"], encoding="utf8")
        self.assertEqual(self.cmd("scan", "--since", "2026-01-02", "--until", "2026-01-03")["added"], 1)
        self.assertIsNone(self.cmd("status")["through"])
        self.assertEqual(self.cmd("scan")["added"], 0)
        row = self.cmd("queue", "--match", "积水")[0]
        with self.assertRaises(ValueError), self.db:
            review(self.db, {"cards": [self.sample, dict(self.sample, key=row["key"], quote="unseen")]})
        self.assertEqual(self.cmd("status")["cards"], 0)
        review(self.db, {"cards": [dict(self.sample, key=row["key"])]})
        self.assertFalse(self.cmd("queue"))
        f.write_text("我发现排水之后又有新的变化", encoding="utf8")
        self.assertEqual(self.cmd("scan")["added"], 1)
        self.assertEqual(self.cmd("scan")["added"], 0)
        self.assertEqual(self.cmd("show", "1")["quote"], self.sample["quote"])

    def test_message_filter_and_append(self):
        log = self.logs / "rollout-demo.jsonl"
        def send(kind, **payload):
            with log.open("a", encoding="utf8") as f:
                from datetime import datetime
                print(json.dumps(dict(type=kind, timestamp=datetime.now().isoformat(), payload=payload)), file=f)
        send("session_meta", cwd=str(self.notes), source="vscode")
        def message(role, text):
            send("response_item", type="message", role=role, content=[dict(type="input_text", text=text)])
        message("assistant", "我发现这个问题了")
        message("user", "# AGENTS.md instructions for a workspace")
        message("user", "为什么开花之前会有落叶？")
        self.assertEqual(self.cmd("scan")["added"], 1)
        message("user", "我想知道应该什么时候施肥")
        self.assertEqual(self.cmd("scan")["added"], 1)
        self.assertEqual(len(self.cmd("queue")), 2)
        self.assertIn("#byte=", self.cmd("queue")[0]["ref"])

    def test_manual_recall_and_reuse(self):
        i = card(self.db, self.sample)
        self.assertEqual(i, card(self.db, dict(self.sample, manual=True, ref="demo#L9")))
        self.assertEqual(self.cmd("search", "--manual", "花盆")["candidates"][0]["id"], i)
        self.cmd("written", str(i), "essay")
        self.assertFalse(self.cmd("search", "--unwritten")["candidates"])
        self.assertTrue(self.cmd("search", "积水")["candidates"])
        self.assertIn("做事方法", self.cmd("show", "1")["facet"])

    @patch("shelf.search.embed")
    def test_hybrid_and_cache(self, remote):
        def vector(which):
            return normalized([1 if i == which else 0 for i in range(DIM)])
        remote.side_effect = lambda _, texts: [vector(int("讲解" in q)) for q in texts]
        card(self.db, self.sample)
        card(self.db, dict(self.sample, quote="展览", focus="展览讲解技巧"))
        self.assertEqual(sync(self.db, {}, 10)["embedded"], 2)
        self.assertEqual(sync(self.db, {}, 10)["embedded"], 0)
        self.assertEqual(remote.call_count, 1)
        result = self.cmd("search", "花盆", "--focus", "暴雨后植物护理")
        self.assertEqual(result["candidates"][0]["matched"], ["words", "exact", "vector"])
        self.assertEqual(remote.call_args.args[1], ["暴雨后植物护理"])
        remote.side_effect = ValueError("unavailable")
        result = self.cmd("search", "花盆", "--focus", "植物")
        self.assertTrue(result["warnings"])
        self.assertEqual(result["candidates"][0]["id"], 1)

    def test_no_outbound_raw(self):
        for bad in ("https://example.org", "word\ntext", "a"*101, "a@example.org", "12345678"):
            with self.assertRaises(ValueError):
                embed({}, [bad])
        with patch("shelf.search.embed") as remote:
            card(self.db, dict(self.sample, focus=""))
            sync(self.db, {}, 5)
            self.cmd("search", "本地查询")
            remote.assert_not_called()
