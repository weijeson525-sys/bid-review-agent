"""round32 C 部分响应枚举回查硬保护 — advisory shadow, 默认关闭.

新鲜400条双口径过门 (构造精确率17.9%/裁决18.7%, 有害降级0),
但整册新鲜验仍欠, 故只以 shadow 接入: 默认 SHADOW_ENABLED=False
时 shadow_annotate 原样返回、不改任何处置; 显式开启也只标注
would-demote 影子字段, 不真正降级。apply_second_judge 保留
候选原语义供评测复现, 生产处置不得直接调用其降级结果。

机制: r31 严判+理由具体性硬保护, 再加枚举逐字回查——条款
枚举项 (>=2项, 、/及/和连接) 任一项未在证据中逐字出现 ->
硬保护永不降级。
"""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import partial_triage as pt  # noqa: E402

SHADOW_ENABLED = False

HEAD = """你是审标部分响应报警严判员（合成脱敏样本）。每条是lane判"部分响应"的报警，给出等级/条款/证据/理由。逐条严判：只有当证据已实质满足条款列明义务、理由所指缺项仅为细节未明确型质疑（指不出条款列明的具体缺失材料/字段/数值冲突）时，才判"advisory"，并在anchor字段逐字抄出证据中证明已满足的片段（10-30字，必须是证据原文子串）；证据确缺条款列明项、数值/期限/类别冲突、材料未附、子流程确无覆盖、或拿不准，一律判"retain"，anchor写空。
注意：条款逐项列明且证据逐项承诺覆盖每一列明项、理由仅泛化质疑子流程细节的判advisory；证据只承诺主义务、理由点名的具体子项确无对应的判retain；安全/隐患/报告/报备/备案类具体机制缺失判retain。
只输出JSONL，每行 {"id":"...","label":"advisory|retain","anchor":"逐字片段或空"}，不要解释、不许漏条。条目："""

REDLINE_WORDS = ("★", "▲", "废标", "无效", "保证金")
CONCRETE_REASON = re.compile(
    r"未提供|未附|未提交|未列明|缺少|缺失|低于|高于|超过|未达到|"
    r"不一致|不符|届满|到期|短于|少于|未覆盖|未单列|空缺")

LEAD = re.compile(
    r"^(依次|分别|逐项|全面|每日|每月|按|按照|范围)?"
    r"(完成|建立|包含|包括|覆盖|开展|实施|提供|提交|落实|执行|进行|"
    r"做好|确保|采用|实现|须|应|需|将|并|及|和)+")
TRAIL = re.compile(
    r"(等|流程实施|流程执行|流程|环节|工作|事项|"
    r"[一二三四五六七八九十\d]+项.*|"
    r"[一二三四五六七八九十\d]+个[^、]{0,6})$")
OBL = re.compile(
    r"(须|应|需|要求|包括|包含|覆盖|提供|提交|完成|建立|开展|实施|"
    r"落实|执行|采用|实现)")


def _clean(part, first):
    p = part.strip(" ，,：:。；;")
    p = re.split(r"，|；|;|并提供|并提交|并落实|确保", p)[0]
    if first:
        cand = [m for m in OBL.finditer(p)
                if not (m.group(0) == "需" and p[m.end():m.end() + 1] == "求")]
        if cand:
            p = p[cand[-1].end():]
    for _ in range(3):
        p2 = TRAIL.sub("", LEAD.sub("", p))
        if p2 == p:
            break
        p = p2
    return p.strip(" ，,：:。；;")


def enum_items(clause):
    best = []
    for sent in re.split(r"[。；;]", str(clause)):
        if "、" not in sent:
            continue
        parts = re.split(r"、|及|和", sent)
        cleaned = []
        for i, part in enumerate(parts):
            c = _clean(part, i == 0)
            if 2 <= len(c) <= 18:
                cleaned.append(c)
        if len(cleaned) > len(best):
            best = cleaned
    return best if len(best) >= 2 else []


def missing_enum(clause, evidence):
    items = enum_items(clause)
    return items, [i for i in items if i not in str(evidence)]


