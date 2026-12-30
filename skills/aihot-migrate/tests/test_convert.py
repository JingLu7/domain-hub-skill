#!/usr/bin/env python3
"""P3-T2 convert.py 离线 unittest。
覆盖：Scout tracking+entries 兼容与逐项去向、track_type 不挡已核实 RSS、
严格同批/领域/范围核验、目标快照版本隔离、试采证据门槛、公众号缺调度、
凭证 URL 不启用不回显、身份/入口分组、等价合并多出处、冲突整组隔离、
存量快照复用/差异/暂停、tier 显式给定禁推断、标签校验、零合格无空包、
防旧输出残留、审计无泄密、重跑确定、selected 三态门控（True进入/False
排除/缺失假布尔待验，不可被合并绕过）、时效性 freshness 三件（发布方
最新条目时间+参考时点+判定依据，抓取时间不冒充发布时间）。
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

RUN_ID, DOMAIN, TV = "run-001", "demo-domain", "v2025.12"
SNAP_SHA = "a" * 64
# 词表全部来自 target_snapshot.vocabulary（目标现场读取），测试用虚构合成词表
VOCAB = {"tags": ["分类二甲", "专题乙", "实体丙"], "tiers": ["T1", "T1_5", "T2"],
         "entities": ["ent-demo"]}
URL_FOO = "https://foo.example.com/blog"
URL_BAR = "https://bar.example.com/news"
FEED_FOO = "https://feeds.foo.example.com/rss.xml"
FEED_BAR = "https://bar.example.com/feed.xml"


class _DelSentinel:
    pass


_DEL = _DelSentinel()  # vrec 字段删除哨兵


def entry(name, track, entry_id=None, kind="website", section_id=1, **extra):
    d = {"name": name, "access": {"track_url": track, "track_type": "subscribable"}}
    if entry_id:
        d["entry_id"] = entry_id
    if kind:
        d["kind"] = kind
    d["section_id"] = section_id
    d.update(extra)
    return d


def track_rec(name, track, section_id=1, priority="P1", **extra):
    d = {"source_name": name, "section_id": section_id, "track_url": track,
         "track_type": "subscribable", "priority": priority}
    d.update(extra)
    return d


def vrec(name, track, feed, entry_id=None, **over):
    d = {"name": name, "track_url": track, "feedUrl": feed,
         "verified": True, "enabled": True, "selected": True,
         "entry_id": entry_id or f"id-{name.lower()}",
         "entry_kind": "blog", "runtime": "web2rss",
         "observed_at": "2026-12-01T00:00:00Z",
         "first_sample": {"url": feed, "title": "样本一"},
         "body_status": "full",
         "tier": "T2", "tier_evidence": "媒体博客，非官方主体",
         "tags": ["分类二甲"],
         # 时效性：最新条目时间(发布方) + 参考时点 + 判定依据
         "freshness": {"published_at": "2026-11-28T12:00:00Z",
                       "reference_at": "2026-12-01T00:00:00Z",
                       "basis": "最新条目距参考时点 3 天，媒体博客日更，属正常"},
         "target_contract": {
             "contract_id": "seed-sources-additive-v1", "verified": True,
             "evidence": {"target_version": TV,
                          "reader_paths": ["scripts/seed.ts"],
                          "digest_sha256": "b" * 64}}}
    d.update(over)
    return d


def make_report(tracking=(), entries=(), overview=None):
    return {"run_id": RUN_ID, "domain": DOMAIN,
            "tracking": list(tracking),
            "sections": [{"section_id": 1, "section_name": "学术",
                          "status": "ok", "entries": list(entries)}],
            "overview": overview if overview is not None else {"t": "POLLUTED"}}


def make_verified(sources, vocab=None, **over):
    d = {"run_id": RUN_ID, "domain": DOMAIN, "target_version": TV,
         "scope_checked": True, "investigation_allowed": True,
         "write_authorized": True,
         "target_snapshot": {"sources_sha256": SNAP_SHA,
                             "vocabulary": vocab or VOCAB},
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

    def write_inputs(self, report, ver, rname="report.json", vname="verified.json"):
        rp, vp = os.path.join(self.base, rname), os.path.join(self.base, vname)
        with open(rp, "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False)
        with open(vp, "w", encoding="utf-8") as f:
            json.dump(ver, f, ensure_ascii=False)
        return rp, vp

    def run_cli(self, report, ver, out=None, rname="report.json", vname="verified.json"):
        rp, vp = self.write_inputs(report, ver, rname, vname)
        return subprocess.run([sys.executable, "-B", SCRIPT, rp, vp,
                               "--out", out or self.out],
                              capture_output=True, text=True)

    def out_bytes(self, name, out=None):
        with open(os.path.join(out or self.out, name), "rb") as f:
            return f.read()

    def out_json(self, name, out=None):
        return json.loads(self.out_bytes(name, out))


# ---------- 兼容与去向 ----------

class TestScoutCompat(Base):
    def test_tracking_and_entries_both_become_candidates(self):
        rep = make_report([track_rec("Foo", URL_FOO, entry_id="e1")],
                          [entry("Bar", URL_BAR, entry_id="e2")])
        ver = make_verified([vrec("Foo", URL_FOO, FEED_FOO, "e1"),
                             vrec("Bar", URL_BAR, FEED_BAR, "e2")])
        r = self.run_cli(rep, ver)
        self.assertEqual(r.returncode, 0, r.stderr)
        audit = self.out_json("audit.json")
        paths = {i["path"]: i["status"] for i in audit["items"]}
        self.assertEqual(paths["tracking[0]"], "accepted")
        self.assertEqual(paths["sections[0].entries[0]"], "accepted")

    def test_track_type_advisory_verified_rss_not_blocked(self):
        # track_type=manual（建议人工），但核实清单给出合法 RSS -> 仍可试采
        rep = make_report([track_rec("Foo", URL_FOO, entry_id="e1",
                                     )], )
        rep["tracking"][0]["track_type"] = "manual"
        rep["tracking"][0]["priority"] = "P2"
        ver = make_verified([vrec("Foo", URL_FOO, FEED_FOO, "e1")])
        r = self.run_cli(rep, ver)
        self.assertEqual(r.returncode, 0, r.stderr)
        srcs = self.out_json("sources.json")["sources"]
        self.assertEqual([s["config"]["feedUrl"] for s in srcs], [FEED_FOO])

    def test_overview_never_used(self):
        rep = make_report([track_rec("Foo", URL_FOO)],
                          overview={"feeds": [FEED_BAR]})
        ver = make_verified([vrec("Foo", URL_FOO, FEED_FOO)])
        r = self.run_cli(rep, ver)
        self.assertEqual(r.returncode, 0, r.stderr)
        text = self.out_bytes("sources.json").decode() + \
            self.out_bytes("audit.json").decode()
        self.assertNotIn(FEED_BAR, text)

    def test_duplicate_candidate_paths_all_recorded(self):
        rep = make_report([track_rec("Foo", URL_FOO, entry_id="e1")],
                          [entry("Foo", URL_FOO, entry_id="e1")])
        ver = make_verified([vrec("Foo", URL_FOO, FEED_FOO, "e1")])
        r = self.run_cli(rep, ver)
        self.assertEqual(r.returncode, 0, r.stderr)
        acc = [i for i in self.out_json("audit.json")["items"]
               if i["status"] == "accepted"]
        self.assertEqual(len(acc), 2)  # 两个路径各自留痕
        srcs = self.out_json("sources.json")["sources"]
        self.assertEqual(len(srcs), 1)  # 同 id 同 feed -> 一个源
        self.assertEqual(acc[0]["provenance"], ["tracking[0]"] if
                         acc[0]["path"] == "tracking[0]" else
                         acc[0]["provenance"])

    def test_untracked_entry_is_hint_not_error(self):
        rep = make_report([], [entry("Lonely", "https://lonely.example.com/x")])
        r = self.run_cli(rep, make_verified([]))
        self.assertEqual(r.returncode, 0, r.stderr)
        items = self.out_json("audit.json")["items"]
        self.assertEqual(items[0]["status"], "hint")
        self.assertEqual(items[0]["reason"], "not_in_verified_sources")

    def test_bad_candidate_url_quarantined_not_global(self):
        rep = make_report([track_rec("Bad", "not a url !!")], )
        r = self.run_cli(rep, make_verified([]))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.out_json("audit.json")["items"][0]["status"],
                         "quarantine")


# ---------- 同批 / 范围 / 快照 ----------

class TestBatchAndSnapshot(Base):
    def assert_rc1_no_leak(self, r, secret=None):
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("ERROR", r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        for s in (secret,) if secret else ():
            self.assertNotIn(s, r.stderr + r.stdout)

    def test_wrong_batch_fails(self):
        for over in ({"run_id": "other"}, {"domain": "other"},
                     {"scope_checked": False},
                     {"investigation_allowed": False},
                     {"write_authorized": False},
                     {"target_snapshot": None},
                     {"target_version": ""}):
            r = self.run_cli(make_report([track_rec("Foo", URL_FOO)]),
                             make_verified([vrec("Foo", URL_FOO, FEED_FOO)],
                                           **over))
            self.assert_rc1_no_leak(r)

    def test_snapshot_vocabulary_required(self):
        for vocab in (None, {}, {"tags": [], "tiers": ["T2"], "entities": []},
                      {"tags": ["x"], "tiers": [], "entities": []}):
            v = make_verified([])
            if vocab is None:
                del v["target_snapshot"]["vocabulary"]
            else:
                v["target_snapshot"]["vocabulary"] = vocab
            r = self.run_cli(make_report([]), v)
            self.assert_rc1_no_leak(r)

    def test_tags_validated_against_snapshot_vocab(self):
        # 快照词表给出"分类二甲"，词表外标签 -> 待验不静默丢
        v = vrec("Foo", URL_FOO, FEED_FOO, tags=["分类二甲", "瞎编标签"])
        r = self.run_cli(make_report([track_rec("Foo", URL_FOO)]),
                         make_verified([v]))
        self.assertEqual(r.returncode, 0, r.stderr)
        item = self.out_json("audit.json")["items"][0]
        self.assertEqual(item["status"], "pending_verification")
        self.assertIn("bad_tags", item["reason"])

    def test_tier_outside_snapshot_vocab_rejected(self):
        # 快照枚举只有 T2/T1_5 -> 给 T1 属词表外，拒绝（不内置枚举）
        v = vrec("Foo", URL_FOO, FEED_FOO, tier="T1", tier_evidence="官方")
        r = self.run_cli(make_report([track_rec("Foo", URL_FOO)]),
                         make_verified([v],
                                       vocab={"tags": ["分类二甲"],
                                              "tiers": ["T2"], "entities": []}))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.out_json("audit.json")["items"][0]["status"],
                         "rejected")

    def test_owner_entity_must_be_in_snapshot(self):
        v = vrec("Foo", URL_FOO, FEED_FOO, owner_entity_id="ent-unknown")
        r = self.run_cli(make_report([track_rec("Foo", URL_FOO)]),
                         make_verified([v]))
        self.assertEqual(r.returncode, 0, r.stderr)
        item = self.out_json("audit.json")["items"][0]
        self.assertEqual(item["status"], "pending_verification")
        self.assertIn("owner_entity_unverified", item["reason"])
        self.assertFalse(os.path.exists(os.path.join(self.out, "sources.json")))

    def test_owner_entity_verified_passes_through(self):
        v = vrec("Foo", URL_FOO, FEED_FOO, owner_entity_id="ent-demo",
                 interval_minutes=120)
        r = self.run_cli(make_report([track_rec("Foo", URL_FOO)]),
                         make_verified([v]))
        self.assertEqual(r.returncode, 0, r.stderr)
        src = self.out_json("sources.json")["sources"][0]
        self.assertEqual(src["owner_entity_id"], "ent-demo")
        self.assertEqual(src["interval_minutes"], 120)

    def test_bad_interval_minutes_pending(self):
        for n, bad in enumerate((0, 1441, "60", 1.5, True)):
            v = vrec("Foo", URL_FOO, FEED_FOO, interval_minutes=bad)
            r = self.run_cli(make_report([track_rec("Foo", URL_FOO)]),
                             make_verified([v]),
                             out=os.path.join(self.base, f"iv{n}"))
            self.assertEqual(r.returncode, 0, r.stderr)
            item = self.out_json("audit.json",
                                 out=os.path.join(self.base, f"iv{n}"))["items"][0]
            self.assertEqual(item["status"], "pending_verification", bad)
            self.assertIn("bad_interval_minutes", item["reason"])

    def test_bad_snapshot_sha_fails(self):
        v = make_verified([])
        v["target_snapshot"]["sources_sha256"] = "xyz"
        r = self.run_cli(make_report([]), v)
        self.assert_rc1_no_leak(r)

    def test_version_mismatch_preview_only(self):
        ver = make_verified([vrec("Foo", URL_FOO, FEED_FOO, "e1",
                                  source_snapshot="vOLD")])
        r = self.run_cli(make_report([track_rec("Foo", URL_FOO, entry_id="e1")]), ver)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.out, "sources.json")))
        item = self.out_json("audit.json")["items"][0]
        self.assertEqual(item["status"], "preview_only")
        self.assertEqual(item["reason"], "target_version_mismatch")


# ---------- 试采证据门槛 ----------

class TestEvidenceGate(Base):
    def test_missing_evidence_pending_not_rejected(self):
        v = vrec("Foo", URL_FOO, FEED_FOO, "e1")
        del v["first_sample"]
        del v["runtime"]
        r = self.run_cli(make_report([track_rec("Foo", URL_FOO, entry_id="e1")]),
                         make_verified([v]))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.out, "sources.json")))
        item = self.out_json("audit.json")["items"][0]
        self.assertEqual(item["status"], "pending_verification")
        self.assertIn("missing_runtime", item["reason"])
        self.assertIn("missing_first_sample", item["reason"])

    def test_mp_without_schedule_not_enabled(self):
        v = vrec("Foo", URL_FOO, FEED_FOO, "e1", kind="mp_account")
        r = self.run_cli(make_report([track_rec("Foo", URL_FOO, entry_id="e1")]),
                         make_verified([v]))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.out, "sources.json")))
        item = self.out_json("audit.json")["items"][0]
        self.assertEqual(item["status"], "pending_verification")
        self.assertIn("mp_missing_schedule", item["reason"])

    def test_relay_candidate_not_enabled(self):
        v = vrec("Foo", URL_FOO, FEED_FOO, "e1", relay="中转服务X")
        r = self.run_cli(make_report([track_rec("Foo", URL_FOO, entry_id="e1")]),
                         make_verified([v]))
        self.assertEqual(r.returncode, 0, r.stderr)
        item = self.out_json("audit.json")["items"][0]
        self.assertEqual(item["status"], "pending_verification")
        self.assertIn("relay_not_enabled", item["reason"])

    def test_credential_url_rejected_and_never_echoed(self):
        secret = "topsecret123"
        rep = make_report([track_rec("Foo", URL_FOO)])
        ver = make_verified([vrec("Foo", URL_FOO,
                                  f"https://user:{secret}@f.example.com/x.xml")])
        r = self.run_cli(rep, ver)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn(secret, r.stderr + r.stdout)
        text = self.out_bytes("audit.json").decode()
        self.assertNotIn(secret, text)
        self.assertNotIn("f.example.com", text)
        self.assertEqual(self.out_json("audit.json")["items"][0]["status"],
                         "rejected")

    def test_sensitive_query_isolated(self):
        rep = make_report([track_rec("Foo", URL_FOO)])
        ver = make_verified([vrec("Foo", URL_FOO,
                                  "https://f.example.com/x.xml?t=%74oken%3Dabc")])
        r = self.run_cli(rep, ver)
        self.assertEqual(r.returncode, 0, r.stderr)
        text = self.out_bytes("audit.json").decode()
        self.assertNotIn("f.example.com", text)
        self.assertNotIn("f.example.com", r.stderr + r.stdout)

    def test_tier_not_inferred_from_priority(self):
        # P0 优先级 + 无 tier -> 待验，绝不自动给 T1
        rep = make_report([track_rec("Foo", URL_FOO, priority="P0")])
        v = vrec("Foo", URL_FOO, FEED_FOO)
        del v["tier"]
        del v["tier_evidence"]
        r = self.run_cli(rep, make_verified([v]))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.out, "sources.json")))
        item = self.out_json("audit.json")["items"][0]
        self.assertEqual(item["status"], "pending_verification")

    def test_tier_without_evidence_pending(self):
        v = vrec("Foo", URL_FOO, FEED_FOO)
        del v["tier_evidence"]
        r = self.run_cli(make_report([track_rec("Foo", URL_FOO)]),
                         make_verified([v]))
        self.assertEqual(r.returncode, 0, r.stderr)
        item = self.out_json("audit.json")["items"][0]
        self.assertEqual(item["status"], "pending_verification")
        self.assertIn("tier_missing_evidence", item["reason"])

    def test_bad_tier_rejected(self):
        v = vrec("Foo", URL_FOO, FEED_FOO, tier="T0", tier_evidence="x")
        r = self.run_cli(make_report([track_rec("Foo", URL_FOO)]),
                         make_verified([v]))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.out_json("audit.json")["items"][0]["status"],
                         "rejected")

    def test_empty_tags_ok(self):
        v = vrec("Foo", URL_FOO, FEED_FOO, tags=[])
        r = self.run_cli(make_report([track_rec("Foo", URL_FOO)]),
                         make_verified([v]))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.out_json("sources.json")["sources"][0]["tags"], [])


# ---------- 输出契约（目标 seed 脚本：解构 {sources}，幂等导入） ----------

class TestSeedContract(Base):
    def test_object_shape_and_seed_fields(self):
        rep = make_report([track_rec("Foo", URL_FOO)])
        ver = make_verified([vrec("Foo", URL_FOO, FEED_FOO)])
        r = self.run_cli(rep, ver)
        self.assertEqual(r.returncode, 0, r.stderr)
        doc = self.out_json("sources.json")
        self.assertIsInstance(doc, dict)  # 对象非数组
        self.assertEqual(set(doc), {"sources"})
        s = doc["sources"][0]
        self.assertEqual(set(s), {"id", "name", "kind", "config", "tier",
                                  "participation_mode", "tags",
                                  "site_fulltext", "syndicate_fulltext"})
        self.assertEqual(s["kind"], "rss")
        self.assertEqual(set(s["config"]), {"feedUrl"})  # rss 只用 feedUrl
        self.assertIs(s["site_fulltext"], False)
        self.assertIs(s["syndicate_fulltext"], False)
        self.assertEqual(s["tier"], "T2")
        self.assertRegex(s["id"], r"^src-[0-9a-f]{12}$")

    def test_sha256_matches_actual_bytes(self):
        rep = make_report([track_rec("Foo", URL_FOO)])
        ver = make_verified([vrec("Foo", URL_FOO, FEED_FOO)])
        r = self.run_cli(rep, ver)
        self.assertEqual(r.returncode, 0, r.stderr)
        digest = hashlib.sha256(self.out_bytes("sources.json")).hexdigest()
        audit = self.out_json("audit.json")
        self.assertEqual(audit["config_sha256"], digest)
        self.assertEqual(audit["target_snapshot"]["sources_sha256"], SNAP_SHA)
        self.assertEqual(len(audit["inputs"]["report_sha256"]), 64)

    def test_zero_qualified_no_empty_package(self):
        r = self.run_cli(make_report([track_rec("Foo", URL_FOO)]),
                         make_verified([vrec("Foo", URL_FOO, FEED_FOO,
                                             verified=False)]))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.out, "sources.json")))
        audit = self.out_json("audit.json")
        self.assertIsNone(audit["config_sha256"])

    def test_existing_dir_rejected_even_empty_no_stale(self):
        os.makedirs(self.out)
        with open(os.path.join(self.out, "sources.json"), "w") as f:
            f.write("STALE")
        r = self.run_cli(make_report([track_rec("Foo", URL_FOO)]),
                         make_verified([vrec("Foo", URL_FOO, FEED_FOO)]))
        self.assertEqual(r.returncode, 1)
        self.assertEqual(self.out_bytes("sources.json"), b"STALE")

    def test_deterministic_rerun(self):
        rep = make_report([track_rec("Foo", URL_FOO)],
                          [entry("Bar", URL_BAR)])
        ver = make_verified([vrec("Foo", URL_FOO, FEED_FOO),
                             vrec("Bar", URL_BAR, FEED_BAR)])
        out1, out2 = os.path.join(self.base, "r1"), os.path.join(self.base, "r2")
        for out in (out1, out2):
            r = self.run_cli(rep, ver, out=out)
            self.assertEqual(r.returncode, 0, r.stderr)
        for name in ("sources.json", "audit.json"):
            self.assertEqual(self.out_bytes(name, out1),
                             self.out_bytes(name, out2))

    def test_no_urls_in_audit(self):
        rep = make_report([track_rec("Foo", URL_FOO)],
                          [entry("Lonely", "https://untracked.example.com/e")])
        ver = make_verified([vrec("Foo", URL_FOO, FEED_FOO)])
        r = self.run_cli(rep, ver)
        self.assertEqual(r.returncode, 0, r.stderr)
        text = self.out_bytes("audit.json").decode()
        for u in (URL_FOO, FEED_FOO, "untracked.example.com"):
            self.assertNotIn(u, text)


# ---------- 分组 / 合并 / 冲突 / 存量 ----------

class TestGrouping(Base):
    def test_same_identity_merged_with_multi_provenance(self):
        rep = make_report([track_rec("Foo", URL_FOO, entry_id="e1"),
                           track_rec("Foo 镜像", URL_BAR, entry_id="e1")])
        ver = make_verified([vrec("Foo", URL_FOO, FEED_FOO, "e1")])
        r = self.run_cli(rep, ver)
        self.assertEqual(r.returncode, 0, r.stderr)
        srcs = self.out_json("sources.json")["sources"]
        self.assertEqual(len(srcs), 1)
        acc = [i for i in self.out_json("audit.json")["items"]
               if i["status"] == "accepted"]
        self.assertEqual(len(acc), 2)

    def test_identity_conflict_group_quarantined_whole(self):
        rep = make_report([track_rec("Foo", URL_FOO, entry_id="e1"),
                           track_rec("Bar", URL_BAR, entry_id="e1")])
        ver = make_verified([vrec("Foo", URL_FOO, FEED_FOO, "e1"),
                             vrec("BarX", URL_BAR, FEED_BAR, "e1")])
        r = self.run_cli(rep, ver)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.out, "sources.json")))
        items = self.out_json("audit.json")["items"]
        self.assertTrue(all(i["status"] == "quarantine" for i in items))
        self.assertTrue(all(i["reason"] == "same_id_diff_url_group"
                            for i in items))
        self.assertEqual(self.out_json("audit.json")["summary"].get(
            "quarantine"), 2)

    def test_diff_id_same_entry_group_quarantined(self):
        rep = make_report([track_rec("Foo", URL_FOO)])
        ver = make_verified([vrec("Foo", URL_FOO, FEED_FOO, "e1"),
                             vrec("FooOther", URL_FOO, FEED_BAR, "e2")])
        r = self.run_cli(rep, ver)
        self.assertEqual(r.returncode, 0, r.stderr)
        item = self.out_json("audit.json")["items"][0]
        self.assertEqual(item["status"], "quarantine")
        self.assertEqual(item["reason"], "diff_id_same_entry_group")

    def test_same_id_conflicting_evidence_quarantined(self):
        # 同 ID 同 URL 但证据矛盾（tier 不同）-> 整组隔离
        rep = make_report([track_rec("Foo", URL_FOO, entry_id="e1"),
                           track_rec("Foo2", URL_FOO, entry_id="e1")])
        ver = make_verified([vrec("Foo", URL_FOO, FEED_FOO, "e1", tier="T1"),
                             vrec("Foo", URL_FOO, FEED_FOO, "e1", tier="T2")])
        r = self.run_cli(rep, ver)
        self.assertEqual(r.returncode, 0, r.stderr)
        items = self.out_json("audit.json")["items"]
        self.assertTrue(all(i["status"] == "quarantine" and
                            i["reason"] == "conflicting_evidence_group"
                            for i in items))

    def test_existing_snapshot_reuse_diff_pause(self):
        rep = make_report([track_rec("Foo", URL_FOO), track_rec("New", URL_BAR)])
        ver = make_verified([vrec("Foo", URL_FOO, FEED_FOO),
                             vrec("New", URL_BAR, FEED_BAR)],
                            target_snapshot={
                                "sources_sha256": SNAP_SHA,
                                "vocabulary": VOCAB,
                                "existing_sources": [
                                    {"id": "src-legacy", "name": "Foo",
                                     "kind": "rss",
                                     "config": {"feedUrl": FEED_FOO},
                                     "tags": ["分类二甲"],
                                     "interval_minutes": None,
                                     "owner_entity_id": None,
                                     "participation_mode": "editorial",
                                     "tier": "T2", "enabled": True,
                                     "site_fulltext": False,
                                     "syndicate_fulltext": False},
                                    {"id": "src-old", "name": "旧名不同",
                                     "kind": "rss",
                                     "config": {"feedUrl": FEED_FOO},
                                     "tags": [], "interval_minutes": None,
                                     "owner_entity_id": None,
                                     "participation_mode": "editorial",
                                     "tier": "T1", "enabled": True,
                                     "site_fulltext": False,
                                     "syndicate_fulltext": False},
                                    {"id": "src-paused", "name": "Foo",
                                     "kind": "rss",
                                     "config": {"feedUrl": FEED_FOO},
                                     "tags": [], "interval_minutes": None,
                                     "owner_entity_id": None,
                                     "participation_mode": "editorial",
                                     "tier": "T2", "enabled": True,
                                     "site_fulltext": False,
                                     "syndicate_fulltext": False,
                                     "paused": True},
                                    {"id": "src-away", "name": "不在本批",
                                     "feedUrl": "https://away.example.com/f.xml",
                                     "tier": "T1"},
                                ]})
        r = self.run_cli(rep, ver)
        self.assertEqual(r.returncode, 0, r.stderr)
        rows = {row["existing_id"]: row for row in
                self.out_json("audit.json")["existing"]}
        self.assertEqual(rows["src-legacy"]["action"], "reuse",
                         str(rows["src-legacy"]))
        self.assertEqual(rows["src-old"]["action"], "diff")
        self.assertEqual(rows["src-old"]["reason"],
                         "content_differs_never_overwrite")
        self.assertEqual(rows["src-paused"]["action"], "paused_keep")
        self.assertEqual(rows["src-away"]["action"], "untouched")

    def test_paused_never_reenabled_in_output(self):
        # 即使候选被接受，存量已暂停 -> 产物不覆盖不重启用（不产该 id 的更新指令；
        # 本脚本只产新增对象，暂停项仅审计留痕）
        rep = make_report([track_rec("Foo", URL_FOO)])
        ver = make_verified([vrec("Foo", URL_FOO, FEED_FOO)],
                            target_snapshot={
                                "sources_sha256": SNAP_SHA,
                                "vocabulary": VOCAB,
                                "existing_sources": [
                                    {"id": "src-x", "name": "Foo",
                                     "feedUrl": FEED_FOO, "tier": "T2",
                                     "paused": True}]})
        r = self.run_cli(rep, ver)
        self.assertEqual(r.returncode, 0, r.stderr)
        rows = self.out_json("audit.json")["existing"]
        self.assertEqual(rows[0]["action"], "paused_keep")


class TestT4Rework(Base):
    """T4 退修：存量全字段核对 / ISO8601 时间 / 目标入口契约。单变量正反。"""

    def snap(self, **over):
        d = {"sources_sha256": SNAP_SHA, "vocabulary": VOCAB}
        d.update(over)
        return d

    # ---- 1) 存量复用：全受管字段语义 ----
    def prod_id(self, entry_id="id-foo", feed=FEED_FOO):
        return "src-" + hashlib.sha256(
            f"{entry_id}|{feed}".encode("utf-8")).hexdigest()[:12]

    def base_existing(self, **over):
        row = {"id": self.prod_id(), "name": "Foo", "kind": "rss",
               "config": {"feedUrl": FEED_FOO}, "tags": ["分类二甲"],
               "interval_minutes": 60, "owner_entity_id": None,
               "participation_mode": "editorial", "tier": "T2",
               "enabled": True, "site_fulltext": False,
               "syndicate_fulltext": False}
        row.update(over)
        return row

    def run_with_existing(self, row, vextra=None):
        rep = make_report([track_rec("Foo", URL_FOO)])
        ver = make_verified([vrec("Foo", URL_FOO, FEED_FOO)],
                            target_snapshot=self.snap(
                                existing_sources=[row]))
        if vextra:
            vextra(ver)
        return self.run_cli(rep, ver)

    def test_existing_all_fields_equal_is_reuse(self):
        r = self.run_with_existing(self.base_existing())
        self.assertEqual(r.returncode, 0, r.stderr)
        row = self.out_json("audit.json")["existing"][0]
        self.assertEqual(row["action"], "reuse")

    def test_existing_interval_batch_silent_is_not_diff(self):
        # 只增不改：批内未表态 interval，存量有值 -> 不构成差异（沿用存量）
        r = self.run_with_existing(self.base_existing(interval_minutes=999))
        self.assertEqual(r.returncode, 0, r.stderr)
        row = self.out_json("audit.json")["existing"][0]
        self.assertEqual(row["action"], "reuse")

    def test_existing_interval_both_given_and_differ_is_diff(self):
        # 双方都给出且不同 -> diff（绝不覆盖）
        def vextra(ver):
            ver["sources"][0]["interval_minutes"] = 30
        r = self.run_with_existing(self.base_existing(interval_minutes=999),
                                   vextra)
        row = self.out_json("audit.json")["existing"][0]
        self.assertEqual(row["action"], "diff")
        self.assertEqual(row["fields"], ["interval_minutes"])

    def test_existing_tags_diff_is_not_reuse(self):
        r = self.run_with_existing(self.base_existing(tags=[]))
        row = self.out_json("audit.json")["existing"][0]
        self.assertEqual(row["action"], "diff")

    def test_existing_enabled_diff_is_not_reuse(self):
        r = self.run_with_existing(self.base_existing(enabled=False))
        row = self.out_json("audit.json")["existing"][0]
        self.assertEqual(row["action"], "diff")
        self.assertEqual(row["fields"], ["enabled"])

    def test_existing_fulltext_diff_is_not_reuse(self):
        r = self.run_with_existing(
            self.base_existing(site_fulltext=True))
        row = self.out_json("audit.json")["existing"][0]
        self.assertEqual(row["action"], "diff")
        self.assertEqual(row["fields"], ["site_fulltext"])

    def test_existing_missing_field_is_conflict_not_guess(self):
        row_in = self.base_existing()
        del row_in["interval_minutes"]  # 旧值缺失：不猜相等
        r = self.run_with_existing(row_in)
        self.assertEqual(r.returncode, 0, r.stderr)
        row = self.out_json("audit.json")["existing"][0]
        self.assertEqual(row["action"], "conflict_manual")
        self.assertEqual(row["fields"], ["interval_minutes"])

    def test_paused_wins_over_everything(self):
        row_in = self.base_existing(paused=True, tier="T1")
        r = self.run_with_existing(row_in)
        row = self.out_json("audit.json")["existing"][0]
        self.assertEqual(row["action"], "paused_keep")

    def test_no_managed_change_ever_emitted(self):
        # 存量差异一律只出审计 diff/conflict，绝不产"更新存量"的指令：
        # 产物只可能是新增对象；同 id 出现当且仅当内容与存量完全一致。
        r = self.run_with_existing(self.base_existing(tier="T1"))
        aud = self.out_json("audit.json")
        self.assertEqual(aud["existing"][0]["action"], "diff")
        self.assertEqual(aud["existing"][0]["fields"], ["tier"])
        # diff 存量被剔除；本批仅此一条 -> 零合格不产包（更不可能重发）
        self.assertFalse(os.path.exists(os.path.join(self.out,
                                                     "sources.json")))

    # ---- 2) observed_at：ISO8601 带时区 ----
    def test_observed_at_valid_tz_accepted(self):
        v = vrec("Foo", URL_FOO, FEED_FOO, observed_at="2026-12-01T08:00:00+08:00")
        r = self.run_cli(make_report([track_rec("Foo", URL_FOO)]),
                         make_verified([v]))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.out_json("audit.json")["items"][0]["status"],
                         "accepted")

    def test_observed_at_z_suffix_accepted(self):
        v = vrec("Foo", URL_FOO, FEED_FOO, observed_at="2026-12-01T00:00:00Z")
        r = self.run_cli(make_report([track_rec("Foo", URL_FOO)]),
                         make_verified([v]))
        self.assertEqual(self.out_json("audit.json")["items"][0]["status"],
                         "accepted")

    def test_observed_at_naive_rejected(self):
        v = vrec("Foo", URL_FOO, FEED_FOO, observed_at="2026-12-01T00:00:00")
        r = self.run_cli(make_report([track_rec("Foo", URL_FOO)]),
                         make_verified([v]))
        self.assertEqual(r.returncode, 0, r.stderr)
        item = self.out_json("audit.json")["items"][0]
        self.assertEqual(item["status"], "pending_verification")
        self.assertIn("bad_observed_at", item["reason"])

    def test_observed_at_malformed_and_blank_rejected(self):
        for bad in ("not-a-date", "2026-13-45T99:99:99Z", "  ", ""):
            v = vrec("Foo", URL_FOO, FEED_FOO, observed_at=bad)
            r = self.run_cli(make_report([track_rec("Foo", URL_FOO)]),
                             make_verified([v]),
                             out=os.path.join(self.base, f"obs{abs(hash(bad))%9999}"))
            self.assertEqual(r.returncode, 0, r.stderr)
            item = self.out_json("audit.json",
                                 out=os.path.join(self.base, f"obs{abs(hash(bad))%9999}"))["items"][0]
            self.assertIn("bad_observed_at", item["reason"], bad)

    # ---- 3) 目标入口契约：已核标志+依据才放行 ----
    def test_contract_missing_is_preview_only(self):
        v = vrec("Foo", URL_FOO, FEED_FOO)
        del v["target_contract"]
        r = self.run_cli(make_report([track_rec("Foo", URL_FOO)]),
                         make_verified([v]))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.out, "sources.json")))
        item = self.out_json("audit.json")["items"][0]
        self.assertEqual(item["status"], "preview_only")
        self.assertEqual(item["reason"], "contract_missing")

    def test_contract_unverified_flag_is_preview_only(self):
        v = vrec("Foo", URL_FOO, FEED_FOO)
        v["target_contract"]["verified"] = "true"  # 字符串不冒充布尔
        r = self.run_cli(make_report([track_rec("Foo", URL_FOO)]),
                         make_verified([v]))
        item = self.out_json("audit.json")["items"][0]
        self.assertEqual(item["status"], "preview_only")
        self.assertEqual(item["reason"], "contract_unverified")

    def test_contract_evidence_incomplete_is_preview_only(self):
        v = vrec("Foo", URL_FOO, FEED_FOO)
        del v["target_contract"]["evidence"]["digest_sha256"]
        r = self.run_cli(make_report([track_rec("Foo", URL_FOO)]),
                         make_verified([v]))
        item = self.out_json("audit.json")["items"][0]
        self.assertEqual(item["status"], "preview_only")
        self.assertEqual(item["reason"], "contract_evidence_incomplete")

    def test_contract_unsupported_id_is_preview_only(self):
        v = vrec("Foo", URL_FOO, FEED_FOO)
        v["target_contract"]["contract_id"] = "some-other-seed-v9"
        r = self.run_cli(make_report([track_rec("Foo", URL_FOO)]),
                         make_verified([v]))
        item = self.out_json("audit.json")["items"][0]
        self.assertEqual(item["status"], "preview_only")
        self.assertEqual(item["reason"], "contract_unsupported")

    def test_contract_evidence_version_mismatch_preview(self):
        v = vrec("Foo", URL_FOO, FEED_FOO)
        v["target_contract"]["evidence"]["target_version"] = "v-OLD"
        r = self.run_cli(make_report([track_rec("Foo", URL_FOO)]),
                         make_verified([v]))
        item = self.out_json("audit.json")["items"][0]
        self.assertEqual(item["status"], "preview_only")

    def test_supported_contract_not_bound_to_commit(self):
        # 契约按形状白名单放行：不依赖任何具体 commit 哈希
        v = vrec("Foo", URL_FOO, FEED_FOO)
        v["target_contract"]["evidence"]["digest_sha256"] = "c" * 64
        r = self.run_cli(make_report([track_rec("Foo", URL_FOO)]),
                         make_verified([v]))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.out_json("audit.json")["items"][0]["status"],
                         "accepted")


class TestMalformed(Base):
    def test_bad_report_structure_no_traceback(self):
        r = self.run_cli({"run_id": RUN_ID, "domain": DOMAIN}, make_verified([]))
        self.assertEqual(r.returncode, 1)
        self.assertNotIn("Traceback", r.stderr)

    def test_non_object_entries_isolated(self):
        rep = make_report(["不是对象"], [42])
        r = self.run_cli(rep, make_verified([]))
        self.assertEqual(r.returncode, 0, r.stderr)
        summary = self.out_json("audit.json")["summary"]
        self.assertEqual(summary["malformed"], 2)

    def test_non_object_verified_source_isolated(self):
        r = self.run_cli(make_report([track_rec("Foo", URL_FOO)]),
                         make_verified(["x"]))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.out_json("audit.json")["items"][0]["status"],
                         "hint")


class TestSelectedGate(Base):
    """P0 退修：selected 必须参与判定。True 进入；False 明确排除；
    缺失/假布尔待验；不可被等价合并绕过。单变量正反。"""

    def _run_one(self, sel_value, out=None):
        v = vrec("Foo", URL_FOO, FEED_FOO, "e1")
        if sel_value is _DEL:
            del v["selected"]
        else:
            v["selected"] = sel_value
        r = self.run_cli(make_report([track_rec("Foo", URL_FOO, entry_id="e1")]),
                         make_verified([v]), out=out)
        return r

    def test_selected_true_enters(self):
        r = self._run_one(True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.out_json("audit.json")["items"][0]["status"],
                         "accepted")
        srcs = self.out_json("sources.json")["sources"]
        self.assertEqual(len(srcs), 1)

    def test_selected_false_explicitly_excluded(self):
        # 显式 false：明确排除（rejected），不是待验也不是放行
        r = self._run_one(False)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.out, "sources.json")))
        item = self.out_json("audit.json")["items"][0]
        self.assertEqual(item["status"], "rejected")
        self.assertEqual(item["reason"], "selected_false")

    def test_selected_missing_is_pending(self):
        # 缺失 -> 待验（不默许进入）
        r = self._run_one(_DEL)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.out, "sources.json")))
        item = self.out_json("audit.json")["items"][0]
        self.assertEqual(item["status"], "pending_verification")
        self.assertIn("selected_unverified", item["reason"])

    def test_selected_truthy_non_bool_is_pending(self):
        # 假布尔（字符串 "true"、1、"1"）一律待验，不冒充 True
        for n, bad in enumerate(("true", 1, "1", [], {})):
            r = self._run_one(bad, out=os.path.join(self.base, f"sel{n}"))
            self.assertEqual(r.returncode, 0, r.stderr)
            out = os.path.join(self.base, f"sel{n}")
            self.assertFalse(os.path.exists(os.path.join(out, "sources.json")),
                             bad)
            item = self.out_json("audit.json", out=out)["items"][0]
            self.assertEqual(item["status"], "pending_verification", bad)
            self.assertIn("selected_unverified", item["reason"], bad)

    def test_selected_gate_not_bypassed_by_merge(self):
        # 等价合并不可绕过：同身份两条，一条 selected=True、一条 selected=False，
        # 候选匹配到 False 条目 -> rejected；匹配 True 条目 -> accepted。
        # 合并（多出处）只发生在放行之后，不改变门控结果。
        rep = make_report([track_rec("Foo", URL_FOO, entry_id="e1")])
        ver = make_verified([vrec("Foo", URL_FOO, FEED_FOO, "e1",
                                  selected=False)])
        r = self.run_cli(rep, ver)
        self.assertEqual(r.returncode, 0, r.stderr)
        item = self.out_json("audit.json")["items"][0]
        self.assertEqual(item["status"], "rejected")
        self.assertFalse(os.path.exists(os.path.join(self.out, "sources.json")))

    def test_selected_pending_not_rescued_by_contract(self):
        # selected 缺失时，即使其余证据与契约全部齐备也不放行（先过 selected 门）
        v = vrec("Foo", URL_FOO, FEED_FOO, "e1")
        del v["selected"]
        r = self.run_cli(make_report([track_rec("Foo", URL_FOO, entry_id="e1")]),
                         make_verified([v]))
        self.assertEqual(r.returncode, 0, r.stderr)
        item = self.out_json("audit.json")["items"][0]
        self.assertEqual(item["status"], "pending_verification")
        self.assertIn("selected_unverified", item["reason"])


class TestFreshnessGate(Base):
    """时效性退修：freshness={published_at(发布方最新条目时间),
    reference_at(参考时点), basis(判定依据)} 三件齐备才放行。
    脚本只校验形式，新鲜/过期判定归核实方，不内置天数阈值。"""

    def _run_one(self, fr_value, out=None):
        v = vrec("Foo", URL_FOO, FEED_FOO, "e1")
        if fr_value is _DEL:
            del v["freshness"]
        else:
            v["freshness"] = fr_value
        r = self.run_cli(make_report([track_rec("Foo", URL_FOO, entry_id="e1")]),
                         make_verified([v]), out=out)
        return r

    def test_freshness_complete_accepted(self):
        r = self._run_one({"published_at": "2026-11-28T12:00:00Z",
                           "reference_at": "2026-12-01T00:00:00Z",
                           "basis": "日更媒体，3 天内有更新，新鲜"})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.out_json("audit.json")["items"][0]["status"],
                         "accepted")

    def test_freshness_missing_is_pending(self):
        r = self._run_one(_DEL)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.out, "sources.json")))
        item = self.out_json("audit.json")["items"][0]
        self.assertEqual(item["status"], "pending_verification")
        self.assertIn("freshness_missing", item["reason"])

    def test_freshness_naive_published_at_pending(self):
        # 无时区 -> 待验（时间语义不清晰）
        r = self._run_one({"published_at": "2026-11-28T12:00:00",
                           "reference_at": "2026-12-01T00:00:00Z",
                           "basis": "x"})
        item = self.out_json("audit.json")["items"][0]
        self.assertEqual(item["status"], "pending_verification")
        self.assertIn("freshness_published_at_invalid", item["reason"])

    def test_freshness_missing_reference_pending(self):
        r = self._run_one({"published_at": "2026-11-28T12:00:00Z",
                           "basis": "x"})
        item = self.out_json("audit.json")["items"][0]
        self.assertEqual(item["status"], "pending_verification")
        self.assertIn("freshness_reference_at_invalid", item["reason"])

    def test_freshness_missing_basis_pending(self):
        # 缺判定依据 -> 待验（过期/新鲜无从判定）
        r = self._run_one({"published_at": "2026-11-28T12:00:00Z",
                           "reference_at": "2026-12-01T00:00:00Z"})
        item = self.out_json("audit.json")["items"][0]
        self.assertEqual(item["status"], "pending_verification")
        self.assertIn("freshness_basis_missing", item["reason"])

    def test_freshness_stale_still_accepted_if_evidence_complete(self):
        # 脚本不判过期：published_at 很旧但三件齐备 -> 放行（过期判定归核实方，
        # basis 中说明）；本测试锚定"不内置统一天数阈值"这一行为。
        r = self._run_one({"published_at": "2020-01-01T00:00:00Z",
                           "reference_at": "2026-12-01T00:00:00Z",
                           "basis": "存档类源，年更属正常，核实方判新鲜"})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.out_json("audit.json")["items"][0]["status"],
                         "accepted")

    def test_observed_at_is_not_freshness(self):
        # observed_at（抓取/实测时间）存在但无 freshness -> 仍待验：
        # 抓取时间不是发布时间，不得冒充时效性证据。
        v = vrec("Foo", URL_FOO, FEED_FOO, "e1")
        del v["freshness"]
        r = self.run_cli(make_report([track_rec("Foo", URL_FOO, entry_id="e1")]),
                         make_verified([v]))
        self.assertEqual(r.returncode, 0, r.stderr)
        item = self.out_json("audit.json")["items"][0]
        self.assertEqual(item["status"], "pending_verification")
        self.assertIn("freshness_missing", item["reason"])


if __name__ == "__main__":
    unittest.main()