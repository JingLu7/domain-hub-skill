#!/usr/bin/env python3
"""P3-T2: 确定性转换 Scout 报告 + 接入方核实清单 -> 新站预览产物。

用法: python3 scripts/convert.py report.json verified.json --out NEWDIR
仅标准库；离线、不读凭据、拒绝写入已存在目录。
产物: sources.json(仅当有合格源) + audit.json；全局错误 -> 友好非零退出。
report 结构: 顶层 tracking 数组为唯一候选来源；sections[].entries 仅作
未追踪提示；overview 一律禁用。verified.sources[] 按 track_url 关联。
异常/日志/审计均不回显原始 URL（以数组下标代替）。
"""
import argparse
import hashlib
import json
import os
import re
import sys
from urllib.parse import unquote, urlsplit

SENSITIVE_QUERY_RE = re.compile(
    r"(?i)(token|secret|password|passwd|auth|api[-_]?key|access[-_]?key"
    r"|signature|credential|session[-_]?id|private[-_]?key)")
NAME_MAX = 200


class ConvertError(Exception):
    """全局错误：消息不含原始 URL；调用方据此非零退出。"""


def load_json(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError) as e:
        raise ConvertError(f"无法读取 JSON {path}: {type(e).__name__}") from None


def check_url(url, what):
    """校验 URL；失败抛 ConvertError，消息仅含位置不含原始 URL。"""
    if not isinstance(url, str) or not url.strip():
        raise ConvertError(f"{what}: 缺失或为空")
    if any(c.isspace() for c in url):
        raise ConvertError(f"{what}: 含空白字符")
    try:
        parts = urlsplit(url)
        parts.port  # 触发非法端口校验
    except ValueError:
        raise ConvertError(f"{what}: URL 非法") from None
    if parts.scheme not in ("http", "https"):
        raise ConvertError(f"{what}: 非 http(s)")
    if not parts.hostname:
        raise ConvertError(f"{what}: 缺少 hostname")
    if parts.username or parts.password:
        raise ConvertError(f"{what}: 含凭据")
    q = unquote(parts.query)  # 编码后的敏感参数同样拒绝
    if q and SENSITIVE_QUERY_RE.search(q):
        raise ConvertError(f"{what}: 敏感查询参数")
    return url.split("#", 1)[0]


# ---------- 输入解析 ----------

def parse_report(report):
    if not isinstance(report, dict):
        raise ConvertError("report 必须为对象")
    run_id = report.get("run_id")
    domain = report.get("domain")
    tracking = report.get("tracking")
    sections = report.get("sections")
    if not isinstance(run_id, str) or not run_id.strip():
        raise ConvertError("report 缺少非空 run_id")
    if not isinstance(domain, str) or not domain.strip():
        raise ConvertError("report 缺少非空 domain")
    if not isinstance(tracking, list):
        raise ConvertError("report 顶层 tracking 必须为数组")
    if not isinstance(sections, list):
        raise ConvertError("report 缺少 sections 数组")
    candidates = []
    for i, tr in enumerate(tracking):
        if not isinstance(tr, dict):
            raise ConvertError(f"tracking[{i}] 不是对象")
        name = tr.get("source_name")
        if not isinstance(name, str) or not name.strip():
            raise ConvertError(f"tracking[{i}] 缺少非空 source_name")
        url = check_url(tr.get("track_url"), f"tracking[{i}].track_url")
        candidates.append({"no": i, "name": name.strip(),
                           "section_id": tr.get("section_id"),
                           "track_url": url})
    tracked = {c["track_url"] for c in candidates}
    hints = []  # entries 仅补充未追踪提示，逐项保留（允许重复）
    for si, sec in enumerate(sections):
        if not isinstance(sec, dict):
            raise ConvertError(f"sections[{si}] 不是对象")
        for ei, en in enumerate(sec.get("entries") or []):
            acc = en.get("access") if isinstance(en, dict) else None
            u = acc.get("track_url") if isinstance(acc, dict) else None
            if isinstance(u, str) and u.strip() and u.strip() not in tracked:
                hints.append({"section_no": si, "entry_no": ei,
                              "section_id": sec.get("section_id")})
    return run_id.strip(), domain.strip(), candidates, hints


