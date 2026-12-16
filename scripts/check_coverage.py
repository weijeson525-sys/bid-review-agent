#!/usr/bin/env python3
"""覆盖护栏: every scan hit must be accounted for in the review output.

定义（round19-B）：「报警」=扫描命中行在报告里尚无处置交代
（uncovered hit），是处置债，报警 ≠ 问题/缺陷/废标结论，禁止
把报警数写成问题数。「剩余误报率」=语义降级后保留的报警中
独立标注为误报的占比（保留误报/保留报警），分母不是全部扫描
命中、也不是分类器假阳性率（无真阴性集）；汇报须连同原始
误报占比、降级数、真误丢（被降级真命中/全部真命中）、n/N 与
置信区间一起报，富集层只报分层不混入 random 总体口径。
降级 ≠ 删除：降级命中仍须汇总处置声明才清除，无声明仍报警。

v1.6.0 anti-gaming: a hit is covered only when ONE report line
contains the id AND a disposition and is at least 20 chars, OR one
line contains both the keyword and its location. Appendix id dumps
do not pass. Use --legacy for the old rule (not for delivery).
v1.8.0: hits=0 exits 2; page-range citations p.a-p.b (width<=15)
count as location; P0a （废标判决/资格门槛/实质性标记）must be
cleared per-hit, other categories may be cleared by an explicit
summary-declaration line "汇总处置：<类别> p.a-p.b 已汇总交代，
见<表/节>" (range<=40 pages, named table required);
uncovered alarms summarized by category x location cluster.
Spiral-9 (unreleased): merge the round-2 v2.2 prototype that was
recommended but never landed -- narrow equivalence words + object
bigram overlap on a page-citing report line (width<=15 per-hit;
wider citations only clear non-P0a). The wide synonym variant that
swallowed 6/16 true alarms stays banned. Clustered hits (scan
same-line merge) are P0a if ANY category is P0a, and a summary
declaration must cover EVERY category of the hit. Delete-section
and appendix-dump gaming tests must still fail closed.
Round16: scan_keywords may downgrade P0a background shapes to
降级背景 (context-window judged, original category preserved).
Gate semantics unchanged: P0A set is the same, true P0a hits still
clear per-hit only; 降级背景 hits are retained in hits.json and
clear only via an explicit 汇总处置：降级背景 declaration (or a
per-hit disposition), never silently. Uncovered output counts
downgraded hits separately so the summary debt stays visible.

Usage: check_coverage.py hits.json REPORT.md [MORE.md ...] [--legacy]
       [--categories 废标判决,资格门槛]   # only gate these categories
"""
import json
import re
import sys
from pathlib import Path

DISPOSITION = ["已拆", "已核", "不适用", "未找到", "红线", "材料", "合同",
               "评分", "日期", "金额", "风险", "矛盾", "人工", "通过",
               "未通过", "缺失", "附件", "签章", "资格", "响应", "部分响应"]
P0A = {"废标判决", "资格门槛", "实质性标记"}

