#!/usr/bin/env python3
"""P3-T2 convert.py 离线 unittest（新结构：顶层 tracking，track_url≠feedUrl）。
运行: python3 -B -m unittest discover -s tests"""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(os.path.dirname(HERE), "scripts", "convert.py")
sys.path.insert(0, os.path.dirname(SCRIPT))
import convert  # noqa: E402

RUN_ID, DOMAIN, TV = "run-001", "ai-agent", "v2025.12"
URL_FOO = "https://foo.example.com/blog"
URL_BAR = "https://bar.example.com/news"
FEED_FOO = "https://feeds.foo.example.com/rss.xml"
FEED_BAR = "https://bar.example.com/feed.xml"


def cand(name, track):
    return {"source_name": name, "section_id": "s1", "track_url": track,
            "track_type": "website"}


def vrec(name, track, feed, **over):
    d = {"name": name, "track_url": track, "feedUrl": feed, "verified": True,
         "enabled": True, "schedule": "verified", "evidence": "ev-1"}
    d.update(over)
    return d


def make_report(tracking, entries=(), overview=None):
    return {"run_id": RUN_ID, "domain": DOMAIN, "tracking": tracking,
            "sections": [{"section_id": "s1",
                          "entries": [{"access": {"track_url": u}}
                                      for u in entries]}],
            "overview": overview if overview is not None else {"t": "POLLUTED"}}


def make_verified(sources, **over):
    d = {"run_id": RUN_ID, "domain": DOMAIN, "target_version": TV,
         "scope_checked": True, "investigation_allowed": True,
         "sources": sources}
    d.update(over)
    return d


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = self.tmp.name
        self.out = os.path.join(self.base, "newdir")

    def tearDown(self):
        self.tmp.cleanup()

    def run_cli(self, report, ver):
        rp, vp = os.path.join(self.base, "report.json"), \
            os.path.join(self.base, "verified.json")
        with open(rp, "w", encoding="utf-8") as f:
            json.dump(report, f)
        with open(vp, "w", encoding="utf-8") as f:
            json.dump(ver, f)
        return subprocess.run([sys.executable, "-B", SCRIPT, rp, vp,
                               "--out", self.out],
                              capture_output=True, text=True)

    def out_bytes(self, name):
        with open(os.path.join(self.out, name), "rb") as f:
            return f.read()

    def out_json(self, name):
        return json.loads(self.out_bytes(name))


class TestHappyPath(Base):
    def test_top_level_tracking_and_distinct_feed(self):
        rep = make_report([cand("Foo", URL_FOO), cand("Bar", URL_BAR)])
        ver = make_verified([vrec("Foo", URL_FOO, FEED_FOO),
                             vrec("Bar", URL_BAR, FEED_BAR)])
        r = self.run_cli(rep, ver)
        self.assertEqual(r.returncode, 0, r.stderr)
        srcs = self.out_json("sources.json")
        self.assertEqual([s["name"] for s in srcs], ["Foo", "Bar"])
        self.assertEqual([s["config"]["feedUrl"] for s in srcs],
                         [FEED_FOO, FEED_BAR])
        for s in srcs:
            self.assertRegex(s["id"], r"^src-[0-9a-f]{12}$")
        audit = self.out_json("audit.json")
        self.assertEqual(audit["summary"]["accepted"], 2)
        self.assertEqual(audit["target_version"], TV)
        self.assertEqual(audit["batch"]["run_id"], RUN_ID)

    def test_output_exact_whitelist(self):
        rep = make_report([cand("Foo", URL_FOO)])
        ver = make_verified([vrec("Foo", URL_FOO, FEED_FOO)])
        r = self.run_cli(rep, ver)
        self.assertEqual(r.returncode, 0, r.stderr)
        for s in self.out_json("sources.json"):
            self.assertEqual(set(s), {"id", "name", "kind", "config",
                                      "site_fulltext", "syndicate_fulltext"})
            self.assertEqual(set(s["config"]), {"feedUrl"})
            self.assertEqual(s["kind"], "rss")
            self.assertFalse(s["site_fulltext"])
            self.assertFalse(s["syndicate_fulltext"])

    def test_sha256_matches_actual_bytes(self):
        rep = make_report([cand("Foo", URL_FOO), cand("FooDup", URL_FOO)])
        ver = make_verified([vrec("Foo", URL_FOO, FEED_FOO)])
        r = self.run_cli(rep, ver)
        self.assertEqual(r.returncode, 0, r.stderr)
        digest = hashlib.sha256(self.out_bytes("sources.json")).hexdigest()
        self.assertEqual(self.out_json("audit.json")["config_sha256"], digest)

    def test_same_feed_same_name_merge(self):
        rep = make_report([cand("Foo A", URL_FOO), cand("Foo B", URL_BAR)])
        ver = make_verified([vrec("Foo", URL_FOO, FEED_FOO),
                             vrec("Foo", URL_BAR, FEED_FOO)])
        r = self.run_cli(rep, ver)
        self.assertEqual(r.returncode, 0, r.stderr)
        srcs = self.out_json("sources.json")
        self.assertEqual(len(srcs), 1)
        self.assertEqual(srcs[0]["name"], "Foo")
        audit = self.out_json("audit.json")
        self.assertEqual(audit["summary"]["merged"], 1)
        merged = [i for i in audit["items"] if i["status"] == "merged"]
        self.assertEqual(len(merged), 1)

    def test_overview_never_used(self):
        rep = make_report([cand("Foo", URL_FOO)],
                          overview={"feeds": [FEED_BAR]})
        ver = make_verified([vrec("Foo", URL_FOO, FEED_FOO)])
        r = self.run_cli(rep, ver)
        self.assertEqual(r.returncode, 0, r.stderr)
        urls = [s["config"]["feedUrl"] for s in self.out_json("sources.json")]
        self.assertNotIn(FEED_BAR, urls)


