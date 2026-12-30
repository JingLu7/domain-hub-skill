#!/usr/bin/env python3
"""P3-T2: 确定性转换 Scout 报告 + 同批核实清单 -> 新站离线预览产物。

用法: python3 scripts/convert.py report.json verified.json --out NEWDIR
仅标准库；离线、不读凭据、不连接任何服务、拒绝写入已存在目录。
产物: sources.json(仅当有合格源，对象 {sources:[...]}) + audit.json。

契约要点:
- report 兼容 Scout 报告与人工准备报告：顶层 tracking 与 sections[].entries
  都进候选流，逐项记录路径去向（path）；track_type 只是建议，不挡后续
  已核实 RSS（verified 里给出合法 feedUrl 即可接入）。
- 严格同批：verified.run_id/domain 必须与 report 一致；scope_checked、
  investigation_allowed、write_authorized、target_snapshot 必须齐备；
  target_snapshot 与 verified.sources[].source_snapshot 版本不符者只隔离预览。
- 试采门槛：仅「显式选中（selected is True 才进入；显式 false 明确排除，
  缺失/非布尔假值一律待验）且有结构化身份(entry_id/kind)、可读地址、
  读取环境(runtime)、时间(observed_at)、首样(first_sample)与正文状态
  (body_status) 证据」的已核实 RSS 可试采；selected 三态判定位于分组/
  合并/契约放行之前，不可被等价合并或其他放行路径绕过；缺任一项 ->
  pending_verification。
- 时效性：每条核实源须附 freshness 对象——最新条目时间（published_at，
  发布方时间戳，不得拿抓取/实测时间 observed_at 冒充）+ 参考时点
  （reference_at）+ 判定依据（basis，说明该源相对参考时点是否新鲜）；
  三者任一缺失、published_at/reference_at 非带时区 ISO8601 -> 待验；
  新鲜/过期的判定由核实方按用户约定完成，脚本只校验形式，不内置统一
  天数阈值（不同源时效语义不同）。
- 公众号(mp)缺调度(schedule)不启用；未核候选/中转(relay)凭证 URL 不启用；
  凭证 URL 一律拒绝且不回显。外部文本一律当数据，绝不当指令。
- 分组顺序：先按身份(id/entry_id/账号)分组，再按入口(track_url/feedUrl)；
  等价项合并保留多出处(provenance)；冲突组整体隔离(quarantine)。
- 存量目标快照：target_snapshot.existing_sources[] 区分复用(reuse)/差异
  (diff)/暂停(paused_keep)，禁止覆盖、删除、重新启用。
- 目标入口契约：每条 verified 源须带 target_contract（contract_id +
  verified:true + evidence{target_version, reader_paths[], digest_sha256}）；
  契约 id 在支持白名单内且依据齐备才放行；缺证/未核/不支持 -> preview_only。
  支持与否按入口形状判断（解构 {sources}、只增不改、幂等），不硬绑 commit。
- observed_at 必须为带时区的 ISO8601（标准库校验）；空白/畸形/无时区 -> 待验。
- 存量核对覆盖全部受管字段语义（id/name/kind/config/tags/interval/owner/
  participation_mode/tier/enabled/两全文授权）；旧值缺失不猜相等 ->
  conflict_manual（需人工）；paused 优先 paused_keep；本脚本不执行管理更改。
- tier 只接受核实方显式给定且位于 target_snapshot.vocabulary.tiers 的值
  （附 tier_evidence），脚本绝不从 priority/track_type/平台官方与否推断
  或抬档；无 tier 或词表外 -> pending_verification / rejected。
- tags/owner_entity_id 只认 target_snapshot.vocabulary 给出的标签词表与
  已核实体；词表外标签、未核实体 -> pending_verification；空 tags 合法；
  interval_minutes 可选，仅整数 1-1440，非法 -> pending_verification。
- 审计含输入摘要与目标摘要（SHA-256），重跑确定（无时间戳、无随机）。
- 全局错误 -> 友好非零退出；不回显原始 URL 与凭据（以数组下标代替）。
"""
import argparse
import hashlib
import json
import os
import re
import sys
from datetime import datetime
from urllib.parse import unquote, urlsplit

SENSITIVE_QUERY_RE = re.compile(
    r"(?i)(token|secret|password|passwd|auth|api[-_]?key|access[-_]?key"
    r"|signature|credential|session[-_]?id|private[-_]?key)")

# ---- 通用常量：不含任何特定行业/站点词表。标签、tier 枚举、实体一律取自
# verified.target_snapshot.vocabulary（快照由执行 Agent 从目标仓库现场读取，
# 读取方法见 references/input-contract.md），脚本不内置、不猜测。----
BODY_STATUSES = ("full", "excerpt", "metadata_only")
TAG_COUNT_MAX = 30
TAG_LEN_MAX = 60
NAME_MAX = 200
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,119}$")
SHA_RE = re.compile(r"[0-9a-f]{64}")