def parse_verified(ver, run_id, domain):
    if not isinstance(ver, dict):
        raise ConvertError("verified.json 必须为对象")
    if ver.get("run_id") != run_id:
        raise ConvertError("verified run_id 与 report 不匹配")
    if ver.get("domain") != domain:
        raise ConvertError("verified domain 与 report 不匹配")
    tv = ver.get("target_version")
    if not isinstance(tv, str) or not tv.strip():
        raise ConvertError("verified 缺少非空 target_version")
    if ver.get("scope_checked") is not True:
        raise ConvertError("verified scope_checked 必须为 true")
    if ver.get("investigation_allowed") is not True:
        raise ConvertError("verified investigation_allowed 必须为 true")
    sources = ver.get("sources")
    if not isinstance(sources, list):
        raise ConvertError("verified sources 必须为数组")
    groups = {}
    for i, item in enumerate(sources):
        if not isinstance(item, dict):
            raise ConvertError(f"verified.sources[{i}] 不是对象")
        rec = {"no": i, "name": None, "track": None, "feedUrl": None,
               "reason": None}
        try:
            rec["track"] = check_url(item.get("track_url"),
                                     f"verified.sources[{i}].track_url")
        except ConvertError:
            rec["reason"] = "bad_track_url"
        try:
            rec["feedUrl"] = check_url(item.get("feedUrl"),
                                       f"verified.sources[{i}].feedUrl")
        except ConvertError:
            if rec["reason"] is None:
                rec["reason"] = "bad_feed_url"
        name = item.get("name")
        if isinstance(name, str) and name.strip():
            rec["name"] = name.strip()
        elif rec["reason"] is None:
            rec["reason"] = "bad_name"
        if rec["reason"] is None and len(rec["name"]) > NAME_MAX:
            rec["reason"] = "name_too_long"
        if rec["reason"] is None and (item.get("verified") is not True
                                      or item.get("enabled") is not True):
            rec["reason"] = "unverified_or_disabled"
        if rec["reason"] is None and item.get("schedule") not in ("verified", "na"):
            rec["reason"] = "bad_schedule"
        if rec["reason"] is None:
            ev = item.get("evidence")
            if not (isinstance(ev, str) and ev.strip()):
                rec["reason"] = "no_evidence"
        if rec["track"] is not None:
            groups.setdefault(rec["track"], []).append(rec)
    resolved = {}
    for track, recs in groups.items():
        if len(recs) > 1:
            sigs = {(r["name"], r["feedUrl"], r["reason"]) for r in recs}
            if len(sigs) > 1:  # 同 track_url 互相矛盾 -> 整组隔离
                resolved[track] = {"conflict": True, "rec": None}
                continue
        resolved[track] = {"conflict": False, "rec": recs[0]}
    return tv.strip(), resolved


# ---------- 转换 ----------

def make_id(feed_url):
    return "src-" + hashlib.sha256(feed_url.encode("utf-8")).hexdigest()[:12]


def _audit(cand, status, reason):
    return {"candidate_no": cand["no"], "source_name": cand["name"],
            "section_id": cand["section_id"], "status": status,
            "reason": reason}