# round21 contract-execution true-loss shapes: round16 calibre counts
# contract-party substantive obligations （乙方/承包人付款/履约/违约/
# 验收/质保/解除/赔偿...) as true hits, but round20 dual judges read
# them as 合同执行 boilerplate (14/15 true losses) because the judge
# prompts never defined the boundary and the guard only knew narrow
# shapes （违约金/不得分包）. These generalised shape families are the
# deterministic never-summary-clear list: coverage_semantic's guard
# vetoes downgrade on them, and here a 汇总处置 declaration does NOT
# clear a hit matching them (per-hit disposition still does). Pure
# boilerplate （合同份数/生效/未尽事宜协商/附件效力/解释顺序/送达
# 方式/详见合同指针） matches none of these and stays summary-clearable.
CONTRACT_SHAPES = [
    ("违约解除赔偿",
     r"违约责任|追究[^。；]{0,16}违约|解除合同|合同解除|连带责任"
     r"|赔偿责任|承担[^。；]{0,20}(赔偿|违约)"
     # round26 Astra p3F7: explicit 违约金 payment duty was missing
     r"|(支付|缴纳|扣除|承担)[^。；]{0,12}违约金"
     r"|违约金[^。；]{0,16}(支付|扣除|每日|每天|\d)"),
    ("转让分包限制",
     r"(转让|分包|转包)[^。；]{0,32}(违约|解除|责任|不得|禁止|连带)"
     r"|未经[^。；]{0,20}同意[^。；]{0,24}(分包|转让|转包)"
     r"|转让或分包|擅自中止[^。；]{0,12}履行"
     r"|(分包商|分包人)[^。；]{0,8}(须|应|必须|承担|连带)"
     r"|(分包商|分包人)[^。；]{0,16}配合"),
    ("验收拒收整改",
     r"验收不合格|不合格[^。；]{0,24}(整改|承担|费用|拒收|换货)"
     r"|(拒收|拒绝接收|换货|退货)[^。；]{0,32}(费用|损失|不合格|货物)"
     r"|有权拒绝接收"
     r"|(费用|损失)[^。；]{0,20}由[^。；]{0,8}(乙方|承包人|供应商)承担"
     r"|整改[^。；]{0,20}(承担|费用)"),
    ("履约提交配合",
     r"履约(检查|保证金|考核|担保)"
     r"|定期提交[^。；]{0,20}(报告|计划)|提交服务报告|进场计划"
     r"|(乙方|承包人|供应商)[^。；]{0,24}(应予|应当|须|应)配合"),
    ("安全事故责任",
     r"安全事故|人身伤亡"
     r"|安全生产[^。；]{0,36}(责任|承担|费用|赔偿)"),
    ("共同签约授予",
     r"共同[^。；]{0,16}签订合同"
     r"|授予[^。；]{0,20}(第二|其他)[^。；]{0,8}中标候选人"),
    ("保证金不予退还",
     r"保证金[^。；]{0,20}不予退还|不予退还[^。；]{0,20}保证金"),
    ("实质保证义务",
     r"(必须|须)保证[^。；]{0,44}(安全|质量|性能|标准|整体性)"),
    ("否决全部投标",
     r"否决(所有|全部)投标"),
]
_CONTRACT_RES = [(name, re.compile(pat)) for name, pat in CONTRACT_SHAPES]


# Segment-scoped exceptions (round21 release fix, Astra F09/F10):
# title-only / pointer-only / negated-guarantee / blank-field /
# force-majeure segments carry no obligation, but an exception in
# one segment must not exempt a substantive obligation in another
# segment of the same line -- evaluate per segment, never whole-line.
_NEGATED_GUARANTEE = re.compile(
    r"(?:不收取|不收|免收|不设|免缴|不缴纳|无需缴纳|无须缴纳|"
    r"不要求缴纳|无需提交|无须提交|不要求提交)"
    r"[^。；，,]{0,12}?(?:履约)?保证金")
_BLANK_SEGMENT = re.compile(r"[:：]\s*[_/／\s]*$|详见\s*/\s*$")
_TITLE_ONLY = re.compile(
    r"^\s*(?:第[一二三四五六七八九十百\d]+[条章节款项]\s*)?"
    r"[一-鿿]{2,14}\s*$")
_POINTER_ONLY = re.compile(r"详见|参见|见[^。；]{0,16}(?:条款|附件|合同)")
_SUBSTANTIVE_MARK = re.compile(
    r"承担|赔偿|解除|不得|禁止|须|应当|必须|连带|不予退还|拒收|"
    r"整改|费用|违约金|有权|\d|%")