# 目标入口契约白名单：本脚本产物只兼容明确核过的 seed 入口形状
# （解构 {sources:[...]}、逐条插入、ON CONFLICT(id) DO NOTHING 只增不改、
#  可选字段带默认值）。条目按契约 id 给出 target_contract 已核标志与依据；
# 支持与否按形状判断，不硬绑单个 commit。
SUPPORTED_CONTRACT_IDS = ("seed-sources-additive-v1",)

# 存量核对的受管字段：语义比较须覆盖全部；旧值缺失不猜相等 -> 冲突需人工
MANAGED_FIELDS = ("id", "name", "kind", "config", "tags", "interval_minutes",
                  "owner_entity_id", "participation_mode", "tier", "enabled",
                  "site_fulltext", "syndicate_fulltext")


class ConvertError(Exception):
    """全局错误：消息不含原始 URL；调用方据此非零退出。"""


def sha256_bytes(b):
    return hashlib.sha256(b).hexdigest()


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def load_json(path):
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except OSError as e:
        raise ConvertError(f"无法读取 JSON {path}: {type(e).__name__}") from None
    try:
        return json.loads(raw.decode("utf-8")), sha256_bytes(raw)
    except (ValueError, UnicodeDecodeError):
        raise ConvertError(f"无法解析 JSON {path}") from None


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


def _s(v):
    return v.strip() if isinstance(v, str) and v.strip() else None


