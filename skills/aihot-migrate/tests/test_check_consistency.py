#!/usr/bin/env python3
"""check_consistency.py 离线 unittest。
覆盖：完整匹配、多旧行（实际多于预期）、少行（预期有实际无）、
暂停行（paused 不参与受管字段比对、不判差异）、字段不等、
重复 id/坏结构友好报错。运行: python3 -B -m unittest discover -s tests"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(os.path.dirname(HERE), "scripts", "check_consistency.py")


def src(sid, name="源", tier="T2", enabled=True, **over):
    d = {"id": sid, "name": name, "kind": "rss", "tier": tier,
         "enabled": enabled, "participation_mode": "editorial",
         "site_fulltext": False, "syndicate_fulltext": False}
    d.update(over)
    return d


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, name, doc):
        p = os.path.join(self.base, name)
        with open(p, "w", encoding="utf-8") as f:
            json.dump(doc, f, ensure_ascii=False)
        return p

    def run_check(self, expected, actual):
        ep = self.write("expected.json", {"sources": expected})
        ap = self.write("actual.json", {"sources": actual})
        r = subprocess.run([sys.executable, "-B", SCRIPT, ep, ap],
                           capture_output=True, text=True)
        return r


class TestConsistency(Base):
    def test_full_match_ok(self):
        exp = [src("a"), src("b", tier="T1")]
        r = self.run_check(exp, list(exp))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("OK", r.stdout)

    def test_missing_rows_reported(self):
        # 少行：预期有 a/b/c，实际只有 a/b -> c 缺失
        exp = [src("a"), src("b"), src("c")]
        r = self.run_check(exp, [src("a"), src("b")])
        self.assertEqual(r.returncode, 1)
        self.assertIn("MISSING", r.stderr)
        self.assertIn("c", r.stderr)

    def test_extra_old_rows_reported(self):
        # 多旧行：实际含预期没有的旧源 -> EXTRA
        exp = [src("a")]
        r = self.run_check(exp, [src("a"), src("old-1"), src("old-2")])
        self.assertEqual(r.returncode, 1)
        self.assertIn("EXTRA", r.stderr)
        self.assertIn("old-1", r.stderr)

    def test_field_diff_reported(self):
        exp = [src("a", tier="T2")]
        r = self.run_check(exp, [src("a", tier="T1")])
        self.assertEqual(r.returncode, 1)
        self.assertIn("DIFF", r.stderr)
        self.assertIn("tier", r.stderr)

    def test_paused_row_not_field_diff(self):
        # 暂停行：paused 不在受管字段比对内，不因此判差异
        exp = [src("a")]
        act = [src("a", paused=True)]
        r = self.run_check(exp, act)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_bare_array_actual_accepted(self):
        # 实际回读为裸数组也可接受
        ep = self.write("expected.json", {"sources": [src("a")]})
        ap = self.write("actual.json", [src("a")])
        r = subprocess.run([sys.executable, "-B", SCRIPT, ep, ap],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_duplicate_id_is_error(self):
        ep = self.write("expected.json", {"sources": [src("a")]})
        ap = self.write("actual.json", {"sources": [src("a"), src("a")]})
        r = subprocess.run([sys.executable, "-B", SCRIPT, ep, ap],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)
        self.assertNotIn("Traceback", r.stderr)

    def test_bad_structure_friendly(self):
        ep = self.write("expected.json", {"sources": [src("a")]})
        ap = os.path.join(self.base, "bad.json")
        with open(ap, "w") as f:
            f.write("{not json")
        r = subprocess.run([sys.executable, "-B", SCRIPT, ep, ap],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)
        self.assertNotIn("Traceback", r.stderr)


if __name__ == "__main__":
    unittest.main()
