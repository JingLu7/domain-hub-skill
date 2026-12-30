#!/usr/bin/env python3
"""离线一致性核验：对比目标信源库实际全量回读与预期集合。

用法:
  python3 scripts/check_consistency.py EXPECTED.json ACTUAL.json [--strict]

- EXPECTED.json: 预期信源集合（人工维护或从 verified+audit 推导），
  对象 {sources:[{id, name?, enabled?, tier?, ...}]}；
- ACTUAL.json: 目标库全量回读（seed 后从目标实际存储导出的完整列表），
  形状同 convert.py 产物 {sources:[...]} 或裸数组 [...]。

核验维度（默认报告全部差异，不只看 ID）:
  1. ID 集合: 缺失（预期有、实际无）/ 多余（实际有、预期无）；
  2. 受管字段: enabled/tier/name 等逐字段比对（两边都给出的字段才比）；
  3. 恢复演练终态: 回滚/恢复后重跑本脚本，EXPECTED 应等于恢复前快照
     （脚本本身不执行恢复，只提供比对能力）。

退出码: 0=完全一致；1=有差异（逐条打印）；2=输入错误。
--strict: 任何差异（含多余/缺失/字段不等）都视为失败；默认同义。
仅标准库；不联网、不读凭据、不连接任何服务。
"""
import argparse
import json
import sys

MANAGED_FIELDS = ("id", "name", "kind", "tier", "enabled", "participation_mode",
                  "site_fulltext", "syndicate_fulltext", "interval_minutes",
                  "owner_entity_id", "tags")


class CheckError(Exception):
    pass


def load_sources(path, what):
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except OSError as e:
        raise CheckError(f"无法读取{what} {path}: {type(e).__name__}") from None
    try:
        doc = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        raise CheckError(f"无法解析{what} JSON {path}") from None
    if isinstance(doc, dict):
        srcs = doc.get("sources")
        if not isinstance(srcs, list):
            raise CheckError(f"{what} 为对象但缺少 sources 数组")
    elif isinstance(doc, list):
        srcs = doc
    else:
        raise CheckError(f"{what} 必须为对象 {{sources:[...]}} 或数组")
    out = {}
    for i, s in enumerate(srcs):
        if not isinstance(s, dict):
            raise CheckError(f"{what} sources[{i}] 不是对象")
        sid = s.get("id")
        if not isinstance(sid, str) or not sid:
            raise CheckError(f"{what} sources[{i}] 缺少非空 id")
        if sid in out:
            raise CheckError(f"{what} 存在重复 id: {sid}")
        out[sid] = s
    return out


def compare(expected, actual):
    """返回 (missing, extra, field_diffs) 三类差异列表。"""
    missing = sorted(set(expected) - set(actual))
    extra = sorted(set(actual) - set(expected))
    field_diffs = []
    for sid in sorted(set(expected) & set(actual)):
        e, a = expected[sid], actual[sid]
        for f in MANAGED_FIELDS:
            if f == "id":
                continue
            # 只比两边都给出的字段；缺失字段不猜相等（与 convert.py 同语义）
            if f in e and f in a and e[f] != a[f]:
                field_diffs.append({"id": sid, "field": f,
                                    "expected": e[f], "actual": a[f]})
    return missing, extra, field_diffs


def main(argv=None):
    ap = argparse.ArgumentParser(description="离线一致性核验（预期 vs 实际全量回读）")
    ap.add_argument("expected", help="预期信源集合 JSON")
    ap.add_argument("actual", help="实际全量回读 JSON")
    ap.add_argument("--strict", action="store_true",
                    help="任何差异都失败（默认行为相同，保留显式开关）")
    args = ap.parse_args(argv)
    try:
        expected = load_sources(args.expected, "预期")
        actual = load_sources(args.actual, "实际")
    except CheckError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 2
    missing, extra, field_diffs = compare(expected, actual)
    if not missing and not extra and not field_diffs:
        print(f"OK 一致: {len(expected)} 个源，ID 集合与受管字段全部匹配")
        return 0
    if missing:
        print(f"MISSING {len(missing)} 个（预期有、实际无）: {missing}",
              file=sys.stderr)
    if extra:
        print(f"EXTRA {len(extra)} 个（实际有、预期无）: {extra}", file=sys.stderr)
    for d in field_diffs:
        print(f"DIFF {d['id']}.{d['field']}: 预期={d['expected']!r} "
              f"实际={d['actual']!r}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except CheckError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        sys.exit(2)
    except Exception as e:  # 友好非零，无 traceback
        print(f"ERROR: 未预期错误 ({type(e).__name__})", file=sys.stderr)
        sys.exit(2)