def parse_iso8601_tz(v):
    """ISO8601 且必须带时区；空白/畸形/无时区 -> None。标准库实现。"""
    if not isinstance(v, str) or not v.strip():
        return None
    t = v.strip()
    if t.endswith(("Z", "z")):
        t = t[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(t)
    except ValueError:
        return None
    return dt if dt.tzinfo is not None else None


def check_freshness(item):
    """时效性核验：条目须带 freshness 对象——最新条目时间(published_at)
    + 参考时点(reference_at) + 判定依据(basis)。published_at/reference_at
    必须为带时区 ISO8601；published_at 不得用抓取/实测时间 observed_at
    冒充（发布方时间戳才代表内容时效）。任一缺失/格式非法 -> 原因字符串；
    新鲜/过期判定由核实方按用户约定完成，脚本只校验形式，不内置统一
    天数阈值。返回 None=形式齐备，否则为枚举原因。"""
    fr = item.get("freshness")
    if not isinstance(fr, dict):
        return "freshness_missing"
    pub = fr.get("published_at")
    if parse_iso8601_tz(pub) is None:
        return "freshness_published_at_invalid"
    ref = fr.get("reference_at")
    if parse_iso8601_tz(ref) is None:
        return "freshness_reference_at_invalid"
    if not _s(fr.get("basis")):
        return "freshness_basis_missing"
    return None


def check_contract(item, target_version):
    """目标入口契约核验：条目须带 target_contract={contract_id, verified,
    evidence:{target_version, reader_paths[], digest_sha256}}。
    verified 非 true、缺依据、依据目标版本与本批不符、contract_id 不受
    支持 -> 原因字符串或 None。支持与否按入口形状判断，不硬绑 commit。"""
    tc = item.get("target_contract")
    if not isinstance(tc, dict):
        return "contract_missing"
    cid = _s(tc.get("contract_id"))
    if not cid:
        return "contract_missing"
    if tc.get("verified") is not True:
        return "contract_unverified"
    ev = tc.get("evidence")
    if not isinstance(ev, dict):
        return "contract_evidence_missing"
    if not (_s(ev.get("target_version")) and _s(ev.get("digest_sha256"))
            and SHA_RE.fullmatch(_s(ev.get("digest_sha256")) or "")):
        return "contract_evidence_incomplete"
    paths = ev.get("reader_paths")
    if not (isinstance(paths, list) and paths
            and all(_s(p) for p in paths)):
        return "contract_evidence_incomplete"
    if _s(ev.get("target_version")) != target_version:
        return "contract_version_mismatch"
    if cid not in SUPPORTED_CONTRACT_IDS:
        return "contract_unsupported"
    return None


# ---------- 输入解析：report（Scout 结构 / 人工准备结构均兼容） ----------

def _parse_candidate(item, where):
    """tracking[] 或 entries[] 的一个条目 -> 候选。字段缺失不抛错，留待后续核验。"""
    if not isinstance(item, dict):
        raise ConvertError(f"{where} 不是对象")
    acc = item.get("access") if isinstance(item.get("access"), dict) else {}
    c = {
        "where": where,
        "name": _s(item.get("name") or item.get("source_name")),
        "path": where,
        "entry_id": _s(item.get("entry_id") or item.get("id")),
        "entry_kind": _s(item.get("kind")),
        "section_id": item.get("section_id"),
        "track_url_raw": item.get("track_url") if "track_url" in item else acc.get("track_url"),
        "track_type": _s(item.get("track_type") or acc.get("track_type")),
        "priority": _s(item.get("priority")),  # 仅记录，绝不用于 tier
    }
    return c


def parse_report(report):
    if not isinstance(report, dict):
        raise ConvertError("report 必须为对象")
    run_id = _s(report.get("run_id"))
    domain = _s(report.get("domain"))
    if not run_id:
        raise ConvertError("report 缺少非空 run_id")
    if not domain:
        raise ConvertError("report 缺少非空 domain")
    sections = report.get("sections")
    if not isinstance(sections, list):
        raise ConvertError("report 缺少 sections 数组")
    candidates, bad = [], []
    for tr_i, tr in enumerate(report.get("tracking") or []):
        if not isinstance(tr, dict):
            bad.append({"path": f"tracking[{tr_i}]", "reason": "not_object"})
            continue
        candidates.append(_parse_candidate(tr, f"tracking[{tr_i}]"))
    for si, sec in enumerate(sections):
        if not isinstance(sec, dict):
            bad.append({"path": f"sections[{si}]", "reason": "not_object"})
            continue
        for ei, en in enumerate(sec.get("entries") or []):
            if not isinstance(en, dict):
                bad.append({"path": f"sections[{si}].entries[{ei}]",
                            "reason": "not_object"})
                continue
            candidates.append(_parse_candidate(en, f"sections[{si}].entries[{ei}]"))
    # overview 一律禁用：只记录其被忽略，不解析内容
    return run_id, domain, candidates, bad


def _track_of(cand):
    """候选 track_url 规范化；坏 URL 返回 BAD（隔离标记），空返回 None。"""
    raw = cand["track_url_raw"]
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return None
    try:
        return check_url(raw, cand["path"])
    except ConvertError:
        return BAD_URL


BAD_URL = "<bad>"


# ---------- 输入解析：verified（同批 + 范围/禁查 + 目标快照） ----------

def parse_verified(ver, run_id, domain):
    """同批 + 范围/禁查 + 授权 + 目标快照（含词表/枚举/实体/已核哈希）。"""
    if not isinstance(ver, dict):
        raise ConvertError("verified.json 必须为对象")
    if ver.get("run_id") != run_id:
        raise ConvertError("verified run_id 与 report 不匹配（非同批）")
    if ver.get("domain") != domain:
        raise ConvertError("verified domain 与 report 不匹配（非同批）")
    if ver.get("scope_checked") is not True:
        raise ConvertError("verified scope_checked 必须为 true")
    if ver.get("investigation_allowed") is not True:
        raise ConvertError("verified investigation_allowed 必须为 true")
    if ver.get("write_authorized") is not True:
        raise ConvertError("verified write_authorized 必须为 true（无授权只预览）")
    tv = _s(ver.get("target_version"))
    if not tv:
        raise ConvertError("verified 缺少非空 target_version")
    snap = ver.get("target_snapshot")
    if not isinstance(snap, dict):
        raise ConvertError("verified 缺少 target_snapshot 对象（目标快照必需）")
    snap_sha = _s(snap.get("sources_sha256"))
    if not snap_sha or not SHA_RE.fullmatch(snap_sha):
        raise ConvertError("target_snapshot.sources_sha256 必须为 64 位十六进制")
    vocab = snap.get("vocabulary")
    if not isinstance(vocab, dict):
        raise ConvertError("target_snapshot.vocabulary 必须为对象（标签/tier 枚举取自快照，不内置）")
    tags_ok, tiers_ok, ents_ok = True, True, True
    tags = vocab.get("tags")
    if not (isinstance(tags, list) and tags
            and all(isinstance(t, str) and t.strip() for t in tags)):
        tags_ok = False
    tiers = vocab.get("tiers")
    if not (isinstance(tiers, list) and tiers
            and all(isinstance(t, str) and t.strip() for t in tiers)):
        tiers_ok = False
    ents = vocab.get("entities")
    if not (isinstance(ents, list)
            and all(isinstance(e, str) and e.strip() for e in ents)):
        ents_ok = False
    if not (tags_ok and tiers_ok and ents_ok):
        raise ConvertError("target_snapshot.vocabulary 需含非空 tags、tiers 数组与 entities 数组")
    existing = snap.get("existing_sources")
    if existing is not None and not isinstance(existing, list):
        raise ConvertError("target_snapshot.existing_sources 必须为数组")
    sources = ver.get("sources")
    if not isinstance(sources, list):
        raise ConvertError("verified sources 必须为数组")
    v = {"tags": {t for t in tags}, "tiers": {t for t in tiers},
         "entities": {e for e in ents}}
    return tv, snap_sha, existing or [], sources, v


# ---------- verified 条目 -> 证据判定 ----------

def _evidence_gaps(rec):
    """试采证据六项：身份/可读地址/读取环境/时间/首样/正文状态。缺项 -> 原因列表。"""
    gaps = []
    if not rec["entry_id"]:
        gaps.append("missing_identity")
    if not rec["entry_kind"]:
        gaps.append("missing_entry_kind")
    if rec["feed_bad"]:
        gaps.append("bad_feed_url")
    if not rec["runtime"]:
        gaps.append("missing_runtime")
    if rec["observed_at"] is None:
        gaps.append("missing_observed_at")
    fs = rec["first_sample"]
    if not (isinstance(fs, dict) and _s(fs.get("url")) and _s(fs.get("title"))):
        gaps.append("missing_first_sample")
    if rec["body_status"] not in BODY_STATUSES:
        gaps.append("missing_body_status")
    return gaps


def _bad_url_or_none(v):
    try:
        return check_url(v, "verified url"), False
    except ConvertError:
        return None, True


def parse_verified_sources(ver_sources, target_version, vocab):
    """逐条校验 + 证据结构化。词表/枚举只认目标快照 vocabulary；
    未知标签、词表外 tier、未核实体一律待验，不静默丢、不内置词表。"""
    recs = []
    for i, item in enumerate(ver_sources):
        where = f"verified.sources[{i}]"
        rec = {"no": i, "where": where, "reason": None, "gaps": []}
        if not isinstance(item, dict):
            rec.update({"name": None, "origin": "unknown", "selected": None,
                        "entry_id": None, "entry_kind": None, "runtime": None,
                        "observed_at": None, "first_sample": None,
                        "body_status": None, "feedUrl": None, "track_url": None,
                        "kind": None, "interval_minutes": None,
                        "owner_entity_id": None, "feedUrl_clean": None,
                        "feed_bad": True, "track_url_clean": None,
                        "track_bad": True, "snapshot_ok": False, "tier": None,
                        "tags": None, "freshness": None,
                        "contract_reason": "contract_missing"})
            rec["reason"] = "not_object"
            recs.append(rec)
            continue
        rec["name"] = _s(item.get("name"))
        rec["origin"] = _s(item.get("origin")) or "unknown"
        # selected 三态：True 明确选中；False 明确排除；缺失或非布尔
        # （字符串 "true"、0/1 等）一律待验，绝不默许进入
        sel = item.get("selected", None)
        if sel is True:
            rec["selected"] = True
        elif sel is False:
            rec["selected"] = False
        else:
            rec["selected"] = None
        if rec["selected"] is None:
            rec["gaps"].append("selected_unverified")
        rec["entry_id"] = _s(item.get("entry_id") or item.get("id"))
        rec["entry_kind"] = _s(item.get("entry_kind") or item.get("kind"))
        rec["runtime"] = _s(item.get("runtime"))
        # 时间：ISO8601 且必须带时区；空白/畸形/无时区 -> 待验，不冒充已核
        raw_obs = item.get("observed_at")
        rec["observed_at"] = (parse_iso8601_tz(raw_obs)
                              if raw_obs is not None else None)
        if raw_obs is not None and rec["observed_at"] is None:
            rec["gaps"].append("bad_observed_at")
        rec["first_sample"] = item.get("first_sample")
        rec["body_status"] = _s(item.get("body_status"))
        rec["feedUrl"] = _s(item.get("feedUrl"))
        rec["track_url"] = _s(item.get("track_url"))
        rec["kind"] = _s(item.get("kind"))
        # 可选 interval_minutes：仅整数 1-1440；非法 -> 待验（不启用默认值）
        im = item.get("interval_minutes")
        rec["interval_minutes"] = None
        if im is not None:
            if isinstance(im, int) and not isinstance(im, bool) and 1 <= im <= 1440:
                rec["interval_minutes"] = im
            else:
                rec["gaps"].append("bad_interval_minutes")
        # 可选 owner_entity_id：必须引用目标快照已核实体；未核 -> 省略并待验
        oe = _s(item.get("owner_entity_id"))
        rec["owner_entity_id"] = None
        if oe is not None:
            if oe in vocab["entities"]:
                rec["owner_entity_id"] = oe
            else:
                rec["gaps"].append("owner_entity_unverified")
        # URL：坏 URL 隔离原因，不当全局错误
        fclean, fbad = _bad_url_or_none(item.get("feedUrl"))
        tclean, tbad = _bad_url_or_none(item.get("track_url"))
        rec["feedUrl_clean"], rec["feed_bad"] = fclean, fbad
        rec["track_url_clean"], rec["track_bad"] = tclean, tbad
        # 目标快照版本：不符 -> 只预览（隔离）
        sv = _s(item.get("source_snapshot")) or target_version
        rec["snapshot_ok"] = sv == target_version
        # 名称
        if not rec["name"]:
            rec["reason"] = "bad_name"
        elif len(rec["name"]) > NAME_MAX:
            rec["reason"] = "name_too_long"
        # entry_id 形态（结构化身份，供分组；不合规 -> 缺身份）
        if rec["entry_id"] and not ID_RE.match(rec["entry_id"]):
            rec["entry_id"] = None
        # 凭证 URL：即使其他字段齐全也整条拒绝（不启用、不回显）
        if item.get("feedUrl") is not None and fbad:
            rec["reason"] = rec["reason"] or "bad_feed_url"
        # 核实方必须显式表态：verified/enabled
        if item.get("verified") is not True or item.get("enabled") is not True:
            rec["reason"] = rec["reason"] or "unverified_or_disabled"
        # 公众号：缺调度不启用；中转/凭证不启用
        if rec["kind"] == "mp_account" and rec["interval_minutes"] is None:
            rec["gaps"].append("mp_missing_schedule")
        if _s(item.get("relay")) or (rec["track_bad"] and not tclean):
            rec["gaps"].append("relay_not_enabled")
        # tier：只认核实方显式给定 + 依据文本，且必须在目标快照枚举内；
        # 绝不从 priority/track_type/平台官方与否推断、绝不抬档
        tier = item.get("tier")
        tier_ev = _s(item.get("tier_evidence"))
        if tier in vocab["tiers"]:
            if not tier_ev:
                rec["gaps"].append("tier_missing_evidence")
            else:
                rec["tier"] = tier
        elif tier is not None:
            rec["reason"] = rec["reason"] or "bad_tier"
        else:
            rec["gaps"].append("tier_missing")
        # tags：只认目标快照词表；词表外/超限 -> 待验（不静默丢）
        tags = item.get("tags")
        tag_ok = True
        if tags is not None:
            if not isinstance(tags, list) or len(tags) > TAG_COUNT_MAX:
                tag_ok = False
            else:
                for t in tags:
                    if (not isinstance(t, str) or t not in vocab["tags"]
                            or len(t) > TAG_LEN_MAX):
                        tag_ok = False
        rec["tags"] = tags if tag_ok else None
        if not tag_ok:
            rec["gaps"].append("bad_tags")
        # 时效性：最新条目时间(发布方)+参考时点+判定依据；缺失/非法 -> 待验。
        # published_at 是内容发布时间，不得拿抓取/实测时间(observed_at)冒充。
        rec["freshness"] = item.get("freshness")
        fr = check_freshness(item)
        if fr:
            rec["gaps"].append(fr)
        # 目标入口契约：已核标志+依据（目标版本/读取器路径/实核摘要）齐备
        # 且契约受支持才可放行；缺证/未核/版本不符/不支持 -> 只预览
        rec["contract_reason"] = check_contract(item, target_version)
        # 试采六项证据
        rec["gaps"].extend(_evidence_gaps(rec))
        recs.append(rec)
    return recs


# ---------- 分组：先身份，再入口；等价合并、冲突隔离 ----------

def group_and_merge(candidates, recs):
    """先按身份(entry_id)分组，再按入口(track_url/feedUrl)分组。
    同身份/同入口下多条且事实矛盾 -> 整组隔离；一致 -> 等价合并。
    返回 ({candidate索引: 决策}, 组审计)。"""
    # verified 侧索引：身份键 entry_id；入口键 = track_url 与 feedUrl 各自成键
    by_identity, by_track = {}, {}
    for r in recs:
        if r["entry_id"]:
            by_identity.setdefault(r["entry_id"], []).append(r)
        for key in {r["track_url_clean"], r["feedUrl_clean"]}:
            if key and key != BAD_URL:
                by_track.setdefault(key, []).append(r)
    decisions, groups_audit = {}, []

    def _group_conflict(rows, fields):
        sigs = {tuple(r[f] for f in fields) for r in rows}
        return len(sigs) > 1

    for idx, c in enumerate(candidates):
        track = _track_of(c)
        if track == BAD_URL:
            decisions[idx] = {"action": "quarantine", "reason": "bad_candidate_url"}
            continue
        match = None
        # 1) 身份分组优先：候选 entry_id 对上 verified entry_id。
        #    同 ID 异 URL（feedUrl_clean 不一致）-> 整组隔离；
        #    同 ID 且证据互相矛盾（tier/tags/entry_kind 不一致）-> 整组隔离。
        if c["entry_id"]:
            hit = by_identity.get(c["entry_id"])
            if hit:
                if _group_conflict(hit, ("name", "feedUrl_clean")):
                    decisions[idx] = {"action": "quarantine",
                                      "reason": "same_id_diff_url_group"}
                    continue
                if _group_conflict(hit, ("name", "entry_kind", "tier",
                                         "body_status", "observed_at")):
                    decisions[idx] = {"action": "quarantine",
                                      "reason": "conflicting_evidence_group"}
                    continue
                match = hit[0]
        # 2) 入口分组：track_url 对上 verified 的 track/feed URL。
        #    异 ID 同入口且事实不一致 -> 整组隔离。
        if match is None and track:
            hit = by_track.get(track)
            if hit:
                if _group_conflict(hit, ("name", "entry_id", "feedUrl_clean")):
                    decisions[idx] = {"action": "quarantine",
                                      "reason": "diff_id_same_entry_group"}
                    continue
                match = hit[0]
        if match is None:
            decisions[idx] = {"action": "hint", "reason": "not_in_verified_sources"}
            continue
        # selected 门控（先于契约/证据/合并放行）：只有核实方显式选中
        # （is True）的条目才可进入产物；False 明确排除 -> rejected；
        # 缺失/非布尔假值 -> 待验。等价合并不会绕过本判定（每个候选
        # 都独立过门）。
        if match["selected"] is False:
            decisions[idx] = {"action": "rejected", "rec": match,
                              "reason": "selected_false"}
            continue
        if match["selected"] is not True:
            decisions[idx] = {"action": "pending_verification", "rec": match,
                              "reason": "+".join(match["gaps"]) or "selected_unverified"}
            continue
        if not match["snapshot_ok"]:
            decisions[idx] = {"action": "preview_only", "rec": match,
                              "reason": "target_version_mismatch"}
            continue
        if match["contract_reason"]:
            # 目标入口契约缺证/未核/不支持：只预览，不放行
            decisions[idx] = {"action": "preview_only", "rec": match,
                              "reason": match["contract_reason"]}
            continue
        if match["reason"]:
            decisions[idx] = {"action": "rejected", "rec": match, "reason": match["reason"]}
            continue
        if match["gaps"]:
            decisions[idx] = {"action": "pending_verification", "rec": match,
                              "reason": "+".join(match["gaps"])}
            continue
        decisions[idx] = {"action": "accepted", "rec": match,
                          "provenance": [c["path"]]}
    # 组级审计：同键分组情况（键本身不回显 URL 明文）
    for key, group in sorted(by_identity.items(), key=lambda kv: kv[0]):
        if len(group) > 1:
            groups_audit.append({
                "key": "entry_id", "key_ref": f"id:{key}",
                "members": len(group),
                "conflict": _group_conflict(group, ("name", "feedUrl_clean"))})
    for key, group in sorted(by_track.items(), key=lambda kv: kv[0]):
        if len(group) > 1:
            groups_audit.append({
                "key": "url", "key_ref": f"url@{sha256_bytes(key.encode())[:12]}",
                "members": len(group),
                "conflict": _group_conflict(group, ("name", "entry_id"))})
    return decisions, groups_audit


# ---------- 存量目标快照：复用/差异/暂停/冲突需人工 ----------

def _managed_values(ex, r):
    """存量行与批内记录的受管字段值。
    哨兵：字段在快照中不存在 -> MISSING（不猜相等 -> 冲突需人工）；
    字段存在但为 null -> None（与批内 null 语义可比）。
    本脚本只产新增对象，不做任何管理更改（覆盖/删除/重启用/改调度）。"""
    _MISSING = "<missing>"
    cfg = ex.get("config")
    ex_feed = (cfg.get("feedUrl") if isinstance(cfg, dict)
               else ex.get("feedUrl", _MISSING))
    vals = {
        "name": ex.get("name", _MISSING),
        "kind": ex.get("kind", _MISSING),
        "config.feedUrl": ex_feed,
        "tags": ex.get("tags", _MISSING),
        "interval_minutes": ex.get("interval_minutes", _MISSING),
        "owner_entity_id": ex.get("owner_entity_id", _MISSING),
        "participation_mode": ex.get("participation_mode", _MISSING),
        "tier": ex.get("tier", _MISSING),
        "enabled": ex.get("enabled", _MISSING),
        "site_fulltext": ex.get("site_fulltext", _MISSING),
        "syndicate_fulltext": ex.get("syndicate_fulltext", _MISSING),
    }
    # 匹配即同 id/同入口：id 不重复比对（派生 id 与存量 id 恒不同形）。
    # 批内未给出的可选字段（interval/owner/tags）= 本批无意见，沿用存量；
    # 存量给出具体值不构成差异（本脚本只增不改，不提供这些字段的更新）。
    new = {
        "name": r["name"], "kind": "rss", "config.feedUrl": r["feedUrl_clean"],
        "tags": r["tags"],
        "interval_minutes": r["interval_minutes"],
        "owner_entity_id": r["owner_entity_id"],
        "participation_mode": "editorial", "tier": r["tier"],
        "enabled": True, "site_fulltext": False, "syndicate_fulltext": False,
    }
    return vals, new


def _differs(field, old_v, new_v, batch_tags_given):
    """受管字段语义比对：
    - interval/owner：批内未表态（None）-> 本批无意见，不构成差异；
    - tags：批内未给（None）-> 无意见；批内给了空表也是明确表态，
      与存量非空 tags 不等 -> diff；
    - 其余字段：严格相等。"""
    if field == "interval_minutes" and new_v is None:
        return False
    if field == "owner_entity_id" and new_v is None:
        return False
    if field == "tags" and not batch_tags_given:
        return False
    return old_v != new_v


def reconcile_existing(snap_existing, all_recs, target_version,
                       tags_given=frozenset()):
    """目标快照 existing_sources[] 逐条核对全部受管字段语义。
    匹配键：entry_id 或入口 URL（track/feed），不限定 accepted——
    待验/拒绝/预览条目同样参与核对，防止"未放行的差异被当不存在"。
    - paused 优先：paused_keep，绝不重新启用；
    - 不在本批：untouched；
    - 全受管字段逐一相等（含 kind/config/tags/interval/owner/
      participation_mode/tier/enabled/两全文授权）：reuse；
    - 有字段不等：diff（绝不覆盖）；
    - 受管字段旧值缺失：不猜相等 -> conflict_manual（冲突需人工，
      本脚本不执行任何管理更改）。"""
    by_id, by_feed = {}, {}
    for r in all_recs:
        if r["entry_id"]:
            by_id.setdefault(r["entry_id"], r)
        for key in {r["track_url_clean"], r["feedUrl_clean"]}:
            if key and key != BAD_URL:
                by_feed.setdefault(key, r)
    out = []
    for i, ex in enumerate(snap_existing):
        if not isinstance(ex, dict):
            out.append({"existing_no": i, "action": "quarantine",
                        "reason": "not_object"})
            continue
        eid = _s(ex.get("id"))
        cfg = ex.get("config")
        feed = _s(ex.get("feedUrl")) or (
            _s(cfg.get("feedUrl")) if isinstance(cfg, dict) else None)
        row = {"existing_no": i, "existing_id": eid}
        r = by_id.get(eid) or (by_feed.get(feed) if feed else None)
        if ex.get("paused") is True:
            row["action"] = "paused_keep"
            row["reason"] = "never_reenable"
        elif r is None:
            row["action"] = "untouched"
            row["reason"] = "not_in_batch"
        else:
            old, new = _managed_values(ex, r)
            missing = [f for f, v in old.items() if v == "<missing>"]
            differing = [f for f, v in old.items()
                         if v != "<missing>"
                         and _differs(f, v, new.get(f),
                                      r["no"] in tags_given)]
            if missing:
                row["action"] = "conflict_manual"
                row["reason"] = "managed_fields_missing_in_snapshot"
                row["fields"] = missing
            elif differing:
                row["action"] = "diff"
                row["reason"] = "content_differs_never_overwrite"
                row["fields"] = differing
            else:
                row["action"] = "reuse"
                row["reason"] = "identical"
        out.append(row)
    return out


# ---------- 产物生成（目标 seed 契约：解构 {sources}，ON CONFLICT(id) DO NOTHING） ----------

def make_id(entry_id, feed_url):
    return "src-" + hashlib.sha256(f"{entry_id}|{feed_url}".encode("utf-8")).hexdigest()[:12]


def build_seed_sources(decisions):
    """sources.json = {sources:[...]} 对象。
    只含 accepted；rss 仅 config.feedUrl；两个正文授权字段显式 false；
    tier 为核实方显式值且经目标快照枚举校验；可选 interval_minutes 原样透传；
    owner_entity_id 仅在目标快照已核实体时输出；id 稳定可重跑。"""
    out, seen_ids = [], set()
    for _idx, d in decisions.items():
        if d["action"] != "accepted":
            continue
        r = d["rec"]
        sid = make_id(r["entry_id"] or r["name"], r["feedUrl_clean"])
        if sid in seen_ids:
            continue  # 同身份同入口 -> 等价合并，保留一个源（多出处在审计）
        seen_ids.add(sid)
        src = {"id": sid, "name": r["name"], "kind": "rss",
               "config": {"feedUrl": r["feedUrl_clean"]},
               "tier": r["tier"],
               "participation_mode": "editorial",
               "tags": r["tags"] if r["tags"] is not None else [],
               "site_fulltext": False, "syndicate_fulltext": False}
        if r["interval_minutes"] is not None:
            src["interval_minutes"] = r["interval_minutes"]
        if r["owner_entity_id"] is not None:
            src["owner_entity_id"] = r["owner_entity_id"]
        out.append(src)
    return {"sources": out}


def dump_sources(obj):
    if not obj["sources"]:
        return None  # 零合格不产可导入空包
    return (json.dumps(obj, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def build_audit(run_id, domain, target_version, snap_sha, in_digest,
                candidates, bad, decisions, groups_audit, existing_rows,
                sources_bytes):
    counts = {}
    items = []
    for idx, c in enumerate(candidates):
        d = decisions[idx]
        counts[d["action"]] = counts.get(d["action"], 0) + 1
        items.append({"path": c["path"], "name": c["name"],
                      "section_id": c["section_id"], "priority": c["priority"],
                      "status": d["action"], "reason": d.get("reason"),
                      "provenance": d.get("provenance")})
    for b in bad:
        counts["malformed"] = counts.get("malformed", 0) + 1
        items.append({"path": b["path"], "status": "malformed",
                      "reason": b["reason"]})
    return {
        "batch": {"run_id": run_id, "domain": domain},
        "target_version": target_version,
        "inputs": in_digest,
        "target_snapshot": {"sources_sha256": snap_sha},
        "config_sha256": (sha256_bytes(sources_bytes)
                          if sources_bytes is not None else None),
        "summary": counts,
        "groups": groups_audit,
        "existing": existing_rows,
        "items": items,
        # 审计只含摘要哈希与枚举原因；原始 URL、凭据、访问令牌一律不入审计
        # （上游 check_url 已拒含凭据/敏感参数的 URL，本文件不复制任何原文）。
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description="P3-T2 确定性转换（离线）")
    ap.add_argument("report")
    ap.add_argument("verified")
    ap.add_argument("--out", required=True, help="新目录，不得已存在")
    args = ap.parse_args(argv)
    report, rep_sha = load_json(args.report)
    ver, ver_sha = load_json(args.verified)
    run_id, domain, candidates, bad = parse_report(report)
    target_version, snap_sha, snap_existing, ver_sources, vocab = \
        parse_verified(ver, run_id, domain)
    recs = parse_verified_sources(ver_sources, target_version, vocab)
    decisions, groups_audit = group_and_merge(candidates, recs)
    # 存量核对用全部已解析记录（不限 accepted）：待验/拒绝/预览条目
    # 与存量的关系同样要留痕，防止差异被静默吞掉。
    tags_given = frozenset(
        r["no"] for r in recs
        if isinstance(r.get("tags"), list))  # 核实方显式给出过 tags（含空表）
    existing_rows = reconcile_existing(snap_existing, recs, target_version,
                                       tags_given)
    seed_obj = build_seed_sources(decisions)
    # 只增不改的硬约束：与存量同 id 的条目，仅当全受管字段一致（reuse）
    # 才允许以同 id 出现在新增产物中（幂等重发）；diff/conflict 一律剔除，
    # 绝不以同 id 重发去改存量。
    conflict_ids = {row["existing_id"] for row in existing_rows
                    if row["action"] in ("diff", "conflict_manual")}
    if conflict_ids:
        seed_obj["sources"] = [
            s for s in seed_obj["sources"] if s["id"] not in conflict_ids]
    sbytes = dump_sources(seed_obj)
    audit_doc = build_audit(
        run_id, domain, target_version, snap_sha,
        {"report_sha256": rep_sha, "verified_sha256": ver_sha},
        candidates, bad, decisions, groups_audit, existing_rows,
        sbytes)
    try:
        os.makedirs(args.out, exist_ok=False)  # 已存在（含旧输出/空目录）即拒绝
    except FileExistsError:
        raise ConvertError(f"输出目录已存在，拒绝写入: {args.out}") from None
    except OSError as e:
        raise ConvertError(f"无法创建输出目录: {type(e).__name__}") from None
    if sbytes is not None:
        with open(os.path.join(args.out, "sources.json"), "wb") as f:
            f.write(sbytes)
    ablob = (json.dumps(audit_doc, ensure_ascii=False, indent=2,
                        sort_keys=False) + "\n").encode("utf-8")
    with open(os.path.join(args.out, "audit.json"), "wb") as f:
        f.write(ablob)
    s = audit_doc["summary"]
    print(f"OK accepted={s.get('accepted', 0)} pending={s.get('pending_verification', 0)} "
          f"quarantined={s.get('quarantine', 0)} rejected={s.get('rejected', 0)} "
          f"preview_only={s.get('preview_only', 0)} hints={s.get('hint', 0)}")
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