#!/usr/bin/env python3
"""证明链核查 (v1.10.0): per-ring completeness of proof chains, text layer.

Three chains, each ring checked separately; a missing ring is reported
as 缺环/未找到 (text layer cannot prove a document does not exist in the
paper original -- it proves the extracted text does not show it):
  业绩三件套 per claimed project: 中标通知书 / 合同 / 竣工验收(报告|证明|备案)
  人员证书链 per key person: 姓名+岗位 / 执业资格证书 / 证书编号 / 有效期 / 社保(可选)
  资格证明链: 营业执照 / 资质证书 / 安全生产许可证 / 信用查询
              each: 出现 / 主体与投标人一致 / 有效期覆盖截止日

Heuristics, stated plainly: proof documents are counted by keyword
mentions; claimed projects are counted from the 业绩 section lines that
carry a year or a contract amount. If claimed projects > mentions of a
ring, the shortfall is the missing-ring count (which specific project
lacks it needs the attachment index / human check). Personnel rings are
searched in a window around each person's name. Expiry dates near a
certificate keyword are compared with --deadline.

Usage:
  check_proof_chain.py BID.txt [--deadline 2026-12-20] [--bidder 公司名]
                       [--require-social] [-o out.json]
Exit 2: any 缺环/主体不一致/有效期不覆盖. Exit 0: all rings present.
"""
import argparse
import json
import re
import sys
from datetime import date

from _guard import read_input

PERF_RINGS = [
    ("中标通知书", re.compile(r"中标通知书|成交通知书")),
    ("合同", re.compile(r"(?<!按)合同(?!金额|价|签订|专用|约定|条款)")),
    ("竣工验收", re.compile(r"竣工验收(报告|证明|备案|单)|验收报告|验收证明|验收备案|竣工备案")),
]
PERSON_ROLES = ["项目负责人", "技术负责人", "设计负责人", "施工负责人",
                "项目经理", "安全负责人", "质量负责人"]
CERT_WORDS = re.compile(
    r"注册建造师|注册建筑师|注册工程师|职称证书|执业资格|资格证书|"
    r"高级工程师|中级职称|高级职称|工程师证|建造师证")
QUAL_RINGS = [
    ("营业执照", re.compile(r"营业执照")),
    ("资质证书", re.compile(r"资质证书|资质等级|专业承包资质|施工资质|设计资质")),
    ("安全生产许可证", re.compile(r"安全生产许可证")),
    ("信用查询", re.compile(r"信用中国|信用查询|失信被执行人|信用记录")),
]
DATE_RE = re.compile(r"(20\d{2})[-年/.](\d{1,2})[-月/.](\d{1,2})日?")
EXPIRY_HINT = re.compile(r"有效期至|有效期限|至\s*20\d{2}|到期|有效期")


def find_dates(text):
    out = []
    for m in DATE_RE.finditer(text):
        try:
            out.append((date(int(m.group(1)), int(m.group(2)),
                             int(m.group(3))), m.start()))
        except ValueError:
            pass
    return out


def perf_section(text):
    """Lines in/after a 业绩 heading until the next big heading."""
    lines = text.splitlines()
    start = None
    for i, ln in enumerate(lines):
        if "业绩" in ln and len(ln.strip()) < 40:
            start = i
            break
    if start is None:
        return ""
    buf = []
    for ln in lines[start:start + 60]:
        buf.append(ln)
    return "\n".join(buf)


def expiry_dates(ln):
    # round29: only dates bound to an expiry label count; a 复审预约/
    # 申请/打印/签发 date on the same line never extends validity
    out = []
    for m in DATE_RE.finditer(ln):
        prefix = ln[max(0, m.start() - 16):m.start()]
        if re.search(r"复审|预约|申请|打印|签发|颁发|发证|换发申请", prefix):
            continue
        if not re.search(r"有效期|到期|届满|失效|截至|至\s*$|至", prefix):
            continue
        try:
            out.append(date(int(m.group(1)), int(m.group(2)), int(m.group(3))))
        except ValueError:
            pass
    return out


