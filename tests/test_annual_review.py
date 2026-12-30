"""The story skill runs from its own folder without a vendor CLI or network."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
STAMP = "2025-05-01T09:00:00Z"


def dump(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


def stream(path, *rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")


def read(path):
    return json.loads(path.read_bytes())


class Review(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.skill = self.base / "annual-review"
        shutil.copytree(ROOT / "annual-review", self.skill)
        self.run_dir = self.base / "私人目录"
        self.plan = self.run_dir / "private" / "plan"
        self.export = self.base / "导出.jsonl"
        self.environment = dict(os.environ, PATH="", HOME=str(self.base), USERPROFILE=str(self.base),
                                CODEX_HOME=str(self.base / "unused"), CODEX_THREAD_ID="current")
        self.row = dict(thread="one", source="garden", time=STAMP, turn="1", user="我种下了薄荷。", reply="记下了。")

    def cli(self, script, *args, ok=True):
        r = subprocess.run([sys.executable, "-B", "-X", "utf8", self.skill / "scripts" / (script + ".py"), *map(str, args)],
                           cwd=self.base, env=self.environment, capture_output=True, encoding="utf-8", timeout=30)
        self.assertEqual(r.returncode == 0, ok, r.stderr or r.stdout)
        return r.stdout if ok else r.stderr

    def session(self, action, *args):
        return json.loads(self.cli("sessions", action, "--out", self.plan, *args))

    def scan(self, *args):
        return self.session("scan", "--timezone", "UTC", "--year", 2025, *args)

    def pieces(self):
        return [json.loads(s) for f in sorted(self.plan.glob("batches/*/input.jsonl"))
                for s in f.read_bytes().splitlines()]

    def test_explicit_sources_and_boundaries(self):
        base = ["scan", "--out", self.plan, "--year", "2025", "--timezone", "UTC"]
        self.cli("sessions", *base, ok=False)
        self.assertFalse(self.plan.exists())
        self.cli("sessions", *base, "--agent", "pi", self.base, ok=False)
        self.cli("sessions", *base, "--agent", "unsupported", self.base, ok=False)
        self.cli("sessions", *base, "--input", self.export, ok=False)
        self.assertFalse(self.plan.exists())
        stream(self.export, self.row, dict(self.row, user="conflicting record"))
        self.cli("sessions", *base, "--input", self.export, ok=False)
        self.assertFalse(self.plan.exists())

    def test_only_approved_inputs_dates_and_scrubbing(self):
        stream(self.base / "unused/sessions/private.jsonl",
               {"type": "session_meta", "payload": {"id": "unapproved"}},
               {"type": "event_msg", "timestamp": STAMP, "payload": {"type": "user_message", "message": "secretly"}})
        stream(self.export, self.row, self.row, dict(self.row, source="second"),
               dict(self.row, thread="current"), dict(self.row, thread="omit"),
               dict(self.row, thread="late", time="2025-12-31T22:00:00-04:00"),
               dict(self.row, thread="early", time="2025-01-01T04:00:00+08:00"),
               dict(self.row, thread="unsupported", time="2025-01-01T04:00:00"),
               {"time": STAMP, "thread": "one", "role": "tool", "text": "should not appear"},
               {"time": STAMP, "thread": "one", "role": "user", "source": "garden", "id": "2",
                "text": "联系 sample@example.test\n| 密码 | hidden-phrase | \nhttps://example.test/?id=abc\nApp Secret\nDO_NOT_SHOW"})
        coverage = self.scan("--input", self.export, "--exclude-thread", "omit")["coverage"]
        self.assertEqual(coverage["platforms"], {"garden": 1, "second": 1})
        self.assertEqual(coverage["months"]["2025-05"]["selected_user_messages"], 3)
        self.assertEqual(coverage["gaps"]["duplicate_copies"], 2)
        self.assertEqual(coverage["gaps"]["undated_messages"], 2)
        text = " ".join(x["text"] for x in self.pieces())
        self.assertEqual(text.count("薄荷"), 2)
        for fragment in ("example.test", "hidden-phrase", "DO_NOT_SHOW", "secretly", "should not appear"):
            self.assertNotIn(fragment, text)

    def test_yearbook_export_and_native_same_raw_id(self):
        stream(self.export, {"ref": "R1", "platform": "custom", "thread": "T1",
                             "time": "2025-03-06T09:12:00", "user": "画了花架", "reply": "建议试装"})
        root = self.base / "claude"
        stream(root / "projects/p/T1.jsonl", {"type": "user", "sessionId": "T1",
                "timestamp": STAMP, "message": {"content": "花架装好了"}})
        cov = self.scan("--input", self.export, "--agent", "claude-code", root)["coverage"]
        self.assertEqual(cov["platforms"], {"custom": 1, "claude-code": 1})
        self.assertEqual(cov["gaps"]["local_time_assumed"], 1)
        self.assertEqual(len(self.pieces()), 3)
        self.assertEqual(len(read(self.plan / "sources.json")["threads"]), 2)

    def test_budget_pause_resume_and_trace(self):
        stream(self.export, self.row)
        self.scan("--input", self.export, "--budget", 1)
        self.assertEqual(self.session("claim")["state"], "budget_limit")
        self.session("budget", "--budget", 50000)
        claim = self.session("claim")
        self.assertEqual(claim["state"], "active")
        directory = Path(claim["directory"])
        first = self.pieces()[0]["id"]
        args = ["--batch", claim["batch"]]
        trace = self.session("locate", *args, "--piece", first)
        self.assertEqual((trace["source"], trace["position"]), (str(self.export.resolve()), 1))
        self.cli("sessions", "finish", "--out", self.plan, *args, ok=False)
        for file in read(directory / "manifest.json")["reports"]:
            (directory / file).write_text("已核对 " + first, encoding="utf-8")
        self.session("pause", *args, "--through", first, "--actual-tokens", 100)
        self.assertEqual(self.session("claim")["from_line"], 2)
        done = self.session("finish", *args, "--actual-tokens", 90)
        self.assertEqual(done["progress"]["measured"], 190)
        self.assertEqual(self.session("claim")["state"], "complete")

    def test_split_utf8_and_preserve_order(self):
        stream(self.export, dict(self.row, user="种花🌱" * 1000, reply="好了"))
        summary = self.scan("--input", self.export, "--batch-tokens", 512, "--budget", 200000)
        self.assertGreater(summary["progress"]["states"]["pending"], 1)
        first = self.session("claim")
        self.assertEqual(first["state"], "active")
        self.assertEqual(self.session("claim")["state"], "waiting")
        self.assertEqual("".join(x["text"] for x in self.pieces()), "种花🌱" * 1000 + "好了")

    def test_distinct_threads_fractional_times_and_missing_budget(self):
        rows = [
            dict(source="other", thread=tid, time=1746090000 + frac, user=text)
            for tid in ("a", "b") for frac, text in ((0.9, "后一句"), (0.1, "前一句"))
        ]
        stream(self.export, *rows)
        self.scan("--input", self.export)
        self.assertEqual(self.session("claim")["state"], "budget_required")
        self.assertEqual([r["text"] for r in self.pieces()], ["前一句", "后一句"] * 2)
        self.session("budget", "--budget", 50000)
        bid = self.session("claim")["batch"]
        self.cli("sessions", "pause", "--out", self.plan, "--batch", bid, "--actual-tokens", 0, ok=False)
        self.assertEqual(self.session("status")["active"], [bid])

    def test_unselected_native_source_and_automatic_replies(self):
        claude, pi = self.base / "claude", self.base / "pi"
        stream(pi / "sessions/p/bad.jsonl", "invalid")
        stream(claude / "projects/p/chat.jsonl", *[
            {"type": role, "sessionId": "sample", "timestamp": STAMP, "message": {"content": text}}
            for role, text in [("user", "开始"), ("assistant", "好的"), ("user", "Automation: skip"),
                               ("assistant", "无人执行"), ("user", "后续")]
        ])
        cov = self.scan("--agent", "pi", pi, "--agent", "claude-code", claude, "--source", "claude-code")["coverage"]
        self.assertFalse(cov["gaps"])
        self.assertEqual([r["text"] for r in self.pieces()], ["开始", "好的", "后续"])

    def test_export_duplicate_ref_and_phone_adjacent_to_chinese(self):
        row = dict(ref="R1", thread="T1", platform="generic", time=STAMP, user="电话13812345678")
        stream(self.export, row, dict(row, user="冲突"))
        self.cli("sessions", "scan", "--out", self.plan, "--input", self.export,
                 "--year", "2025", "--timezone", "UTC", ok=False)
        stream(self.export, row, row)
        self.scan("--input", self.export)
        self.assertEqual([r["text"] for r in self.pieces()], ["电话〔已隐去〕"])

    def test_previous_direct_directory_option(self):
        root = self.base / "example"
        stream(root / "sessions/s.jsonl", {"type": "session_meta", "payload": {"id": "trial"}},
               {"type": "event_msg", "timestamp": STAMP, "payload": {"type": "user_message", "message": "换了花盆"}})
        self.scan("--codex", root)
        self.assertEqual([v["text"] for v in self.pieces()], ["换了花盆"])

    def test_usage_is_optional_and_explicit(self):
        raw = self.base / "stats.json"
        dump(raw, {"summary": {"lifetimeTokens": 100},
                   "dailyUsageBuckets": [{"startDate": "2025-04-01", "tokens": 0}]})
        self.cli("usage", ok=False)
        stats = json.loads(self.cli("usage", "--input", raw, "--daily"))
        self.assertEqual(stats["dailyUsageBuckets"][0]["tokens"], 0)
        dump(raw, {"summary": {"lifetimeTokens": -1}})
        self.cli("usage", "--input", raw, ok=False)

    def test_web_and_cards_are_separate_and_offline(self):
        self.cli("review", "init", self.run_dir, "--year", 2025, "--sources", "sessions", "--output", "both")
        config = self.run_dir / "review.json"
        draft = read(config)
        draft.update(intro={"title": "窗台上的春天"}, pages=[
            {"chapter": "薄荷", "title": "换盆", "body": "PRIVATE_TEXT</script>", "art": "book"}],
            cards=[{"title": "发芽", "headline": "窗边的绿意", "caption": "春天来了"}])
        dump(config, draft)
        out = self.base / "book"
        args = ["build", config, "--out", out, "--manual"]
        self.cli("review", *args)
        web, cards = [(out / name).read_text(encoding="utf8") for name in ("index.html", "cards.html")]
        self.assertNotIn("PRIVATE_TEXT</script>", web)
        self.assertIn("PRIVATE_TEXT", web)
        self.assertNotIn("PRIVATE_TEXT", cards)
        self.assertIn("发芽", cards)
        self.assertNotIn("Codex", web + cards)
        self.cli("review", *args, ok=False)
        draft["pages"][0]["photo"] = {"file": "no.jpg"}
        dump(config, draft)
        self.cli("review", "build", config, "--out", self.base / "another", "--manual", ok=False)


if __name__ == "__main__":
    unittest.main()