def contract_shape_name(text):
    """Name of the contract-substantive shape family matching text,
    or None. Shared by coverage_semantic guard + summary-clear block
    so the two layers cannot drift. Title-only （第八条 违约责任）,
    pointer-only （违约处理详见合同专用条款）, negated guarantee
    （不收取履约保证金）, blank fields （违约责任：____) and statutory
    force-majeure termination segments do not trigger; substantive
    segments on the same line still do."""
    for seg in re.split(r"[。；;]", text or ""):
        seg = _NEGATED_GUARANTEE.sub("", seg).strip()
        if not seg:
            continue
        # round26 Astra p3F5: short Chinese segment with duty marks
        # （乙方应承担赔偿责任） is an obligation, not a title
        if _TITLE_ONLY.match(seg) and not _SUBSTANTIVE_MARK.search(seg):
            continue
        if _BLANK_SEGMENT.search(seg) and \
                _TITLE_ONLY.match(_BLANK_SEGMENT.sub("", seg).strip()):
            continue
        if _POINTER_ONLY.search(seg) and \
                not _SUBSTANTIVE_MARK.search(seg):
            continue
        for name, rx in _CONTRACT_RES:
            if rx.search(seg):
                if name == "违约解除赔偿" and "不可抗力" in seg and \
                        not re.search(r"违约责任|赔偿|追究", seg) and \
                        len(re.findall(r"解除", seg)) <= 1:
                    # round26 Astra p3F6: a second independent
                    # termination right in the same segment is not
                    # exempted by the force-majeure mention
                    continue
                return name
    return None


# Narrow equivalence groups only. Broad category synonyms （合同/澄清/
# 不得...) swallowed true alarms in round-2 testing -- do not widen.
EQUIV = [{"签字", "签章", "盖章", "电子签章", "签字盖章"},
         {"承诺函", "承诺书", "承诺"},
         {"声明函", "声明书", "声明"},
         {"工作日内", "工作日"},
         {"投标截止", "截止时间", "截止"},
         {"无效投标", "投标无效", "无效", "否决", "拒绝", "废标",
          "不予受理"},
         {"资格要求", "资格"},
         {"失信", "信用名单"}]
_STOP = "投标人供应商采购人招标文件投标文件应当必须不得可以进行规定要求相关内容"
PAGE_RE = re.compile(r"p\.(\d+)(?:\s*[-—–~至]\s*p?\.?(\d+))?(?![\d一-鿿])")  # r32D en-dash


def _equiv_words(kw):
    out = {kw}
    for g in EQUIV:
        if kw in g:
            out |= g
    return out


def _bigrams(s):
    s = re.sub(r"[^一-鿿]", "", s)
    stop = {_STOP[i:i + 2] for i in range(len(_STOP) - 1)}
    return {s[i:i + 2] for i in range(len(s) - 1)} - stop


def _categories(h):
    return h.get("categories") or [h["category"]]


def _keywords(h, cat=None):
    by_cat = h.get("keywords_by_cat") or {}
    if cat is not None and cat in by_cat:
        return by_cat[cat]
    return h.get("keywords_all") or h.get("keywords") or [h["keyword"]]


def _rep_keywords(h):
    """First keyword of each category: matching ANY keyword of a
    clustered hit lets an unrelated keyword on the citing line
    swallow a true alarm (01 变更 hit cleared by 争议 on p.31 line)."""
    by_cat = h.get("keywords_by_cat") or {}
    if by_cat:
        return [v[0] for v in by_cat.values() if v]
    return [h["keyword"]]