def claimed_projects(text):
    sec = perf_section(text)
    n = 0
    for ln in sec.splitlines():
        if re.search(r"项目|工程|万元|合同", ln):
            years = len(re.findall(r"20\d{2}\s*年", ln))  # round27 同行多项目
            if years:
                n += years
            elif re.search(r"项目|工程", ln) and (DATE_RE.search(ln)
                                                  or "万元" in ln):
                n += 1  # round29: numeric-date / amount-only project rows
    m = re.search(r"(?:完成|提供|同类项目|类似业绩)[^。\n]{0,12}?(\d+)\s*项", text)
    declared = int(m.group(1)) if m else None
    return max(n, declared or 0), declared, n


def check_perf(text):
    claimed, declared, listed = claimed_projects(text)
    rings = []
    # round29: negated proof （未提供…) and duplicated catalogue lines
    # never count as independent evidence
    _seen_lines, _ev_lines = set(), []
    for ln in text.splitlines():
        if re.search(r"应提供|须提供|评审要求|要求[:：]|应提交|须提交|"
                     r"未提供|未提交|未附|缺少|缺失|无附件|待补|尚未提供", ln):
            continue
        _key = re.sub(r"[\s目录重复清单]+", "", ln)
        if _key in _seen_lines:
            continue
        _seen_lines.add(_key); _ev_lines.append(ln)
    _ev_text = "\n".join(_ev_lines)
    for name, rx in PERF_RINGS:
        mentions = len(rx.findall(_ev_text))  # round27 要求句不算证明
        # 合同 ring: contract-amount mentions in the业绩 list are claims,
        # not proof; the regex already excludes 合同金额/合同签订于.
        need = claimed
        status = "齐" if mentions >= max(need, 1) else "缺环"
        if claimed == 0 and mentions == 0:
            status = "未找到业绩申报"
        rings.append({"ring": name, "mentions": mentions,
                      "needed": need, "status": status})
    return {"claimed_projects": claimed, "declared": declared,
            "listed_in_section": listed, "rings": rings}


def check_persons(text, deadline, require_social):
    persons = []
    seen = set()
    for role in PERSON_ROLES:
        for m in re.finditer(role + r"[:：]?[ \t]*([一-鿿]{2,4})", text):
            name = m.group(1)
            if name in ("须具备", "证书", "为", "的") or "负责" in name \
                    or "经理" in name or name.endswith("人"):
                continue
            if (role, name) in seen:
                continue
            seen.add((role, name))
            # window: all lines mentioning this name
            win = "\n".join(ln for ln in text.splitlines() if name in ln)
            cert = bool(CERT_WORDS.search(win))
            # round29: the number field must carry an actual value
            cert_no = bool(re.search(
                r"(?:证书编号|注册编号|执业[^\n]{0,6}编号)\s*[:：]?\s*"
                r"(?!(?:无|待补|暂无|/|—|-{2,})(?:[\s，。；]|$))"
                r"[A-Za-z0-9][A-Za-z0-9\-]{3,}", win))
            expiry_ok = None
            if deadline:
                ds = [d for ln in win.splitlines() if EXPIRY_HINT.search(ln)
                      for d in expiry_dates(ln)]
                expiry_ok = any(d >= deadline for d in ds) if ds else None
            social = bool(re.search(r"社保|社会保险", win))
            missing = []
            if not cert:
                missing.append("执业资格证书")
            if not cert_no:
                missing.append("证书编号")
            if expiry_ok is False:
                missing.append("证书有效期不覆盖截止")
            elif deadline and expiry_ok is None:
                missing.append("证书有效期未核（未提取到日期）")
            if require_social and not social:
                missing.append("社保缴纳证明")
            persons.append({"role": role, "name": name, "cert": cert,
                            "cert_no": cert_no, "expiry_covers": expiry_ok,
                            "social": social, "missing": missing})
    return persons


