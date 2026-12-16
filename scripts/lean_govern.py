#!/usr/bin/env python3
"""Governance candidate: script-alarm tiering + backcheck rescue + dedup sweep.
Pure rules, no model. Tier A hard-evidence rules; Tier B adds quota-absence demotion."""
import re

GENERIC_NONNAME = ("负责制","统筹制","报告","审核","校核","通知","统一调度","情况声明",
                   "组织处理","配置要求","相关资料","负责","管理","协调","制度","小组","委员会",
                   "情况","证书","简介","介绍","信息","资料","一览表","名单","人员")
ALIAS_PREFIX = ("我公司","我单位","投标人","本公司","本单位","供应商")

def _norm(s): return re.sub(r"\s+","",s or "")
def _bigrams(s):
    s=_norm(s); return {s[i:i+2] for i in range(len(s)-1)}
def _jac(a,b): return len(a&b)/len(a|b) if a and b else 0.0

def classify_script(issue):
    """-> (tier, rule) tier: main|advisory. Hard evidence stays main."""
    t = issue or ""
    # lane-degraded notices: cannot verify != bid defect
    if re.search(r"未识别待核|无法核定|未识别.*无法", t):
        return "advisory", "lane_degraded_notice"
    # relations alias: containment after prefix strip = same entity
    m = re.search(r"简称法人不符[:：].*?=(.+?)\s*≠\s*(?:投标人)?(.+)$", t)
    if m:
        a, b = _norm(m.group(1)), _norm(m.group(2))
        for p in ALIAS_PREFIX:
            if a.startswith(p): a = a[len(p):]
            if b.startswith(p): b = b[len(p):]
        if a and b and (a in b or b in a):
            return "advisory", "alias_containment_same_entity"
        return "main", "alias_real_mismatch"
    # cert-number cross-volume: containment = extraction garbage, same entity
    m = re.search(r"编号跨册不一致.*?\[(.*?)\]", t)
    if m:
        vals = [_norm(v) for v in re.findall(r"'([^']+)'", m.group(1))]
        if len(vals) >= 2 and any(a != b and (a in b or b in a)
                                  for a in vals for b in vals):
            return "advisory", "cert_number_containment"
        return "main", "cert_number_real_mismatch"
    # proof-material absence: generic/short subject = unverified extraction
    m = re.search(r"证明材料未找到待核[:：]\s*招标要求提供(.+?)[，,]", t)
    if m and (len(m.group(1)) < 6 or re.search(r"能够证明|相关证明|有关材料", m.group(1))):
        return "advisory", "proof_material_generic_subject"
    # multi-place inconsistency: person fields hard only if >=2 distinct
    # name-like values; numeric/other fields are cross-chapter contradictions
    m = re.search(r"(\S{0,8})多处不一致[:：]\s*\[(.*?)\]", t)
    if m:
        field, vals = m.group(1), re.findall(r"'([^']+)'", m.group(2))
        if not re.search(r"负责人|经理|法人|代表|人员|姓名", field):
            return "main", "multi_value_numeric_field"
        names = []
        for v in vals:
            v = re.sub(r"^[为是:：]", "", v.strip())
            if 2 <= len(v) <= 4 and re.fullmatch(r"[一-鿿·]+", v) \
               and not any(g in v for g in GENERIC_NONNAME) \
               and not any(v in n or n in v for n in names):
                names.append(v)
        if len(names) >= 2:
            return "main", "multi_value_two_names"
        return "advisory", "multi_value_nonname_extraction"
    # quota-absence: unverified tender-quota parse + absence claim = weak,
    # except hard form quotas (copies/originals)
    m = re.search(r"定额对照未找到[:：]\s*(\S+)", t)
    if m:
        # proof-material obligations （社保缴纳/证明/证书） and form quotas are
        # bid-side duties scripts can genuinely catch (r33 d18-M6 gain);
        # tender-side process numbers （公告期限/评标委员会/推荐人数） are not.
        if re.search(r"副本", m.group(1)):
            return "main", "quota_absence_form_copies"
        if re.search(r"缴纳|社保|养老保险|证明|证书", m.group(1)):
            return "main", "quota_absence_proof_material"
        return "advisory", "quota_absence_weak"
    # hard recalculation / verbatim placeholder / quota mismatch / cert expiry
    return "main", "hard_evidence_default"

def backcheck_v2(finding, bid_text, tender_text):
    """Rescue fix: quote may anchor in tender (requirement quote for absence
    claims) as well as bid. Aligns subtraction_arm with skill
    evidence_backcheck.py (bid OR tender)."""
    bid_n, ten_n = _norm(bid_text), _norm(tender_text)
    quote = finding.get("quote") or ""
    for seg in re.split(r"[；;。]", quote):
        seg_n = _norm(seg)
        if len(seg_n) >= 8 and seg_n in bid_n: return True, "verbatim_bid"
        if len(seg_n) >= 8 and seg_n in ten_n: return True, "verbatim_tender"
    qg = _bigrams(quote)
    if qg:
        if len(qg & _bigrams(bid_text))/len(qg) >= 0.60: return True, "bigram_bid>=0.60"
        if len(qg & _bigrams(tender_text))/len(qg) >= 0.60: return True, "bigram_tender>=0.60"
    if not _norm(quote):
        for num, unit in re.findall(r"(?<![\d.,])(\d+(?:\.\d+)?)\s*(万元|元|%|天|日|个月|年|人|名|台|套|份|次|分)", finding.get("issue") or ""):
            if _norm(num+unit) in bid_n or num in bid_n: return True, "issue-number-in-bid"
    return False, "no-evidence-anchor"