def convert(candidates, hints, groups):
    resolved = []
    for c in candidates:
        g = groups.get(c["track_url"])
        if g is None:
            resolved.append((c, None, "rejected", "not_in_verified_sources"))
        elif g["conflict"]:
            resolved.append((c, None, "quarantined",
                             "conflicting_verified_records"))
        elif g["rec"]["reason"]:
            resolved.append((c, None, "rejected", g["rec"]["reason"]))
        else:
            resolved.append((c, g["rec"], None, None))
    feed_names = {}
    for _c, rec, _st, _rs in resolved:
        if rec is not None:
            feed_names.setdefault(rec["feedUrl"], set()).add(rec["name"])
    conflict_feeds = {f for f, ns in feed_names.items() if len(ns) > 1}
    sources, audits, seen = [], [], set()
    for c, rec, st, reason in resolved:
        if st is not None:
            audits.append(_audit(c, st, reason))
            continue
        feed = rec["feedUrl"]
        if feed in conflict_feeds:
            audits.append(_audit(c, "rejected", "feed_name_conflict"))
        elif feed in seen:
            audits.append(_audit(c, "merged", "duplicate_feed_same_name"))
        else:
            seen.add(feed)
            sources.append({"id": make_id(feed), "name": rec["name"],
                            "kind": "rss", "config": {"feedUrl": feed},
                            "site_fulltext": False,
                            "syndicate_fulltext": False})
            audits.append(_audit(c, "accepted", "ok"))
    for h in hints:
        audits.append({"section_no": h["section_no"],
                       "entry_no": h["entry_no"],
                       "section_id": h["section_id"], "status": "hint",
                       "reason": "entry_not_in_tracking"})
    return sources, audits


def dump_sources(sources):
    """sources.json 最终字节；零合格返回 None（不生成导入文件）。"""
    if not sources:
        return None
    return (json.dumps(sources, ensure_ascii=False, indent=2)
            + "\n").encode("utf-8")


def build_audit(run_id, domain, target_version, sources_bytes, audits):
    counts = {}
    for a in audits:
        counts[a["status"]] = counts.get(a["status"], 0) + 1
    return {
        "batch": {"run_id": run_id, "domain": domain},
        "target_version": target_version,
        # 必须等于最终 sources.json 实际字节哈希；无文件为 null
        "config_sha256": (hashlib.sha256(sources_bytes).hexdigest()
                          if sources_bytes is not None else None),
        "summary": {
            "candidates": (counts.get("accepted", 0) + counts.get("merged", 0)
                           + counts.get("rejected", 0)
                           + counts.get("quarantined", 0)),
            "accepted": counts.get("accepted", 0),
            "merged": counts.get("merged", 0),
            "rejected": counts.get("rejected", 0),
            "quarantined": counts.get("quarantined", 0),
            "hints": counts.get("hint", 0),
        },
        "items": audits,
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description="P3-T2 确定性转换")
    ap.add_argument("report")
    ap.add_argument("verified")
    ap.add_argument("--out", required=True, help="新目录，不得已存在")
    args = ap.parse_args(argv)
    report = load_json(args.report)
    ver = load_json(args.verified)
    run_id, domain, candidates, hints = parse_report(report)
    target_version, groups = parse_verified(ver, run_id, domain)
    sources, audits = convert(candidates, hints, groups)
    sbytes = dump_sources(sources)
    audit_doc = build_audit(run_id, domain, target_version, sbytes, audits)
    try:
        os.makedirs(args.out, exist_ok=False)  # 已存在（含空目录）即拒绝
    except FileExistsError:
        raise ConvertError(f"输出目录已存在，拒绝写入: {args.out}") from None
    except OSError as e:
        raise ConvertError(f"无法创建输出目录: {type(e).__name__}") from None
    if sbytes is not None:
        with open(os.path.join(args.out, "sources.json"), "wb") as f:
            f.write(sbytes)
    ablob = (json.dumps(audit_doc, ensure_ascii=False, indent=2)
             + "\n").encode("utf-8")
    with open(os.path.join(args.out, "audit.json"), "wb") as f:
        f.write(ablob)
    s = audit_doc["summary"]
    print(f"OK candidates={s['candidates']} accepted={s['accepted']} "
          f"merged={s['merged']} rejected={s['rejected']} "
          f"quarantined={s['quarantined']} hints={s['hints']}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except ConvertError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        sys.exit(1)
    except Exception as e:  # 友好非零，无 traceback
        print(f"ERROR: 未预期错误 ({type(e).__name__})", file=sys.stderr)
        sys.exit(1)