def check_qual(text, deadline, bidder):
    rings = []
    lines = text.splitlines()
    for name, rx in QUAL_RINGS:
        hit_lines = [ln for ln in lines if rx.search(ln)]
        present = bool(hit_lines)
        subject_ok = None
        if bidder and present:
            # Subject must appear on the proof line itself (or the next
            # line, table layout); bidder appearing anywhere in the bid
            # proves nothing about this ring (audit H10).
            ctx = list(hit_lines)
            for i, ln in enumerate(lines):
                if rx.search(ln) and i + 1 < len(lines):
                    ctx.append(lines[i + 1])
            # round29: exact 主体 field, or a boundary-delimited occurrence
            # （乙甲公司 must not match bidder 甲公司 by substring)
            subject_ok = False
            for ln in ctx:
                fm = re.search(r"(?:主体|持有人|单位名称|企业名称)\s*[:：]\s*"
                               r"([^\s，。；、]{2,40})", ln)
                if fm:
                    if fm.group(1).strip() == bidder:
                        subject_ok = True
                    continue
                for bm in re.finditer(re.escape(bidder), ln):
                    before = ln[bm.start() - 1] if bm.start() else ""
                    after = ln[bm.end()] if bm.end() < len(ln) else ""
                    if not re.match(r"[\u4e00-\u9fff]", before or " ") and \
                       not re.match(r"[\u4e00-\u9fff]", after or " "):
                        subject_ok = True
        expiry_ok = None
        if deadline and present:
            ds = []
            for ln in hit_lines:
                if EXPIRY_HINT.search(ln):
                    ds += expiry_dates(ln)
            # also next-line expiry (table layout)
            for i, ln in enumerate(lines):
                if rx.search(ln) and i + 1 < len(lines):
                    if EXPIRY_HINT.search(lines[i + 1]) and not any(
                            rx2.search(lines[i + 1]) for _, rx2 in QUAL_RINGS):
                        ds += expiry_dates(lines[i + 1])
            expiry_ok = any(d >= deadline for d in ds) if ds else None
        status = "齐" if present else "缺环"
        if present and subject_ok is False:
            status = "主体不一致（证明未见投标人名称）"
        elif present and expiry_ok is False:
            status = "有效期不覆盖截止"
        elif present and deadline and expiry_ok is None:
            status = "有效期未核（未提取到日期）"
        rings.append({"ring": name, "present": present,
                      "subject_ok": subject_ok, "expiry_covers": expiry_ok,
                      "status": status,
                      "evidence": hit_lines[0].strip()[:100] if hit_lines else ""})
    return rings


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("bid")
    ap.add_argument("--deadline", help="投标截止日 YYYY-MM-DD")
    ap.add_argument("--bidder", help="投标人名称（主体一致核对）")
    ap.add_argument("--require-social", action="store_true")
    ap.add_argument("-o", "--out")
    a = ap.parse_args()
    text = read_input(a.bid)
    deadline = None
    if a.deadline:
        try:
            y, m, d = (int(x) for x in a.deadline.split("-"))
            deadline = date(y, m, d)
        except (ValueError, TypeError):
            ap.error(f"--deadline 须为合法 YYYY-MM-DD: {a.deadline}")
    perf = check_perf(text)
    persons = check_persons(text, deadline, a.require_social)
    qual = check_qual(text, deadline, a.bidder)
    problems = []
    for r in perf["rings"]:
        if r["status"] == "缺环":
            problems.append("业绩链缺环: %s（申报%d项，文本提及%d处）"
                            % (r["ring"], perf["claimed_projects"],
                               r["mentions"]))
    for p in persons:
        if p["missing"]:
            problems.append("人员链缺环: %s %s 缺 %s"
                            % (p["role"], p["name"], "/".join(p["missing"])))
    if not persons:
        problems.append("人员链: 未找到关键岗位人员申报")
    for r in qual:
        if r["status"] != "齐":
            problems.append("资格链: %s %s" % (r["ring"], r["status"]))
    out = {"perf": perf, "persons": persons, "qual": qual,
           "problems": problems}
    if a.out:
        with open(a.out, "w", encoding="utf-8") as fh:
            json.dump(out, fh, ensure_ascii=False, indent=1)
    print("业绩申报 %d 项（声明 %s / 业绩段列举 %d）"
          % (perf["claimed_projects"], perf["declared"],
             perf["listed_in_section"]))
    for r in perf["rings"]:
        print("  业绩环 %-8s 提及%d/需%d [%s]"
              % (r["ring"], r["mentions"], r["needed"], r["status"]))
    for p in persons:
        print("  人员 %s %s 证书=%s 编号=%s 有效期覆盖=%s 社保=%s 缺=%s"
              % (p["role"], p["name"], p["cert"], p["cert_no"],
                 p["expiry_covers"], p["social"],
                 "/".join(p["missing"]) or "无"))
    for r in qual:
        print("  资格环 %-10s [%s] 主体一致=%s 有效期覆盖=%s"
              % (r["ring"], r["status"], r["subject_ok"], r["expiry_covers"]))
    for p in problems:
        print("PROBLEM " + p)
    print("problems: %d" % len(problems))
    return 2 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