def _base_hard_protected(finding, clause):
    """r31 protections: r30 set + reason-concreteness."""
    evidence = str(finding.get("evidence", ""))
    reason = str(finding.get("reason", ""))
    if not evidence.strip():
        return "no_evidence"
    if pt._contains_refusal(evidence + reason):
        return "refusal"
    gaps = pt.classify_gap(finding, clause)
    if pt._has_supplement_correction_hard_guard(
            *pt._supplement_correction_guard_texts(clause, reason, evidence, gaps)):
        return "supplement_correction"
    if any("redline" in (g.get("content_types") or []) for g in gaps):
        return "redline_gap_axis"
    if any(w in clause for w in REDLINE_WORDS):
        return "redline_clause"
    if re.search(r"\d", reason):
        return "digit_in_reason"
    if CONCRETE_REASON.search(reason):
        return "concrete_reason"
    axes = set()
    for g in gaps:
        axes.update(g.get("content_types") or [])
    if axes & {"numeric", "date", "material"}:
        return "specific_gap_axis"
    return ""


def hard_protected(finding, clause):
    hp = _base_hard_protected(finding, clause)
    if hp:
        return hp
    _, missing = missing_enum(clause, finding.get("evidence", ""))
    if missing:
        return "enum_missing:" + "、".join(missing[:3])
    return ""


def build_prompts(items, batch=25):
    prompts = []
    for i in range(0, len(items), batch):
        chunk = items[i:i + batch]
        lines = [HEAD] + [
            f"{x['id']} [{x['grade']}] 条款:{x['clause']} 证据:{x['evidence']} 理由:{x['reason']}"
            for x in chunk]
        p = "\n".join(lines)
        assert len(p) < 19000, (len(p), batch)
        prompts.append(p)
    return prompts


def parse_verdicts(text):
    out = {}
    for line in text.splitlines():
        line = line.strip().strip(",").removeprefix("<escape>").removesuffix("</escape>").strip()
        if not line.startswith("{"):
            continue
        try:
            d = json.loads(line)
        except Exception:
            m = re.search(r"\{.*\}", line)
            if not m:
                continue
            try:
                d = json.loads(m.group(0))
            except Exception:
                continue
        if d.get("label") in ("advisory", "retain") and d.get("id"):
            if d["id"] in out:
                out[d["id"]] = {"id": d["id"], "label": "retain", "anchor": ""}
            else:
                out[d["id"]] = d
    return out


def apply_second_judge(items, verdicts):
    """候选原语义 (评测复现用); shadow 生产路径走 shadow_annotate。"""
    rows = []
    stats = {"demoted": 0, "hard_protected": 0, "anchor_invalid": 0,
             "missing": 0, "judge_retain": 0, "hard_by_kind": {},
             "enum_blocked": 0}
    for x in items:
        hp = hard_protected(x, x["clause"])
        v = verdicts.get(x["id"])
        down, why = False, ""
        if hp:
            why = f"hard:{hp}"
            stats["hard_protected"] += 1
            kind = hp.split(":")[0]
            stats["hard_by_kind"][kind] = stats["hard_by_kind"].get(kind, 0) + 1
            if kind == "enum_missing":
                stats["enum_blocked"] += 1
        elif not v:
            why = "verdict_missing"
            stats["missing"] += 1
        elif v["label"] != "advisory":
            why = "judge_retain"
            stats["judge_retain"] += 1
        else:
            anchor = str(v.get("anchor", "")).strip()
            if len(anchor) < 6 or anchor not in str(x["evidence"]):
                why = "anchor_not_verbatim"
                stats["anchor_invalid"] += 1
            else:
                down, why = True, "strict_advisory"
        if down:
            stats["demoted"] += 1
        rows.append({**x, "second_demote": down, "second_reason": why})
    return rows, stats


def shadow_annotate(items, verdicts=None, enabled=None):
    """默认关: 原样返回。开启: 只加 shadow_* 标注, 不改处置字段。"""
    if enabled is None:
        enabled = SHADOW_ENABLED
    if not enabled:
        return [dict(x) for x in items], {"shadow_enabled": False, "annotated": 0}
    rows, stats = apply_second_judge(items, verdicts or {})
    out = []
    for x, r in zip(items, rows):
        out.append({**x,
                    "shadow_would_demote": r["second_demote"],
                    "shadow_reason": r["second_reason"]})
    return out, {"shadow_enabled": True, "annotated": len(out), **stats}