def uncovered_hits(hits, report, cats=None, legacy=False):
    """Return the sublist of hits not accounted for in report text."""
    # round26 Astra p3F2: hidden HTML comments are not report body
    report = re.sub(r"<!--.*?-->", "", report, flags=re.S)
    lines = report.splitlines()
    summary = []
    for ln in lines:
        m = re.search(r"汇总处置[:：]\s*(\S+)\s*p\.(\d+)\s*[-—~]\s*p?\.(\d+)"
                      # round26 Astra p3F9: 见/ is not a named table
                      r"[^\n]*已汇总交代[^\n]*见"
                      r"(?:[^\s，。；]{1,16}(?:表|节|章|附件)"
                      r"|(?:表|第)\s*\d+\s*(?:表|节|章)?)", ln)
        if m and 1 <= int(m.group(3)) - int(m.group(2)) + 1 <= 40:
            summary.append((m.group(1), int(m.group(2)), int(m.group(3))))
    citations = []
    for ln in lines:
        pages, widths = set(), []
        for m in PAGE_RE.finditer(ln):
            a = int(m.group(1))
            b = int(m.group(2)) if m.group(2) else a
            if b < a:
                a, b = b, a
            widths.append(b - a + 1)
            pages.update(range(a, min(b, a + 200) + 1))
        if pages:
            citations.append((pages, max(widths), ln, _bigrams(ln)))

    def loc_page(h):
        m = re.match(r"p\.(\d+)$", h.get("location", ""))
        return int(m.group(1)) if m else None

    def range_cited(ln, page):
        if page is None:
            return False
        for a, b in re.findall(r"p\.(\d+)\s*[-—–~]\s*p?\.(\d+)", ln):
            if int(b) - int(a) + 1 <= 15 and int(a) <= page <= int(b):
                return True
        return False

    def v22_covered(h, page):
        if page is None:
            return False
        cats_h = _categories(h)
        p0a_cats = [c for c in cats_h if c in P0A]
        eval_cats = p0a_cats if p0a_cats else cats_h
        hb = _bigrams(h.get("text", ""))
        wide_ok = False
        for pages, width, ln, lb in citations:
            if page not in pages:
                continue
            overlap = len(hb & lb) if hb else 0
            for cat in eval_cats:
                # representative keyword only: using every keyword of
                # a clustered hit lets a different keyword on the
                # citing line swallow a true alarm (01 变更/争议 case)
                _kws = _keywords(h, cat)
                kws = _equiv_words(_kws[0]) if _kws else set()
                kw_hit = any(k in ln for k in kws)
                if cat == "判决动词":
                    hit = kw_hit and overlap >= 4
                elif cat in P0A:
                    hit = kw_hit and overlap >= 2  # r32D P0A不得仅凭正文重合清除
                else:
                    hit = (kw_hit and (width <= 3 or overlap >= 1)) \
                        or overlap >= 5
                if hit:
                    if width <= 15:
                        return True
                    wide_ok = True
        return wide_ok and not p0a_cats

    uncovered = []
    gated = [h for h in hits
             if cats is None or cats & set(_categories(h))]
    for h in gated:
        if legacy:
            if h["id"] in report:
                continue
            if h["keyword"] in report and h["location"] in report:
                continue
        else:
            ok = False
            id_re = re.compile(r"(?<![A-Za-z0-9_-])" + re.escape(h["id"])
                               + r"(?![A-Za-z0-9_-])")
            # round26 Astra p3F3: clustered hit with a P0a category
            # may only clear via a P0a representative keyword, never
            # via a non-P0a cluster-mate keyword （争议 swallowing
            # 资质证书）
            _by_cat = h.get("keywords_by_cat") or {}
            _p0a_cats = [c for c in _categories(h) if c in P0A]
            if _p0a_cats and _by_cat:
                _rep = [_by_cat[c][0] for c in _p0a_cats
                        if _by_cat.get(c)] or _rep_keywords(h)
            else:
                _rep = _rep_keywords(h)
            # round26 Astra p3F4: location substring p.7 in p.70
            _loc_re = re.compile(re.escape(h.get("location", ""))
                                 + r"(?!\d)") if h.get("location") else None
            for ln in lines:
                # round26 Astra p3F1: an index line explicitly marked
                # unexamined/undisposed is not a disposition, and a
                # bare category noun （资格/材料） is not one either
                if id_re.search(ln) and len(ln.strip()) >= 20 and \
                        not re.search(r"未核查|尚无处置|未处置|待核查|"
                                      r"未核|索引占位", ln) and \
                        any(d in ln for d in DISPOSITION
                            if d not in ("资格", "材料", "合同", "评分",
                                         "日期", "金额", "附件")):
                    ok = True
                    break
                if any(k in ln for k in _rep) and \
                        ((_loc_re and _loc_re.search(ln))
                         or range_cited(ln, loc_page(h))):
                    ok = True
                    break
            if not ok:
                ok = v22_covered(h, loc_page(h))
            if ok:
                continue
            cats_h = _categories(h)
            # round21: contract-substantive shapes never clear by
            # summary declaration, whatever category a downgrade put
            # them in -- per-hit disposition above is the only clear.
            if not (set(cats_h) & P0A) and \
                    not contract_shape_name(h.get("text", "")):
                pg = loc_page(h)
                if pg is not None and all(
                        any(c == cat and lo <= pg <= hi
                            for c, lo, hi in summary)
                        for cat in cats_h):
                    continue
        uncovered.append(h)
    return uncovered