class TestQuarantineAndRejects(Base):
    def assert_rc1_no_leak(self, r, secret):
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("ERROR", r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        if secret:
            self.assertNotIn(secret, r.stderr + r.stdout)

    def test_conflict_quarantined_others_still_ok(self):
        rep = make_report([cand("Foo", URL_FOO), cand("Bar", URL_BAR)])
        ver = make_verified([
            vrec("Foo", URL_FOO, FEED_FOO),
            vrec("FooX", URL_FOO, FEED_FOO),          # 同 track 矛盾
            vrec("FooY", URL_FOO, "https://other.example.com/f.xml"),
            vrec("Bar", URL_BAR, FEED_BAR)])
        r = self.run_cli(rep, ver)
        self.assertEqual(r.returncode, 0, r.stderr)
        srcs = self.out_json("sources.json")
        self.assertEqual([s["name"] for s in srcs], ["Bar"])
        audit = self.out_json("audit.json")
        self.assertEqual(audit["summary"]["quarantined"], 1)
        self.assertEqual(audit["summary"]["accepted"], 1)
        items = {i["source_name"]: i for i in audit["items"]
                 if i["status"] in ("quarantined", "accepted")}
        self.assertEqual(items["Foo"]["reason"], "conflicting_verified_records")

    def test_feed_name_conflict_group_rejected_others_ok(self):
        rep = make_report([cand("Foo", URL_FOO), cand("FooDup", URL_BAR),
                           cand("Bar", "https://baz.example.com")])
        ver = make_verified([
            vrec("Foo", URL_FOO, FEED_FOO),
            vrec("FooOther", URL_BAR, FEED_FOO),      # 同 feed 异名
            vrec("Bar", "https://baz.example.com",
                 "https://baz.example.com/feed.xml")])
        r = self.run_cli(rep, ver)
        self.assertEqual(r.returncode, 0, r.stderr)
        srcs = self.out_json("sources.json")
        self.assertEqual([s["name"] for s in srcs], ["Bar"])
        audit = self.out_json("audit.json")
        self.assertEqual(audit["summary"]["rejected"], 2)
        reasons = [i["reason"] for i in audit["items"]
                   if i["status"] == "rejected"]
        self.assertEqual(reasons.count("feed_name_conflict"), 2)

    def test_unverified_paused_missing_evidence_isolated(self):
        rep = make_report([cand("A", URL_FOO), cand("B", URL_BAR),
                           cand("C", "https://baz.example.com")])
        ver = make_verified([
            vrec("A", URL_FOO, FEED_FOO, verified=False),
            vrec("B", URL_BAR, FEED_BAR, evidence="  "),
            vrec("C", "https://baz.example.com",
                 "https://baz.example.com/f.xml", enabled=False)])
        r = self.run_cli(rep, ver)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.out, "sources.json")))
        audit = self.out_json("audit.json")
        self.assertIsNone(audit["config_sha256"])
        reasons = [i["reason"] for i in audit["items"]]
        self.assertIn("unverified_or_disabled", reasons)
        self.assertEqual(reasons.count("unverified_or_disabled"), 2)
        self.assertIn("no_evidence", reasons)

    def test_missing_top_level_tracking_fails(self):
        rep = make_report([])
        del rep["tracking"]
        r = self.run_cli(rep, make_verified([]))
        self.assertEqual(r.returncode, 1)
        self.assertIn("tracking", r.stderr)

    def test_empty_tracking_ok_audit_only(self):
        rep = make_report([], entries=["https://untracked.example.com/e"],
                          overview={"feeds": [FEED_FOO]})
        rep["sections"].append({"section_id": "s2", "entries": [
            {"access": {"track_url": URL_FOO}}]})
        r = self.run_cli(rep, make_verified([]))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.out, "sources.json")))
        audit = self.out_json("audit.json")
        self.assertIsNone(audit["config_sha256"])
        self.assertEqual(audit["summary"]["candidates"], 0)
        self.assertEqual(audit["summary"]["hints"], 2)  # 逐项保留缺口提示
        text = self.out_bytes("audit.json").decode("utf-8")
        self.assertNotIn(FEED_FOO, text)  # overview 仍不用
        self.assertNotIn(FEED_FOO, r.stdout + r.stderr)

    def test_wrong_batch(self):
        for over in ({"run_id": "other"}, {"domain": "other"},
                     {"scope_checked": False},
                     {"investigation_allowed": False}):
            r = self.run_cli(make_report([cand("Foo", URL_FOO)]),
                             make_verified([], **over))
            self.assert_rc1_no_leak(r, URL_FOO)

    def test_credentials_in_verified_feed_isolated_not_echoed(self):
        secret = "topsecret123"
        rep = make_report([cand("Foo", URL_FOO)])
        ver = make_verified([vrec("Foo", URL_FOO,
                                  f"https://user:{secret}@f.example.com/x.xml")])
        r = self.run_cli(rep, ver)
        self.assertEqual(r.returncode, 0, r.stderr)  # 条目隔离，不全局失败
        self.assertNotIn(secret, r.stderr + r.stdout)
        audit = self.out_json("audit.json")
        self.assertEqual(audit["items"][0]["status"], "rejected")
        self.assertEqual(audit["items"][0]["reason"], "bad_feed_url")
        text = self.out_bytes("audit.json").decode("utf-8")
        self.assertNotIn(secret, text)
        self.assertNotIn("f.example.com", text)

    def test_sensitive_query_encoded_isolated_not_echoed(self):
        rep = make_report([cand("Foo", URL_FOO)])
        ver = make_verified([vrec("Foo", URL_FOO,
                                  "https://f.example.com/x.xml?t=%74oken%3Dabc")])
        r = self.run_cli(rep, ver)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("f.example.com", r.stderr + r.stdout)
        text = self.out_bytes("audit.json").decode("utf-8")
        self.assertNotIn("f.example.com", text)
        self.assertEqual(self.out_json("audit.json")["items"][0]["reason"],
                         "bad_feed_url")

    def test_existing_dir_rejected_even_empty(self):
        os.makedirs(self.out)
        rep = make_report([cand("Foo", URL_FOO)])
        ver = make_verified([vrec("Foo", URL_FOO, FEED_FOO)])
        r = self.run_cli(rep, ver)
        self.assertEqual(r.returncode, 1)
        self.assertEqual(os.listdir(self.out), [])

    def test_no_output_urls_in_audit(self):
        rep = make_report([cand("Foo", URL_FOO)],
                          entries=["https://untracked.example.com/e"])
        ver = make_verified([vrec("Foo", URL_FOO, FEED_FOO)])
        r = self.run_cli(rep, ver)
        self.assertEqual(r.returncode, 0, r.stderr)
        text = self.out_bytes("audit.json").decode("utf-8")
        for u in (URL_FOO, FEED_FOO, "untracked.example.com"):
            self.assertNotIn(u, text)
        self.assertNotIn("feedUrl", text)
        self.assertTrue(any(i["status"] == "hint"
                            for i in self.out_json("audit.json")["items"]))

    def test_bad_report_structure_no_traceback(self):
        r = self.run_cli({"run_id": RUN_ID, "domain": DOMAIN},
                         make_verified([]))
        self.assert_rc1_no_leak(r, "")


if __name__ == "__main__":
    unittest.main()