def main() -> int:
    argv = sys.argv[1:]
    legacy = "--legacy" in argv
    cats = None
    args = []
    i = 0
    while i < len(argv):
        a = argv[i]
        if a.startswith("--categories="):
            cats = {c for c in a.split("=", 1)[1].split(",") if c}
        elif a == "--categories" and i + 1 < len(argv):
            i += 1
            cats = {c for c in argv[i].split(",") if c}
        elif a == "--legacy":
            pass
        elif a.startswith("--"):
            print(f"check_coverage 未知参数: {a}", file=sys.stderr)
            return 2
        else:
            args.append(a)
        i += 1
    if any(a in ('-h', '--help') for a in sys.argv[1:]):
        print(__doc__)
        return 0
    if len(args) < 2:
        print(__doc__)
        return 1
    for p in args:
        if not Path(p).is_file():
            print(f'文件不存在: {p}', file=sys.stderr)
            return 2
    try:
        data = json.loads(Path(args[0]).read_text(encoding="utf-8"))
    except (ValueError, OSError) as exc:
        print(f"check_coverage 输入错误: {exc}", file=sys.stderr); return 2
    if not isinstance(data, dict) or not isinstance(data.get("hits"), list):
        print("check_coverage 输入错误: 顶层须含 hits 数组", file=sys.stderr); return 2
    report = "\n".join(
        Path(p).read_text(encoding="utf-8", errors="replace")
        for p in args[1:]
    )
    if not data.get("hits"):
        print("covered 0/0 -- hits为空: 扫描漏检或确无判决词须人工确认，"
              "拒绝0/0假满分", file=sys.stderr)
        return 2
    hits = [h for h in data["hits"]
            if cats is None or cats & set(_categories(h))]
    if cats is not None and not hits:
        print(f"covered 0/0 -- --categories {sorted(cats)} 未命中任何"
              "类别（类别名写错会假满分），拒绝放行", file=sys.stderr)
        return 2
    uncovered = uncovered_hits(data["hits"], report, cats=cats,
                               legacy=legacy)
    total = len(hits)
    print(f"covered {total - len(uncovered)}/{total}"
          + (" (legacy)" if legacy else ""))
    if uncovered:
        from collections import Counter
        clusters = Counter((h["category"], h["location"])
                           for h in uncovered)
        p0a = sum(1 for h in uncovered
                  if set(_categories(h)) & P0A)
        dg = sum(1 for h in uncovered
                 if "降级背景" in _categories(h))
        ct = sum(1 for h in uncovered
                 if contract_shape_name(h.get("text", "")))
        print(f"uncovered clusters （类别x位置）: {len(clusters)} 簇, "
              f"其中P0a逐条必清 {p0a} 条, 降级背景待汇总处置 {dg} 条, "
              f"合同实质形汇总不可清 {ct} 条")
        for (cat, loc), c in clusters.most_common(20):
            print(f"  CLUSTER [{cat}] @ {loc}: {c} 条")
    for h in uncovered[:200]:
        print(f"UNCOVERED {h['id']} [{'/'.join(_categories(h))}] "
              f"{h['keyword']} @ {h['location']}: {h['text'][:80]}")
    if len(uncovered) > 200:
        print(f"... and {len(uncovered) - 200} more uncovered")
    return 2 if uncovered else 0


if __name__ == "__main__":
    sys.exit(main())
